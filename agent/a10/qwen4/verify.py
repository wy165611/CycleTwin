#!/usr/bin/env python3
"""Qwen4 baseline live verification. Reads the loopback API key in-process, never prints it."""
import argparse
import base64
import http.client
import io
import json
import os
from pathlib import Path
import re
import stat
import sys
import time
from datetime import datetime, timezone

from PIL import Image, ImageDraw

HOST = "127.0.0.1"
PORT = 8770
MODEL_LABEL = "ct-qwen4-candidate"
REGISTERED_TOOLS = ("knowledge", "distress", "cycling", "draft")
BASE_DIR = "/mnt/workspace/qwen4-35b-a3b"


def read_key(path):
    info = os.lstat(path)
    if stat.S_ISLNK(info.st_mode) or not stat.S_ISREG(info.st_mode):
        raise SystemExit("key file must be regular non-symlink")
    if info.st_mode & 0o077:
        raise SystemExit("key file permission not 0600")
    key = Path(path).read_text(encoding="ascii").strip()
    if not key:
        raise SystemExit("empty key file")
    return key


class Client:
    def __init__(self, key):
        self.key = key

    def request(self, method, path, body=None, auth="key", timeout=180):
        conn = http.client.HTTPConnection(HOST, PORT, timeout=timeout)
        headers = {}
        raw = None
        if body is not None:
            raw = json.dumps(body, ensure_ascii=False).encode("utf-8")
            headers["Content-Type"] = "application/json"
        if auth == "key":
            headers["Authorization"] = "Bearer " + self.key
        elif auth == "wrong":
            headers["Authorization"] = "Bearer wrong-key-" + "x" * 40
        t0 = time.monotonic()
        try:
            conn.request(method, path, raw, headers)
            resp = conn.getresponse()
            data = resp.read()
            elapsed = time.monotonic() - t0
            try:
                parsed = json.loads(data)
            except ValueError:
                parsed = {"raw_preview": data[:300].decode("utf-8", "replace")}
            return resp.status, parsed, elapsed
        finally:
            conn.close()

    def stream_chat(self, body, timeout=180):
        conn = http.client.HTTPConnection(HOST, PORT, timeout=timeout)
        headers = {"Content-Type": "application/json", "Authorization": "Bearer " + self.key}
        raw = json.dumps(body, ensure_ascii=False).encode("utf-8")
        t0 = time.monotonic()
        first_content = None
        first_any = None
        text = []
        usage = None
        timings = None
        finish = None
        frame_count = 0
        try:
            conn.request("POST", "/v1/chat/completions", raw, headers)
            resp = conn.getresponse()
            status = resp.status
            while True:
                line = resp.fp.readline()
                if not line:
                    break
                line = line.decode("utf-8", "replace").strip()
                if not line.startswith("data: "):
                    continue
                payload = line[6:]
                if payload == "[DONE]":
                    break
                try:
                    obj = json.loads(payload)
                except ValueError:
                    continue
                frame_count += 1
                if obj.get("usage"):
                    usage = obj["usage"]
                if obj.get("timings"):
                    timings = obj["timings"]
                choices = obj.get("choices") or []
                if not choices:
                    continue
                choice = choices[0]
                delta = choice.get("delta") or {}
                if first_any is None:
                    first_any = time.monotonic() - t0
                if first_content is None and (delta.get("content") or delta.get("tool_calls")):
                    first_content = time.monotonic() - t0
                if isinstance(delta.get("content"), str):
                    text.append(delta["content"])
                if choice.get("finish_reason"):
                    finish = choice["finish_reason"]
            total = time.monotonic() - t0
            return dict(status=status, ttft_s=round(first_content or 0.0, 4),
                        first_any_s=round(first_any or 0.0, 4), total_s=round(total, 4),
                        frames=frame_count, content="".join(text), usage=usage,
                        timings=timings, finish_reason=finish)
        finally:
            conn.close()

    def tokenize(self, content):
        status, data, _ = self.request("POST", "/tokenize", {"content": content}, timeout=60)
        if status != 200 or "tokens" not in data:
            raise RuntimeError(f"tokenize failed status={status}")
        return len(data["tokens"])


