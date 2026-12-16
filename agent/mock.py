"""Deterministic loopback protocol fixture. Never executes tools or calls a model."""
import argparse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import time
from uuid import uuid4


GENERAL_TERMS = (
    "是什么", "什么是", "什么叫", "定义", "概念", "原理", "机理", "成因", "为什么",
    "区别", "分类", "特征", "特点", "作用", "含义",
)
GENERAL_REPLY = "坑槽是沥青路面局部材料散失后形成的凹坑，属于路面病害的一种。"


def is_general_question(text):
    return any(term in text for term in GENERAL_TERMS)


def route(text):
    if is_general_question(text):
        return "knowledge"
    for name, terms in {
        "simulation": ("仿真",), "optimization": ("优化",), "risk": ("风险",),
        "draft": ("报告", "草稿"), "knowledge": ("文献", "照片", "测速"),
        "cycling": ("骑行", "越线", "减速"), "distress": ("病害", "坑槽"),
    }.items():
        if any(term in text for term in terms):
            return name
    return "knowledge"


def reply(body):
    messages = body["messages"]
    if not isinstance(messages, list) or not 1 <= len(messages) <= 16:
        raise ValueError
    last = messages[-1]
    text = last["content"]
    if not isinstance(text, str):
        raise ValueError
    if last["role"] == "tool":
        call, = messages[-2]["tool_calls"]
        if not last["tool_call_id"] or call["id"] != last["tool_call_id"]:
            raise ValueError
        return {"content": "模拟 · 已收到工具响应"}
    if last["role"] != "user":
        raise ValueError
    response_format = body.get("response_format") or {}
    schema = response_format.get("json_schema") if isinstance(response_format, dict) else None
    if isinstance(schema, dict) and schema.get("name") == "general_concept_explanation":
        if "/refuse" in text:
            return {"content": json.dumps(
                {"scope": "refuse", "subject": "", "aspect": "不适用", "explanation": ""},
                ensure_ascii=False)}
        if "/long" in text:
            return {"content": json.dumps(
                {"scope": "general", "subject": "坑槽", "aspect": "定义",
                 "explanation": "坑槽" + "长" * 241}, ensure_ascii=False)}
        if "/cite" in text:
            return {"content": json.dumps(
                {"scope": "general", "subject": "坑槽", "aspect": "定义",
                 "explanation": "坑槽是一种路面病害，来源：https://example.invalid/page"},
                ensure_ascii=False)}
        return {"content": json.dumps(
            {"scope": "general", "subject": "坑槽", "aspect": "定义",
             "explanation": GENERAL_REPLY}, ensure_ascii=False)}
    if body.get("tools"):
        name = route(text)
        offered = {tool["function"]["name"] for tool in body["tools"]}
        if name not in offered:
            raise ValueError
        # Deliberately invalid completions exercise the caller's rejection path.
        function = {"name": "shell" if text == "/unknown" else name,
                    "arguments": '{"path":"../x"}' if text == "/args" else "{}"}
        call = {"id": "call_" + uuid4().hex, "type": "function", "function": function}
        return {"content": None, "tool_calls": [call] * (2 if text == "/many" else 1)}
    if messages[0].get("role") == "system" and messages[0]["content"].startswith("Return only one intent:"):
        return {"content": route(text)}
    previous = [m["content"] for m in messages[:-1] if m["role"] == "user"]
    if text == "上一句" and previous:
        text = previous[-1]
    return {"content": "模拟 · " + text}


def make_mock(port, delay=1.0):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def send(self, code, data):
            raw = json.dumps(data, ensure_ascii=False).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def do_POST(self):
            try:
                self.chat()
            except (BrokenPipeError, ConnectionResetError):
                pass
            except (KeyError, TypeError, ValueError, IndexError, AttributeError, RecursionError):
                self.send(400, {"error": {"message": "invalid fixture request"}})

        def chat(self):
            hosts = {f"{name}:{self.server.server_port}" for name in ("localhost", "127.0.0.1")}
            if self.path != "/v1/chat/completions" or self.headers.get("Host") not in hosts:
                return self.send(404, {})
            size = int(self.headers.get("Content-Length", "0"))
            if not 0 < size <= 65536 or self.headers.get_content_type() != "application/json":
                raise ValueError
            body = json.loads(self.rfile.read(size))
            if body["model"] != "ct-mock" or type(body.get("stream", False)) is not bool:
                raise ValueError
            message = reply(body)
            text = body["messages"][-1]["content"]
            if text == "/slow":
                time.sleep(delay)
            if text == "/down":
                return self.send(503, {"error": {"message": "simulated outage"}})
            if text == "/bad":
                return self.send(200, {"unexpected": True})
            meta = dict(id="chatcmpl-" + uuid4().hex, model="ct-mock", created=int(time.time()))
            finish = "tool_calls" if "tool_calls" in message else "stop"
            if not body.get("stream"):
                choice = dict(index=0, message=dict(role="assistant", **message), finish_reason=finish)
                return self.send(200, dict(meta, object="chat.completion", choices=[choice]))
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.end_headers()
            deltas = [{"role": "assistant"}]
            if finish == "tool_calls":
                deltas.append({"tool_calls": [dict(call, index=i)
                                              for i, call in enumerate(message["tool_calls"])]})
            else:
                value = message["content"]
                deltas.extend({"content": value[i:i+8]} for i in range(0, len(value), 8))
            for delta in deltas + [{}]:
                choice = dict(index=0, delta=delta, finish_reason=None if delta else finish)
                chunk = dict(meta, object="chat.completion.chunk", choices=[choice])
                self.wfile.write(("data: " + json.dumps(chunk) + "\n\n").encode())
                self.wfile.flush()
            self.wfile.write(b"data: [DONE]\n\n")

    return ThreadingHTTPServer(("127.0.0.1", port), Handler)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8767)
    parser.add_argument("--delay", type=float, default=1.0)
    args = parser.parse_args()
    if not 1024 <= args.port <= 65535 or not 0 < args.delay <= 30:
        parser.error("use port 1024..65535 and delay in (0,30] seconds")
    with make_mock(args.port, args.delay) as server:
        print(f"ct-mock http://127.0.0.1:{server.server_port}/v1", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
