#!/usr/bin/env python3
"""Loopback-only verification for the phase 3 service. Standard library only.

Reads the key file in-process and talks to 127.0.0.1 through http.client,
which ignores proxy environment variables and never follows redirects.
The report contains only fixed-field enums, HTTP status codes, durations and
boolean match results; server response text, model IDs, answers and the raw
target URL are never echoed.
"""
import argparse
import http.client
import json
import os
import time
from datetime import datetime, timezone
from urllib.parse import urlsplit

from keyfile import KeyFileError, load_key

SCHEMA = "ct-p3-verify-v2"
DEFAULT_BASE = "http://127.0.0.1:8766"
DEFAULT_MODEL = "ct-candidate"
DEFAULT_QUESTION = "只回答一个整数：17+24等于几？"
DEFAULT_EXPECT = "41"
DEFAULT_MAX_TOKENS = 32
WRONG_KEY = "0" * 64
MAX_RESPONSE_BYTES = 64 * 1024
LOOPBACK_HOST = "127.0.0.1"


def parse_loopback(base):
    parts = urlsplit(base)
    if parts.scheme != "http":
        raise ValueError("http scheme required")
    if parts.hostname != LOOPBACK_HOST:
        raise ValueError("explicit loopback host required")
    if parts.username or parts.password:
        raise ValueError("credentials not allowed")
    if parts.path not in ("", "/"):
        raise ValueError("path not allowed")
    if parts.query or parts.fragment:
        raise ValueError("query or fragment not allowed")
    try:
        port = parts.port
    except ValueError:
        raise ValueError("bad port") from None
    if port is None or not 1 <= port <= 65535:
        raise ValueError("explicit loopback port required")
    return LOOPBACK_HOST, port


def request(host, port, method, path, headers=None, body=None, timeout=10.0):
    """Return (status, payload, latency, error) with error a fixed enum or None."""
    started = time.monotonic()
    connection = http.client.HTTPConnection(host, port, timeout=timeout)
    try:
        connection.request(method, path, body=body, headers=headers or {})
        response = connection.getresponse()
        declared = response.getheader("Content-Length")
        if declared is not None:
            try:
                if int(declared) > MAX_RESPONSE_BYTES:
                    return response.status, None, time.monotonic() - started, "response_too_large"
            except ValueError:
                pass
        payload = response.read(MAX_RESPONSE_BYTES + 1)
        elapsed = time.monotonic() - started
        if len(payload) > MAX_RESPONSE_BYTES:
            return response.status, None, elapsed, "response_too_large"
        return response.status, payload, elapsed, None
    except TimeoutError:
        return None, None, time.monotonic() - started, "timeout"
    except (OSError, http.client.HTTPException):
        return None, None, time.monotonic() - started, "transport_error"
    finally:
        connection.close()


def parse_object(payload):
    if payload is None:
        return None, "invalid_json"
    try:
        parsed = json.loads(payload)
    except (ValueError, UnicodeDecodeError):
        return None, "invalid_json"
    if not isinstance(parsed, dict):
        return None, "json_not_object"
    return parsed, None


def run(base=DEFAULT_BASE, key_file="", model=DEFAULT_MODEL, question=DEFAULT_QUESTION,
        expected=DEFAULT_EXPECT, max_tokens=DEFAULT_MAX_TOKENS, timeout=60.0):
    evidence = {
        "schema": SCHEMA,
        "utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "ok": False,
        "error": None,
        "checks": [],
    }
    try:
        host, port = parse_loopback(base)
    except ValueError:
        evidence["error"] = "invalid_target"
        return evidence, 2
    evidence["target"] = {"host": host, "port": port}
    try:
        key = load_key(key_file)
    except KeyFileError:
        evidence["error"] = "key_rejected"
        return evidence, 2

    checks = evidence["checks"]

    def record(name, status, latency, error, **extra):
        item = {"check": name, "status": status, "ok": error is None,
                "latency_s": round(latency, 4), "error": error}
        item.update(extra)
        checks.append(item)

    status, payload, latency, error = request(host, port, "GET", "/health",
                                              timeout=min(timeout, 10.0))
    if error is None and status != 200:
        error = "status_mismatch"
    record("health", status, latency, error)

    status, payload, latency, error = request(host, port, "GET", "/v1/models",
                                              timeout=min(timeout, 10.0))
    if error is None and status != 401:
        error = "status_mismatch"
    record("models_unauthenticated", status, latency, error)

    status, payload, latency, error = request(host, port, "GET", "/v1/models",
                                              headers={"Authorization": "Bearer " + WRONG_KEY},
                                              timeout=min(timeout, 10.0))
    if error is None and status != 401:
        error = "status_mismatch"
    record("models_wrong_key", status, latency, error)

    status, payload, latency, error = request(host, port, "GET", "/v1/models",
                                              headers={"Authorization": "Bearer " + key},
                                              timeout=min(timeout, 10.0))
    if error is None and status != 200:
        error = "status_mismatch"
    model_listed = False
    if error is None:
        parsed, error = parse_object(payload)
        if error is None:
            data = parsed.get("data")
            if not isinstance(data, list) or not all(isinstance(item, dict)
                                                     and isinstance(item.get("id"), str)
                                                     for item in data):
                error = "schema_mismatch"
            else:
                model_listed = any(item.get("id") == model for item in data)
                if not model_listed:
                    error = "model_not_listed"
    record("models_authenticated", status, latency, error, model_listed=model_listed)

    body = json.dumps({
        "model": model,
        "messages": [{"role": "user", "content": question}],
        "max_tokens": max_tokens,
        "temperature": 0,
        "chat_template_kwargs": {"enable_thinking": False},
    }).encode("utf-8")
    status, payload, latency, error = request(host, port, "POST", "/v1/chat/completions",
                                              headers={"Authorization": "Bearer " + key,
                                                       "Content-Type": "application/json"},
                                              body=body, timeout=timeout)
    if error is None and status != 200:
        error = "status_mismatch"
    model_match = False
    content_match = False
    if error is None:
        parsed, error = parse_object(payload)
        if error is None:
            choices = parsed.get("choices")
            message = (choices[0].get("message")
                       if isinstance(choices, list) and choices and isinstance(choices[0], dict)
                       else None)
            content = message.get("content") if isinstance(message, dict) else None
            returned_model = parsed.get("model")
            if not isinstance(content, str) or not isinstance(returned_model, str):
                error = "schema_mismatch"
            else:
                model_match = returned_model == model
                content_match = content.strip() == expected
                if not model_match:
                    error = "model_field_mismatch"
                elif not content_match:
                    error = "content_mismatch"
    record("chat_completions", status, latency, error,
           model_match=model_match, content_match=content_match)

    evidence["ok"] = all(entry["ok"] for entry in checks)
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
