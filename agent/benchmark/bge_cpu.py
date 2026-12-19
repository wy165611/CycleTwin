"""Offline CPU-only dense replay of the frozen page retrieval benchmark."""
import argparse
from hashlib import file_digest
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory

from agent.benchmark.run import HERE, evaluate, prepare, require
from agent.rag import BGE, Library


def check_export(root):
    expected = {}
    for line in (HERE / "bge.sha256").read_text().splitlines():
        digest, name = line.split("  ")
        expected[name] = digest
    require(not root.is_symlink() and root.is_dir(), "expected local export")
    for path in root.rglob("*"):
        require(not path.is_symlink(), "links are unsupported")
        if path.is_dir():
            continue
        name = path.relative_to(root).as_posix()
        require(name in expected and path.is_file(), "unexpected export file")
        with path.open("rb") as stream:
            require(file_digest(stream, "sha256").hexdigest() == expected.pop(name),
                    "model file mismatch")
    require(not expected, "incomplete model export")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("corpus", type=Path)
    parser.add_argument("model", type=Path)
    args = parser.parse_args()
    os.environ.update(CUDA_VISIBLE_DEVICES="", HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1",
                      HF_HUB_DISABLE_TELEMETRY="1", TOKENIZERS_PARALLELISM="false")
    prepare(args.corpus, download=False)
    check_export(args.model)
    import torch

    require(torch.version.cuda is None, "install a CPU-only PyTorch build")
    encoder = BGE(args.model)
    require(encoder.model.device.type == "cpu" and encoder.size == 1024, "unexpected encoder")
    with TemporaryDirectory() as tmp:
        db = Library(Path(tmp), encoder)
        try:
            report = evaluate(args.corpus, db)
        finally:
            db.close()
    report["encoder"] = encoder.spec
    print(json.dumps(report, sort_keys=True))


if __name__ == "__main__":
    main()