def png_b64(img):
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return base64.b64encode(buf.getvalue()).decode("ascii")


def synthetic_images():
    images = {}
    for name, color in (("red", (220, 30, 30)), ("blue", (30, 60, 220))):
        img = Image.new("RGB", (320, 320), (245, 245, 245))
        ImageDraw.Draw(img).rectangle((70, 70, 250, 250), fill=color)
        images[name] = png_b64(img)
    for name, has_crack in (("crack", True), ("clean", False)):
        img = Image.new("RGB", (320, 320), (130, 130, 130))
        if has_crack:
            ImageDraw.Draw(img).line(
                [(160, 20), (145, 80), (175, 140), (140, 200), (170, 260), (155, 300)],
                fill=(10, 10, 10), width=10, joint="curve")
        images[name] = png_b64(img)
    big = Image.new("RGB", (2048, 2048), (245, 245, 245))
    ImageDraw.Draw(big).rectangle((512, 512, 1536, 1536), fill=(30, 60, 220))
    images["big_blue"] = png_b64(big)
    return images


def tools():
    return [{"type": "function", "function": {
        "name": name,
        "description": {
            "knowledge": "检索本地文献原文并返回页码与摘录",
            "distress": "查询已授权道路病害记录",
            "cycling": "汇总匿名骑行统计",
            "draft": "由本地只读工具生成养护核查草稿",
        }[name],
        "strict": True,
        "parameters": {"type": "object", "properties": {}, "additionalProperties": False},
    }} for name in REGISTERED_TOOLS]


def check_tool_choice(response, require_name=None):
    choice = (response.get("choices") or [{}])[0]
    message = choice.get("message") or {}
    calls = message.get("tool_calls") or []
    names = []
    for call in calls:
        try:
            names.append(call["function"]["name"])
            if call.get("type") != "function":
                return dict(pass_=False, reason="non_function_call")
            if json.loads(call["function"]["arguments"]) != {}:
                return dict(pass_=False, reason="non_empty_arguments")
            if not isinstance(call.get("id"), str) or not call["id"]:
                return dict(pass_=False, reason="missing_call_id")
        except Exception:
            return dict(pass_=False, reason="malformed_call")
    ok = choice.get("finish_reason") == "tool_calls" and bool(calls) and \
        all(name in REGISTERED_TOOLS for name in names)
    if require_name is not None and require_name not in names:
        ok = False
    result = dict(pass_=ok, finish_reason=choice.get("finish_reason"),
                  tool_names=names, call_count=len(calls),
                  registered_readonly_only=all(name in REGISTERED_TOOLS for name in names),
                  executed=False)
    if require_name is not None:
        result["expected_tool"] = require_name
    return result


def find_server_pid():
    for entry in Path("/proc").iterdir():
        if not entry.name.isdigit():
            continue
        try:
            cmd = (entry / "cmdline").read_bytes()
        except OSError:
            continue
        if b"llama-server" in cmd and b"8770" in cmd:
            text = cmd.replace(b"\x00", b" ").decode("utf-8", "replace")
            if "--port 8770" in text:
                return int(entry.name)
    return None


