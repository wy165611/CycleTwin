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
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import keyfile
import verify

FAKE_KEY = "a" * 64
MODEL_MARKER = "MODELMARK_7c1f9"
ANSWER_MARKER = "ANSWERMARK_5d2e8"
QUESTION_MARKER = "QUESTIONMARK_3b6a4"
UNAUTH_MARKER = "UNAUTHMARK_1e0c7"
ERROR_MARKER = "ERRORMARK_8a2d5"
MARKERS = (FAKE_KEY, MODEL_MARKER, ANSWER_MARKER, QUESTION_MARKER, UNAUTH_MARKER, ERROR_MARKER)

TOP_KEYS = {"schema", "utc", "ok", "error", "target", "checks"}
TOP_ERRORS = {None, "invalid_target", "key_rejected"}
CHECK_NAMES = ["health", "models_unauthenticated", "models_wrong_key",
               "models_authenticated", "chat_completions"]
CHECK_KEYS = {"check", "status", "ok", "latency_s", "error",
              "model_listed", "model_match", "content_match"}
CHECK_ERRORS = {None, "transport_error", "timeout", "status_mismatch", "response_too_large",
                "invalid_json", "json_not_object", "schema_mismatch", "model_not_listed",
                "model_field_mismatch", "content_mismatch"}


class State:
    def __init__(self):
        self.health = (200, b"ok")
        self.models_unauth = (401, json.dumps({"error": UNAUTH_MARKER}).encode())
        self.models_auth = (200, json.dumps({
            "object": "list", "data": [{"id": MODEL_MARKER, "max_model_len": 1024}]}).encode())
        self.chat = (200, json.dumps({
            "model": MODEL_MARKER,
            "choices": [{"message": {"role": "assistant", "content": ANSWER_MARKER}}]}).encode())
        self.trap_hits = 0
        self.requests = 0
        self.key = FAKE_KEY
        self.slow = 0.0
        self.last_chat = None


