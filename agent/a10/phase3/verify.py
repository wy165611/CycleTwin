#!/usr/bin/env python3
"""Loopback-only verification for the phase 3 service. Standard library only.

Reads the key file in-process and talks to 127.0.0.1 through http.client,
which ignores proxy environment variables and never follows redirects.
"""
import argparse
import http.client
import json
import os
import time
from datetime import datetime, timezone
from urllib.parse import urlsplit

from keyfile import KeyFileError, load_key

DEFAULT_BASE = "http://127.0.0.1:8766"
DEFAULT_MODEL = "ct-candidate"
DEFAULT_QUESTION = "只回答一个整数：17+24等于几？"
DEFAULT_EXPECT = "41"
DEFAULT_MAX_TOKENS = 32
WRONG_KEY = "0" * 64


def parse_loopback(base):
    parts = urlsplit(base)
    if parts.scheme != "http":
        raise ValueError("http scheme required")
    if parts.hostname != "127.0.0.1":
        raise ValueError("explicit loopback host 127.0.0.1 required")
    if parts.username or parts.password:
        raise ValueError("base URL must not carry credentials")
    if parts.path not in ("", "/"):
        raise ValueError("base URL must not carry a path")
    if parts.query or parts.fragment:
        raise ValueError("base URL must not carry query or fragment")
    try:
        port = parts.port
    except ValueError:
        raise ValueError("bad port") from None
    if port is None or not 1 <= port <= 65535:
        raise ValueError("explicit loopback port required")
    return parts.hostname, port


def request(host, port, method, path, headers=None, body=None, timeout=10.0):
    started = time.monotonic()
    connection = http.client.HTTPConnection(host, port, timeout=timeout)
    try:
        connection.request(method, path, body=body, headers=headers or {})
        response = connection.getresponse()
        payload = response.read()
        return response.status, payload, time.monotonic() - started
    except (OSError, http.client.HTTPException) as exc:
        return None, f"request failed: {type(exc).__name__}".encode("utf-8"), time.monotonic() - started
    finally:
        connection.close()


def excerpt(payload, secret):
    text = payload[:160].decode("utf-8", "replace")
    return text.replace(secret, "[redacted]") if secret else text


def run(base=DEFAULT_BASE, key_file="", model=DEFAULT_MODEL, question=DEFAULT_QUESTION,
        expected=DEFAULT_EXPECT, max_tokens=DEFAULT_MAX_TOKENS, timeout=60.0):
    evidence = {
        "utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "base": base,
        "model": model,
        "ok": False,
        "checks": [],
    }
    try:
        host, port = parse_loopback(base)
    except ValueError as exc:
        evidence["error"] = str(exc)
        return evidence, 2
    try:
        key = load_key(key_file)
    except KeyFileError as exc:
        evidence["error"] = f"key file rejected: {exc}"
        return evidence, 2

    checks = evidence["checks"]

    def record(name, status, ok, latency, detail=None):
        item = {"check": name, "status": status, "ok": bool(ok), "latency_s": round(latency, 4)}
        if detail:
            item["detail"] = detail
        checks.append(item)

    status, payload, latency = request(host, port, "GET", "/health", timeout=min(timeout, 10.0))
    record("health", status, status == 200, latency,
           None if status == 200 else excerpt(payload, key))

    status, payload, latency = request(host, port, "GET", "/v1/models", timeout=min(timeout, 10.0))
    record("models_unauthenticated", status, status == 401, latency,
           None if status == 401 else excerpt(payload, key))

    status, payload, latency = request(host, port, "GET", "/v1/models",
                                       headers={"Authorization": "Bearer " + WRONG_KEY},
                                       timeout=min(timeout, 10.0))
    record("models_wrong_key", status, status == 401, latency,
           None if status == 401 else excerpt(payload, key))

    status, payload, latency = request(host, port, "GET", "/v1/models",
                                       headers={"Authorization": "Bearer " + key},
                                       timeout=min(timeout, 10.0))
    model_ok = False
    detail = None
    if status == 200:
        try:
            listing = json.loads(payload)
            ids = [item.get("id") for item in listing.get("data", []) if isinstance(item, dict)]
            evidence["models"] = ids
            model_ok = model in ids
            if not model_ok:
                detail = "expected model missing"
        except ValueError:
            detail = "invalid json"
    else:
        detail = excerpt(payload, key)
    record("models_authenticated", status, status == 200 and model_ok, latency, detail)

    body = json.dumps({
        "model": model,
        "messages": [{"role": "user", "content": question}],
        "max_tokens": max_tokens,
        "temperature": 0,
        "chat_template_kwargs": {"enable_thinking": False},
    }).encode("utf-8")
    status, payload, latency = request(host, port, "POST", "/v1/chat/completions",
                                       headers={"Authorization": "Bearer " + key,
                                                "Content-Type": "application/json"},
                                       body=body, timeout=timeout)
    chat_ok = False
    detail = None
    if status == 200:
        try:
            answer = json.loads(payload)
            content = answer["choices"][0]["message"]["content"]
            returned_model = answer.get("model")
            evidence["chat"] = {"model": returned_model, "content": content,
                                "latency_s": round(latency, 4)}
            chat_ok = (returned_model == model and isinstance(content, str)
                       and content.strip() == expected)
            if not chat_ok:
                detail = "model or content mismatch"
        except (KeyError, IndexError, TypeError, ValueError):
            detail = "invalid json or shape"
    else:
        detail = excerpt(payload, key)
    record("chat_completions", status, status == 200 and chat_ok, latency, detail)

    evidence["ok"] = all(item["ok"] for item in checks)
    return evidence, 0 if evidence["ok"] else 1


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", default=os.getenv("CT_P3_BASE", DEFAULT_BASE))
    parser.add_argument("--key-file", default=os.getenv("CT_P3_KEY_FILE", ""))
    parser.add_argument("--model", default=os.getenv("CT_P3_MODEL", DEFAULT_MODEL))
    parser.add_argument("--question", default=os.getenv("CT_P3_QUESTION", DEFAULT_QUESTION))
    parser.add_argument("--expect", default=os.getenv("CT_P3_EXPECT", DEFAULT_EXPECT))
    parser.add_argument("--max-tokens", type=int, default=DEFAULT_MAX_TOKENS)
    parser.add_argument("--timeout", type=float, default=60.0)
    args = parser.parse_args(argv)
    evidence, code = run(args.base, args.key_file, args.model, args.question, args.expect,
                         args.max_tokens, args.timeout)
    print(json.dumps(evidence, ensure_ascii=False, sort_keys=True))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