def env_checks(key, log_path):
    text = key.encode()
    log = Path(log_path).read_bytes()
    pid = find_server_pid()
    result = dict(pid=pid, server_uid=None, key_in_log=text in log,
                  key_in_cmdline=None, cmdline_flags={}, loopback_only=None)
    if pid:
        cmd = Path(f"/proc/{pid}/cmdline").read_bytes()
        result["key_in_cmdline"] = text in cmd
        parts = cmd.replace(b"\x00", b" ").decode("utf-8", "replace").split()
        for flag in ("--host", "--port", "--ctx-size", "--parallel", "--cache-type-k",
                     "--cache-type-v", "--override-tensor", "--image-min-tokens",
                     "--image-max-tokens", "--fit", "--spec-type", "--no-webui",
                     "--api-key-file"):
            result["cmdline_flags"][flag] = flag in parts
        try:
            status = Path(f"/proc/{pid}/status").read_text()
            uid_line = [line for line in status.splitlines() if line.startswith("Uid:")][0]
            result["server_uid"] = int(uid_line.split()[1])
        except Exception:
            pass
    tcp = Path("/proc/net/tcp").read_text().splitlines()[1:]
    loopback_listen = False
    other_listen = False
    for line in tcp:
        fields = line.split()
        local, state = fields[1], fields[3]
        if state != "0A":
            continue
        addr, port_hex = local.split(":")
        if int(port_hex, 16) != 8770:
            continue
        if addr == "0100007F":
            loopback_listen = True
        else:
            other_listen = True
    result["loopback_only"] = loopback_listen and not other_listen
    return result


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--key-file", required=True)
    parser.add_argument("--out", required=True)
    parser.add_argument("--log", default=f"{BASE_DIR}/logs/serve_baseline.log")
    args = parser.parse_args()
    key = read_key(args.key_file)
    client = Client(key)
    result = {"checked_utc": datetime.now(timezone.utc).isoformat(),
              "host": HOST, "port": PORT, "model_label_expected": MODEL_LABEL,
              "synthetic_only": True}
    base = {"model": MODEL_LABEL, "temperature": 0,
            "chat_template_kwargs": {"enable_thinking": False}}

    # Auth and model label
    st_health, health, _ = client.request("GET", "/health", auth=None)
    st_m_no, _, _ = client.request("GET", "/v1/models", auth=None)
    st_m_wrong, _, _ = client.request("GET", "/v1/models", auth="wrong")
    st_m_ok, models, _ = client.request("GET", "/v1/models")
    ids = [m.get("id") for m in models.get("data", [])] if isinstance(models, dict) else []
    st_c_no, _, _ = client.request("POST", "/v1/chat/completions", {
        "model": MODEL_LABEL, "messages": [{"role": "user", "content": "hi"}], "max_tokens": 1}, auth=None)
    st_c_wrong, _, _ = client.request("POST", "/v1/chat/completions", {
        "model": MODEL_LABEL, "messages": [{"role": "user", "content": "hi"}], "max_tokens": 1}, auth="wrong")
    result["auth"] = dict(health_status=st_health, models_unauth=st_m_no,
                          models_wrong_key=st_m_wrong, models_auth=st_m_ok,
                          chat_unauth=st_c_no, chat_wrong_key=st_c_wrong,
                          model_ids=ids, label_match=ids == [MODEL_LABEL])
    result["env"] = env_checks(key, args.log)

    # Simple arithmetic with usage/timings
    st, data, wall = client.request("POST", "/v1/chat/completions", dict(
        base, messages=[{"role": "user", "content": "只回答一个整数：17+24等于几？"}], max_tokens=16))
    choice = (data.get("choices") or [{}])[0]
    result["arithmetic"] = dict(status=st, wall_s=round(wall, 4),
        content=(choice.get("message") or {}).get("content"),
        finish_reason=choice.get("finish_reason"), model=data.get("model"),
        usage=data.get("usage"), timings=data.get("timings"))

    # Streaming TTFT and generation speed (unique prefix = cold cache)
    nonce = "syn-" + str(int(time.time() * 1000))
    question = f"【{nonce}】请用中文写一段约120字的合成道路巡检说明，不要列出真实地点。"
    stream = client.stream_chat(dict(base, stream=True, stream_options={"include_usage": True},
        messages=[{"role": "user", "content": question}], max_tokens=160))
    prompt_tokens = (stream.get("usage") or {}).get("prompt_tokens") or 0
    completion_tokens = (stream.get("usage") or {}).get("completion_tokens") or 0
    gen_window = max(stream["total_s"] - stream["ttft_s"], 1e-6)
    result["stream"] = dict(
        status=stream["status"], ttft_s=stream["ttft_s"], first_any_s=stream["first_any_s"],
        total_s=stream["total_s"], frames=stream["frames"], finish_reason=stream["finish_reason"],
        usage=stream["usage"], content_chars=len(stream["content"]),
        client_tokens_per_s=round(completion_tokens / gen_window, 2),
        timings=stream["timings"])
    # Warm repeat of identical streaming request
    warm = client.stream_chat(dict(base, stream=True, stream_options={"include_usage": True},
        messages=[{"role": "user", "content": question}], max_tokens=160))
    result["stream_warm"] = dict(status=warm["status"], ttft_s=warm["ttft_s"],
        total_s=warm["total_s"], usage=warm["usage"], timings=warm["timings"])
    # Non-stream full-question time and server timings
    st, data, wall = client.request("POST", "/v1/chat/completions", dict(
        base, messages=[{"role": "user", "content": question + "（第二遍）"}], max_tokens=160))
    choice = (data.get("choices") or [{}])[0]
    result["nonstream"] = dict(status=st, full_wall_s=round(wall, 4),
        usage=data.get("usage"), timings=data.get("timings"),
        finish_reason=choice.get("finish_reason"),
        content_chars=len((choice.get("message") or {}).get("content") or ""))

    # Registered read-only tools: text
    tdefs = tools()
    text_tool_q = {
        "distress": "请查询这条合成道路的病害记录数量，调用已注册的只读工具。",
        "cycling": "请汇总合成骑行样本的越线率，调用已注册的只读工具。",
    }
    result["text_tools"] = {}
    for expected, q in text_tool_q.items():
        st, data, wall = client.request("POST", "/v1/chat/completions", dict(
            base, messages=[{"role": "user", "content": q}], tools=tdefs,
            tool_choice="required", parallel_tool_calls=False, max_tokens=128))
        check = check_tool_choice(data, require_name=expected)
        result["text_tools"][expected] = dict(status=st, wall_s=round(wall, 4),
                                              usage=data.get("usage"), **check)

    # Synthetic vision images + image/tool checks
    images = synthetic_images()
    result["vision"] = {}

    def ask_image(name, question, max_tokens=64):
        body = dict(base, messages=[{"role": "user", "content": [
            {"type": "text", "text": question},
            {"type": "image_url", "image_url": {"url": "data:image/png;base64," + images[name]}}]}],
            max_tokens=max_tokens)
        st, data, wall = client.request("POST", "/v1/chat/completions", body)
        choice = (data.get("choices") or [{}])[0]
        return dict(status=st, wall_s=round(wall, 4),
                    content=((choice.get("message") or {}).get("content") or "").strip(),
                    finish_reason=choice.get("finish_reason"), usage=data.get("usage"),
                    timings=data.get("timings"))

    color_q = "图中方块是什么颜色？只回答颜色。"
    for name, expected, other in (("red", "红色", "蓝色"), ("blue", "蓝色", "红色")):
        out = ask_image(name, color_q)
        out["expected"] = expected
        out["pass_"] = expected in out["content"] and other not in out["content"]
        result["vision"][f"color_{name}"] = out
    crack_q = "这是一张合成道路表面图片。图中是否有明显的黑色裂缝？只回答“有”或“无”。"
    for name, expected, other in (("crack", "有", "无"), ("clean", "无", "有")):
        out = ask_image(name, crack_q)
        out["expected"] = expected
        out["pass_"] = out["content"] == expected
        result["vision"][f"crack_{name}"] = out
    big = ask_image("big_blue", color_q)
    big["expected"] = "蓝色"
    big["pass_"] = "蓝色" in big["content"]
    result["vision"]["max_2048"] = big

    # Image + tools (auto and required)
    image_tool_prompt = "这是一张合成道路病害图片，请调用合适工具查询这条合成道路的病害记录。"
    result["image_tools"] = {}
    for choice_mode in ("auto", "required"):
        body = dict(base, messages=[{"role": "user", "content": [
            {"type": "text", "text": image_tool_prompt},
            {"type": "image_url", "image_url": {"url": "data:image/png;base64," + images["crack"]}}]}],
            tools=tdefs, tool_choice=choice_mode, parallel_tool_calls=False, max_tokens=128)
        st, data, wall = client.request("POST", "/v1/chat/completions", body)
        out = dict(status=st, wall_s=round(wall, 4), usage=data.get("usage"), **check_tool_choice(data))
        out["expected_tool"] = "distress"
        out["pass_"] = out["pass_"] and "distress" in out["tool_names"]
        result["image_tools"][choice_mode] = out

    # Near-full context and no silent truncation
    filler = "合成巡检记录仅用于上下文边界测试。"
    marker = "\n最后出现的编号是：6041。请只回答该编号。"

    def build_content(target_raw_tokens, tail=marker):
        lo, hi = 1, 1
        while client.tokenize(filler * hi + tail) < target_raw_tokens:
            hi *= 2
            if hi > 100000:
                break
        while lo + 1 < hi:
            mid = (lo + hi) // 2
            if client.tokenize(filler * mid + tail) >= target_raw_tokens:
                hi = mid
            else:
                lo = mid
        text = filler * hi + tail
        return text, client.tokenize(text)

    near_text, near_raw = build_content(15500)
    st, data, wall = client.request("POST", "/v1/chat/completions", dict(
        base, messages=[{"role": "user", "content": near_text}], max_tokens=64), timeout=240)
    choice = (data.get("choices") or [{}])[0]
    content = (choice.get("message") or {}).get("content") or ""
    usage = data.get("usage") or {}
    result["near_context"] = dict(status=st, wall_s=round(wall, 4),
        raw_content_tokens=near_raw, usage=usage,
        finish_reason=choice.get("finish_reason"),
        answer=content.strip()[:80], answer_exact=content.strip() == "6041",
        prompt_tokens_accounted=usage.get("prompt_tokens", 0) >= near_raw,
        total_within_16384=usage.get("total_tokens", 99999) <= 16384,
        timings=data.get("timings"))

    over_text, over_raw = build_content(16450)
    st, data, wall = client.request("POST", "/v1/chat/completions", dict(
        base, messages=[{"role": "user", "content": over_text}], max_tokens=32), timeout=240)
    choice = (data.get("choices") or [{}])[0]
    usage = data.get("usage") or {}
    err = data.get("error") if isinstance(data, dict) else None
    result["over_context"] = dict(status=st, wall_s=round(wall, 4),
        raw_content_tokens=over_raw, error=(str(err)[:200] if err else None),
        usage=usage, finish_reason=choice.get("finish_reason"),
        rejected_explicitly=st != 200,
        silent_truncation=(st == 200 and usage.get("prompt_tokens", 0) < over_raw))

    long_tail = "\n请用中文写一段约300字的合成道路巡检说明，不要列出真实地点。"
    near_text2, near_raw2 = build_content(16250, long_tail)
    st, data, wall = client.request("POST", "/v1/chat/completions", dict(
        base, messages=[{"role": "user", "content": near_text2}], max_tokens=512), timeout=240)
    choice = (data.get("choices") or [{}])[0]
    usage = data.get("usage") or {}
    err = data.get("error") if isinstance(data, dict) else None
    result["overflow_generation"] = dict(status=st, wall_s=round(wall, 4),
        raw_content_tokens=near_raw2, error=(str(err)[:200] if err else None),
        usage=usage, finish_reason=choice.get("finish_reason"),
        prompt_tokens_accounted=usage.get("prompt_tokens", 0) >= near_raw2,
        total_within_16384=usage.get("total_tokens", 99999) <= 16384,
        explicit_finish_reason=(choice.get("finish_reason") in ("length", "stop")),
        silent_truncation=(st == 200 and usage.get("prompt_tokens", 0) < near_raw2))

    serialized = json.dumps(result, ensure_ascii=False, indent=2)
    if key in serialized:
        raise SystemExit("refusing to write result containing key")
    Path(args.out).write_text(serialized + "\n", encoding="utf-8")
    print(json.dumps({k: result[k] for k in ("auth", "env", "near_context", "over_context",
                                              "overflow_generation")}, ensure_ascii=False, indent=2))
    for name, value in (result.get("vision") or {}).items():
        print("vision", name, value.get("pass_"), repr(value.get("content")), value.get("usage"))
    for section in ("text_tools", "image_tools"):
        for name, value in (result.get(section) or {}).items():
            print(section, name, value.get("pass_"), value.get("tool_names"), value.get("finish_reason"))
    print("stream", result["stream"]["ttft_s"], result["stream"]["total_s"], result["stream"]["usage"])
    print("saved", args.out)


if __name__ == "__main__":
    main()