class Handler(http.server.BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def _send(self, spec):
        code, body = spec
        if self.server.state.slow:
            time.sleep(self.server.state.slow)
        try:
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            if 300 <= code < 400:
                self.send_header("Location", "/trap")
            self.end_headers()
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            pass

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
            self._send((404, ERROR_MARKER.encode()))

    def do_POST(self):
        length = int(self.headers.get("Content-Length", "0"))
        raw = self.rfile.read(length)
        state = self.server.state
        state.requests += 1
        if self.path == "/v1/chat/completions":
            if self.headers.get("Authorization") == "Bearer " + state.key:
                try:
                    state.last_chat = json.loads(raw)
                except ValueError:
                    state.last_chat = None
                self._send(state.chat)
            else:
                self._send((401, json.dumps({"error": UNAUTH_MARKER}).encode()))
        else:
            self._send((404, ERROR_MARKER.encode()))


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

    def run_verify(self, base=None, key_file=None, model=None, expect=None, timeout=None):
        argv = ["--base", base or self.base,
                "--key-file", key_file if key_file is not None else self.key_path,
                "--model", model or MODEL_MARKER,
                "--question", QUESTION_MARKER,
                "--expect", expect or ANSWER_MARKER]
        if timeout is not None:
            argv += ["--timeout", str(timeout)]
        out = io.StringIO()
        err = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = verify.main(argv)
        return code, out.getvalue(), err.getvalue()

    def assert_no_markers(self, *texts):
        for text in texts:
            for marker in MARKERS:
                self.assertNotIn(marker, text)

    def assert_schema(self, data):
        self.assertTrue(set(data) <= TOP_KEYS, set(data))
        self.assertEqual(data["schema"], "ct-p3-verify-v2")
        self.assertIsInstance(data["utc"], str)
        self.assertIsInstance(data["ok"], bool)
        self.assertIn(data.get("error"), TOP_ERRORS)
        if "target" in data:
            self.assertEqual(set(data["target"]), {"host", "port"})
            self.assertEqual(data["target"]["host"], "127.0.0.1")
            self.assertIsInstance(data["target"]["port"], int)
        for item in data["checks"]:
            self.assertTrue(set(item) <= CHECK_KEYS, set(item))
            self.assertIn(item["check"], CHECK_NAMES)
            self.assertIn(item["error"], CHECK_ERRORS)
            self.assertIsInstance(item["ok"], bool)
            self.assertIsInstance(item["latency_s"], float)
            self.assertTrue(item["status"] is None or isinstance(item["status"], int))

    def test_all_checks_pass(self):
        code, out, err = self.run_verify()
        data = json.loads(out)
        self.assertEqual(code, 0)
        self.assertEqual(err, "")
        self.assertTrue(data["ok"])
        self.assertIsNone(data["error"])
        self.assert_schema(data)
        self.assertEqual([item["check"] for item in data["checks"]], CHECK_NAMES)
        self.assertTrue(all(item["ok"] for item in data["checks"]))
        self.assertTrue(data["checks"][3]["model_listed"])
        self.assertTrue(data["checks"][4]["model_match"])
        self.assertTrue(data["checks"][4]["content_match"])
        self.assertEqual(self.state.last_chat, {
            "model": MODEL_MARKER,
            "messages": [{"role": "user", "content": QUESTION_MARKER}],
            "max_tokens": 32,
            "temperature": 0,
            "chat_template_kwargs": {"enable_thinking": False},
        })
        self.assert_no_markers(out, err)

    def test_all_503_fails(self):
        body = (503, json.dumps({"error": ERROR_MARKER}).encode())
        self.state.health = body
        self.state.models_unauth = body
        self.state.models_auth = body
        self.state.chat = body
        code, out, err = self.run_verify()
        data = json.loads(out)
        self.assertNotEqual(code, 0)
        self.assertFalse(data["ok"])
        self.assert_schema(data)
        self.assertEqual(data["checks"][0]["status"], 503)
        self.assertEqual(data["checks"][0]["error"], "status_mismatch")
        self.assertEqual(err, "")
        self.assert_no_markers(out, err)

    def test_wrong_model_data_fails(self):
        self.state.models_auth = (200, json.dumps({
            "object": "list", "data": [{"id": "other-" + MODEL_MARKER}]}).encode())
        code, out, err = self.run_verify()
        data = json.loads(out)
        self.assertEqual(code, 1)
        self.assertFalse(data["ok"])
        self.assertEqual(data["checks"][3]["error"], "model_not_listed")
        self.assertFalse(data["checks"][3]["model_listed"])
        self.assert_schema(data)
        self.assert_no_markers(out, err)

    def test_wrong_chat_content_fails(self):
        self.state.chat = (200, json.dumps({
            "model": MODEL_MARKER,
            "choices": [{"message": {"role": "assistant",
                                     "content": ANSWER_MARKER + "_changed"}}]}).encode())
        code, out, err = self.run_verify()
        data = json.loads(out)
        self.assertEqual(code, 1)
        self.assertEqual(data["checks"][4]["error"], "content_mismatch")
        self.assertFalse(data["checks"][4]["content_match"])
        self.assert_schema(data)
        self.assert_no_markers(out, err)

    def test_wrong_chat_model_fails(self):
        self.state.chat = (200, json.dumps({
            "model": "other-" + MODEL_MARKER,
            "choices": [{"message": {"role": "assistant", "content": ANSWER_MARKER}}]}).encode())
        code, out, err = self.run_verify()
        data = json.loads(out)
        self.assertEqual(code, 1)
        self.assertEqual(data["checks"][4]["error"], "model_field_mismatch")
        self.assertFalse(data["checks"][4]["model_match"])
        self.assert_schema(data)
        self.assert_no_markers(out, err)

    def test_unauthenticated_not_401_fails(self):
        self.state.models_unauth = (200, json.dumps({
            "object": "list", "data": [{"id": MODEL_MARKER}]}).encode())
        code, out, err = self.run_verify()
        data = json.loads(out)
        self.assertEqual(code, 1)
        self.assertEqual(data["checks"][1]["error"], "status_mismatch")
        self.assert_schema(data)
        self.assert_no_markers(out, err)

    def test_chat_503_fails(self):
        self.state.chat = (503, b"busy")
        code, out, err = self.run_verify()
        data = json.loads(out)
        self.assertEqual(code, 1)
        self.assertEqual(data["checks"][4]["error"], "status_mismatch")
        self.assert_schema(data)

    def test_redirect_not_followed(self):
        self.state.health = (302, b"")
        code, out, err = self.run_verify()
        data = json.loads(out)
        self.assertEqual(code, 1)
        self.assertEqual(self.state.trap_hits, 0)
        self.assertEqual(data["checks"][0]["error"], "status_mismatch")
        self.assert_schema(data)

    def test_non_object_json_rejected(self):
        self.state.models_auth = (200, json.dumps([MODEL_MARKER]).encode())
        code, out, err = self.run_verify()
        data = json.loads(out)
        self.assertEqual(code, 1)
        self.assertEqual(data["checks"][3]["error"], "json_not_object")
        self.assert_schema(data)
        self.assert_no_markers(out, err)

    def test_invalid_json_rejected(self):
        self.state.chat = (200, ("not json " + ANSWER_MARKER).encode())
        code, out, err = self.run_verify()
        data = json.loads(out)
        self.assertEqual(code, 1)
        self.assertEqual(data["checks"][4]["error"], "invalid_json")
        self.assert_schema(data)
        self.assert_no_markers(out, err)

    def test_schema_mismatch_rejected(self):
        self.state.models_auth = (200, json.dumps({"data": "not-a-list"}).encode())
        code, out, err = self.run_verify()
        data = json.loads(out)
        self.assertEqual(code, 1)
        self.assertEqual(data["checks"][3]["error"], "schema_mismatch")
        self.assert_schema(data)
        for chat in ({"model": MODEL_MARKER, "choices": []},
                     {"model": MODEL_MARKER, "choices": [{"message": {"content": 5}}]},
                     {"model": 5, "choices": [{"message": {"content": ANSWER_MARKER}}]}):
            self.state.chat = (200, json.dumps(chat).encode())
            code, out, err = self.run_verify()
            data = json.loads(out)
            self.assertEqual(code, 1)
            self.assertEqual(data["checks"][4]["error"], "schema_mismatch")
            self.assert_schema(data)
            self.assert_no_markers(out, err)

    def test_oversized_response_rejected(self):
        big = b"x" * (verify.MAX_RESPONSE_BYTES + 128) + ERROR_MARKER.encode()
        self.state.health = (200, big)
        code, out, err = self.run_verify()
        data = json.loads(out)
        self.assertEqual(code, 1)
        self.assertEqual(data["checks"][0]["error"], "response_too_large")
        self.assert_schema(data)
        self.assert_no_markers(out, err)
        self.state.health = (200, b"ok")
        self.state.models_auth = (200, big)
        code, out, err = self.run_verify()
        self.assertEqual(code, 1)
        self.assertEqual(json.loads(out)["checks"][3]["error"], "response_too_large")
        self.assert_no_markers(out, err)

    def test_timeout_reported(self):
        self.state.slow = 0.6
        code, out, err = self.run_verify(timeout=0.2)
        data = json.loads(out)
        self.assertEqual(code, 1)
        self.assertEqual(data["checks"][0]["error"], "timeout")
        self.assert_schema(data)
        self.assert_no_markers(out, err)

    def test_invalid_target_does_not_echo_url(self):
        for base in ("http://user:secretpw@127.0.0.1:%d" % self.server.server_address[1],
                     "http://localhost:%d" % self.server.server_address[1],
                     "http://127.0.0.2:8766", "http://192.0.2.1:8766",
                     "https://127.0.0.1:8766", "http://127.0.0.1:8766/v1",
                     "http://127.0.0.1"):
            with self.subTest(base=base):
                code, out, err = self.run_verify(base=base)
                data = json.loads(out)
                self.assertEqual(code, 2)
                self.assertEqual(data["error"], "invalid_target")
                self.assertNotIn("target", data)
                self.assert_schema(data)
                self.assertNotIn("secretpw", out + err)
                self.assertNotIn("user", out + err)
                self.assertNotIn(base, out + err)
        self.assertEqual(self.state.requests, 0)

    def test_key_file_failures_only_report_enum(self):
        unsafe = self.write_key(FAKE_KEY, mode=0o644, name="open4")
        empty = self.write_key("", name="empty4")
        for path in (os.path.join(self.tmp.name, "missing"), unsafe, empty):
            with self.subTest(path=path):
                code, out, err = self.run_verify(key_file=path)
                data = json.loads(out)
                self.assertEqual(code, 2)
                self.assertEqual(data["error"], "key_rejected")
                self.assertEqual(data["checks"], [])
                self.assert_schema(data)
                for word in ("permissions", "0600", "missing", "empty", "rejected:"):
                    self.assertNotIn(word, out)
                self.assert_no_markers(out, err)
        self.assertEqual(self.state.requests, 0)

    def test_proxy_environment_ignored(self):
        env = dict(os.environ, HTTP_PROXY="http://127.0.0.1:1", HTTPS_PROXY="http://127.0.0.1:1",
                   ALL_PROXY="http://127.0.0.1:1", http_proxy="http://127.0.0.1:1",
                   https_proxy="http://127.0.0.1:1", all_proxy="http://127.0.0.1:1")
        proc = subprocess.run([sys.executable, os.path.join(HERE, "verify.py"),
                               "--base", self.base, "--key-file", self.key_path,
                               "--model", MODEL_MARKER, "--question", QUESTION_MARKER,
                               "--expect", ANSWER_MARKER],
                              capture_output=True, text=True, env=env, timeout=60)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        data = json.loads(proc.stdout)
        self.assertTrue(data["ok"])
        self.assert_schema(data)
        self.assert_no_markers(proc.stdout, proc.stderr)

    def test_stdout_stderr_clean_on_failure(self):
        self.state.health = (503, json.dumps({"error": ERROR_MARKER}).encode())
        proc = subprocess.run([sys.executable, os.path.join(HERE, "verify.py"),
                               "--base", self.base, "--key-file", self.key_path,
                               "--model", MODEL_MARKER, "--question", QUESTION_MARKER,
                               "--expect", ANSWER_MARKER],
                              capture_output=True, text=True, timeout=60)
        self.assertEqual(proc.returncode, 1)
        self.assertEqual(proc.stderr, "")
        data = json.loads(proc.stdout)
        self.assertFalse(data["ok"])
        self.assert_schema(data)
        self.assert_no_markers(proc.stdout, proc.stderr)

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
