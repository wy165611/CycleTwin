"""Offline stdlib tests for keyfile.py, verify.py and serve.example.sh --check-key."""
import contextlib
import http.server
import io
import json
import os
import subprocess
import sys
import tempfile
import threading
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import keyfile
import verify

FAKE_KEY = "a" * 64


class State:
    def __init__(self):
        self.health = (200, b"ok")
        self.models_unauth = (401, b'{"error":"Unauthorized"}')
        self.models_auth = (200, json.dumps({
            "object": "list", "data": [{"id": "ct-candidate", "max_model_len": 1024}]}).encode())
        self.chat = (200, json.dumps({
            "model": "ct-candidate",
            "choices": [{"message": {"role": "assistant", "content": "41"}}]}).encode())
        self.trap_hits = 0
        self.requests = 0
        self.key = FAKE_KEY


class Handler(http.server.BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def _send(self, spec):
        code, body = spec
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        if 300 <= code < 400:
            self.send_header("Location", "/trap")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        state = self.server.state
        state.requests += 1
        if self.path == "/health":
            self._send(state.health)
        elif self.path == "/v1/models":
            if self.headers.get("Authorization") == "Bearer " + state.key:
                self._send(state.models_auth)
            else:
                self._send(state.models_unauth)
        elif self.path == "/trap":
            state.trap_hits += 1
            self._send((200, b"trap"))
        else:
            self._send((404, b"not found"))

    def do_POST(self):
        length = int(self.headers.get("Content-Length", "0"))
        self.rfile.read(length)
        state = self.server.state
        state.requests += 1
        if self.path == "/v1/chat/completions":
            if self.headers.get("Authorization") == "Bearer " + state.key:
                self._send(state.chat)
            else:
                self._send((401, b'{"error":"Unauthorized"}'))
        else:
            self._send((404, b"not found"))


class VerifyTests(unittest.TestCase):
    def setUp(self):
        self.state = State()
        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server.state = self.state
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.base = f"http://127.0.0.1:{self.server.server_address[1]}"
        self.tmp = tempfile.TemporaryDirectory()
        self.key_path = self.write_key(FAKE_KEY)

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.tmp.cleanup()

    def write_key(self, content, mode=0o600, name="key"):
        path = os.path.join(self.tmp.name, name)
        with open(path, "w", encoding="ascii") as stream:
            stream.write(content)
        os.chmod(path, mode)
        return path

    def run_verify(self, base=None, key_file=None):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = verify.main(["--base", base or self.base,
                                "--key-file", key_file if key_file is not None else self.key_path])
        return code, out.getvalue()

    def test_all_checks_pass(self):
        code, out = self.run_verify()
        data = json.loads(out)
        self.assertEqual(code, 0)
        self.assertTrue(data["ok"])
        self.assertEqual(data["chat"]["content"], "41")
        self.assertEqual(data["chat"]["model"], "ct-candidate")
        names = [item["check"] for item in data["checks"]]
        self.assertEqual(names, ["health", "models_unauthenticated", "models_wrong_key",
                                 "models_authenticated", "chat_completions"])
        self.assertTrue(all(item["ok"] for item in data["checks"]))
        self.assertNotIn(FAKE_KEY, out)

    def test_all_503_fails(self):
        self.state.health = (503, b"service unavailable")
        self.state.models_unauth = (503, b"service unavailable")
        self.state.models_auth = (503, b"service unavailable")
        self.state.chat = (503, b"service unavailable")
        code, out = self.run_verify()
        data = json.loads(out)
        self.assertNotEqual(code, 0)
        self.assertFalse(data["ok"])
        self.assertEqual(data["checks"][0]["status"], 503)
        self.assertNotIn(FAKE_KEY, out)

    def test_wrong_model_data_fails(self):
        self.state.models_auth = (200, json.dumps({
            "object": "list", "data": [{"id": "other-model"}]}).encode())
        code, out = self.run_verify()
        data = json.loads(out)
        self.assertEqual(code, 1)
        self.assertFalse(data["ok"])
        self.assertFalse(data["checks"][3]["ok"])

    def test_wrong_chat_content_fails(self):
        self.state.chat = (200, json.dumps({
            "model": "ct-candidate",
            "choices": [{"message": {"role": "assistant", "content": "0"}}]}).encode())
        code, out = self.run_verify()
        data = json.loads(out)
        self.assertEqual(code, 1)
        self.assertFalse(data["ok"])
        self.assertFalse(data["checks"][4]["ok"])

    def test_wrong_chat_model_fails(self):
        self.state.chat = (200, json.dumps({
            "model": "other-model",
            "choices": [{"message": {"role": "assistant", "content": "41"}}]}).encode())
        code, out = self.run_verify()
        self.assertEqual(code, 1)
        self.assertFalse(json.loads(out)["ok"])

    def test_unauthenticated_not_401_fails(self):
        self.state.models_unauth = (200, json.dumps({
            "object": "list", "data": [{"id": "ct-candidate"}]}).encode())
        code, out = self.run_verify()
        self.assertEqual(code, 1)
        self.assertFalse(json.loads(out)["ok"])

    def test_chat_503_fails(self):
        self.state.chat = (503, b"service unavailable")
        code, out = self.run_verify()
        self.assertEqual(code, 1)
        self.assertFalse(json.loads(out)["ok"])

    def test_redirect_not_followed(self):
        self.state.health = (302, b"")
        code, out = self.run_verify()
        self.assertEqual(code, 1)
        self.assertEqual(self.state.trap_hits, 0)
        self.assertFalse(json.loads(out)["ok"])

    def test_proxy_environment_ignored(self):
        env = dict(os.environ, HTTP_PROXY="http://127.0.0.1:1", HTTPS_PROXY="http://127.0.0.1:1",
                   ALL_PROXY="http://127.0.0.1:1", http_proxy="http://127.0.0.1:1",
                   https_proxy="http://127.0.0.1:1", all_proxy="http://127.0.0.1:1")
        proc = subprocess.run([sys.executable, os.path.join(HERE, "verify.py"),
                               "--base", self.base, "--key-file", self.key_path],
                              capture_output=True, text=True, env=env, timeout=60)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertTrue(json.loads(proc.stdout)["ok"])
        self.assertNotIn(FAKE_KEY, proc.stdout + proc.stderr)

    def test_keyfile_rejections(self):
        missing = os.path.join(self.tmp.name, "missing")
        empty = self.write_key("", name="empty")
        blank = self.write_key(" \t\n\n", name="blank")
        open_mode = self.write_key(FAKE_KEY, mode=0o644, name="open")
        short = self.write_key("abc", name="short")
        bad_char = self.write_key("a" * 63 + "!", name="bad")
        directory = os.path.join(self.tmp.name, "dir")
        os.mkdir(directory, 0o700)
        link = os.path.join(self.tmp.name, "link")
        os.symlink(self.key_path, link)
        for path in (missing, empty, blank, open_mode, short, bad_char, directory, link):
            with self.subTest(path=path):
                with self.assertRaises(keyfile.KeyFileError):
                    keyfile.load_key(path)
        self.assertEqual(keyfile.load_key(self.key_path), FAKE_KEY)
        newline = self.write_key(FAKE_KEY + "\n", name="newline")
        self.assertEqual(keyfile.load_key(newline), FAKE_KEY)

    def test_non_loopback_base_rejected(self):
        before = self.state.requests
        for base in ("http://localhost:%d" % self.server.server_address[1],
                     "http://127.0.0.2:8766", "http://192.0.2.1:8766",
                     "https://127.0.0.1:8766", "http://user:pass@127.0.0.1:8766",
                     "http://127.0.0.1:8766/v1", "http://127.0.0.1"):
            with self.subTest(base=base):
                code, out = self.run_verify(base=base)
                self.assertEqual(code, 2)
                self.assertFalse(json.loads(out)["ok"])
        self.assertEqual(self.state.requests, before)

    def test_serve_example_check_key(self):
        good = subprocess.run(["bash", os.path.join(HERE, "serve.example.sh"),
                               "--check-key", self.key_path], capture_output=True, text=True)
        self.assertEqual(good.returncode, 0, good.stderr)
        self.assertEqual(good.stdout, "")
        empty = self.write_key("", name="empty2")
        bad = subprocess.run(["bash", os.path.join(HERE, "serve.example.sh"),
                              "--check-key", empty], capture_output=True, text=True)
        self.assertEqual(bad.returncode, 2)
        self.assertEqual(bad.stdout, "")
        self.assertNotIn(FAKE_KEY, bad.stderr)

    def test_serve_fails_closed_and_keeps_key_out_of_argv(self):
        fake_dir = os.path.join(self.tmp.name, "bin")
        os.mkdir(fake_dir)
        record = os.path.join(self.tmp.name, "vllm_call.json")
        vllm = os.path.join(fake_dir, "vllm")
        with open(vllm, "w", encoding="utf-8") as stream:
            stream.write("#!/usr/bin/env python3\n"
                         "import json, os, sys\n"
                         f"json.dump({{'argv': sys.argv, 'key': os.environ.get('VLLM_API_KEY')}}, "
                         f"open({record!r}, 'w'))\n"
                         "sys.exit(0)\n")
        os.chmod(vllm, 0o755)
        env = dict(os.environ, PATH=fake_dir + os.pathsep + os.environ.get("PATH", ""),
                   CT_P3_DIR=self.tmp.name, CT_P3_MODEL=self.tmp.name)
        for bad_path in (self.write_key("", name="empty3"),
                         self.write_key(FAKE_KEY, mode=0o644, name="open3")):
            with self.subTest(path=bad_path):
                env["CT_P3_KEY_FILE"] = bad_path
                proc = subprocess.run(["bash", os.path.join(HERE, "serve.example.sh")],
                                      env=env, capture_output=True, text=True)
                self.assertNotEqual(proc.returncode, 0)
                self.assertFalse(os.path.exists(record))
        env["CT_P3_KEY_FILE"] = self.key_path
        proc = subprocess.run(["bash", os.path.join(HERE, "serve.example.sh")],
                              env=env, capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        with open(record, encoding="utf-8") as stream:
            called = json.load(stream)
        self.assertEqual(called["key"], FAKE_KEY)
        self.assertNotIn(FAKE_KEY, " ".join(called["argv"]))
        self.assertNotIn(FAKE_KEY, proc.stdout + proc.stderr)


if __name__ == "__main__":
    unittest.main()
