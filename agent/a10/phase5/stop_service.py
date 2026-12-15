#!/usr/bin/env python3
"""Verified read-only check and explicit graceful stop for the dedicated loopback service.

Default mode is read-only verification. Actual termination requires the explicit
--stop flag. Any failed check exits non-zero without sending a signal.

Checks (all must pass):
  - pid file is a regular non-symlink file with a numeric PID
  - /proc/<pid>/cmdline matches the exact dedicated vllm serve invocation
  - process uid is the expected service uid and the state is not zombie
  - exactly one LISTEN socket on 127.0.0.1:<port> (none on tcp6 or other addresses),
    and its socket inode is held by the verified PID (requires same uid / ptrace access)
  - GPU compute-app PIDs belong to the verified process tree
  - vLLM /metrics on loopback reports num_requests_running == 0 and waiting == 0
    (a missing or unreadable metric fails closed)
  - GPU utilization sample is supplementary (threshold 2%, not relaxed)

Stop mode uses a Linux pidfd: pidfd_open, identity re-check on the same pidfd
target, then exactly one pidfd_send_signal(SIGTERM). There is no fallback to a
plain PID kill or SIGKILL. Weights and configuration are never touched.
"""
import argparse
import http.client
import json
import os
import re
import select
import signal
import stat
import subprocess
import sys
import time

SCHEMA = "ct-p5-stop-v1"
MAX_GPU_UTIL = 2
METRIC_LINE = re.compile(r"^(vllm:num_requests_(?:running|waiting|waiting_by_reason))(?:\{[^}]*\})?\s+(\S+)\s*$")


class StopError(Exception):
    def __init__(self, code, reason):
        super().__init__(reason)
        self.code = code
        self.reason = reason


class System:
    """Real Linux sources. Tests inject a fake with the same methods."""

    def lstat(self, path):
        try:
            info = os.lstat(path)
        except OSError:
            return None
        return {"mode": info.st_mode, "uid": info.st_uid, "size": info.st_size,
                "symlink": stat.S_ISLNK(info.st_mode), "regular": stat.S_ISREG(info.st_mode),
                "directory": stat.S_ISDIR(info.st_mode)}

    def read_bytes(self, path):
        with open(path, "rb") as stream:
            return stream.read(1 << 20)

    def read_text(self, path):
        return self.read_bytes(path).decode("utf-8", "replace")

    def listdir(self, path):
        return os.listdir(path)

    def readlink(self, path):
        return os.readlink(path)

    def run(self, argv, timeout=15):
        try:
            result = subprocess.run(argv, capture_output=True, text=True, timeout=timeout)
        except (OSError, subprocess.SubprocessError):
            return 127, "", ""
        return result.returncode, result.stdout, result.stderr

    def http_get(self, host, port, path, timeout=8):
        connection = http.client.HTTPConnection(host, port, timeout=timeout)
        try:
            connection.request("GET", path)
            response = connection.getresponse()
            return response.status, response.read()
        except (OSError, http.client.HTTPException):
            return None, b""
        finally:
            connection.close()

    def pidfd_open(self, pid):
        return os.pidfd_open(pid)

    def pidfd_send_signal(self, descriptor, signum):
        signal.pidfd_send_signal(descriptor, signum)

    def wait_pidfd(self, descriptor, timeout):
        ready, _, _ = select.select([descriptor], [], [], timeout)
        return bool(ready)

    def close(self, descriptor):
        os.close(descriptor)

    def monotonic(self):
        return time.monotonic()

    def sleep(self, seconds):
        time.sleep(seconds)


class Config:
    def __init__(self, args):
        self.pid_file = args.pid_file
        self.port = args.port
        self.uid = args.uid
        self.service_dir = args.service_dir.rstrip("/")
        self.model_name = args.model_name
        self.stop_timeout = args.stop_timeout


def parse_tcp_listeners(text, port):
    rows = []
    for line in text.splitlines()[1:]:
        fields = line.split()
        if len(fields) < 10 or fields[3] != "0A":
            continue
        addr, _, hex_port = fields[1].partition(":")
        try:
            if int(hex_port, 16) != port:
                continue
            uid = int(fields[7])
        except ValueError:
            continue
        rows.append({"addr": addr, "uid": uid, "inode": fields[9]})
    return rows


def proc_stat(system, pid):
    text = system.read_text(f"/proc/{pid}/stat")
    rest = text.rsplit(") ", 1)[1].split()
    return {"state": rest[0], "ppid": int(rest[1]), "starttime": int(rest[19])}


def proc_uid(system, pid):
    for line in system.read_text(f"/proc/{pid}/status").splitlines():
        if line.startswith("Uid:"):
            return int(line.split()[1])
    return None


def read_cmdline(system, pid):
    raw = system.read_bytes(f"/proc/{pid}/cmdline")
    return [part for part in raw.decode("utf-8", "replace").split("\0") if part]


def check_cmdline(argv, service_dir, model_name, port):
    def unique(flag, value):
        positions = [i for i, item in enumerate(argv) if item == flag]
        return (len(positions) == 1 and positions[0] + 1 < len(argv)
                and argv[positions[0] + 1] == value)
    return (len(argv) >= 8
            and "python" in os.path.basename(argv[0])
            and (argv[1] == "vllm" or argv[1].endswith("/vllm"))
            and argv[2] == "serve"
            and argv[3] == service_dir + "/model"
            and unique("--served-model-name", model_name)
            and unique("--host", "127.0.0.1")
            and unique("--port", str(port)))


def process_tree(system, root_pid):
    parents = {}
    for name in system.listdir("/proc"):
        if not name.isdigit() or int(name) <= 1:
            continue
        try:
            parents[int(name)] = proc_stat(system, int(name))["ppid"]
        except (OSError, IndexError, ValueError):
            continue
    result = set()
    for pid in parents:
        current, seen = pid, set()
        while current in parents and current not in seen:
            if current == root_pid:
                result.add(pid)
                break
            seen.add(current)
            current = parents[current]
        else:
            if current == root_pid:
                result.add(pid)
    return result


def socket_owned(system, pid, inode):
    try:
        descriptors = system.listdir(f"/proc/{pid}/fd")
    except OSError:
        raise StopError(2, "fd_access_denied_run_as_service_uid") from None
    target = f"socket:[{inode}]"
    for descriptor in descriptors:
        try:
            if system.readlink(f"/proc/{pid}/fd/{descriptor}") == target:
                return True
        except OSError:
            raise StopError(2, "fd_access_denied_run_as_service_uid") from None
    return False


def parse_request_metrics(text):
    sums = {"running": None, "waiting": None, "waiting_by_reason": 0.0}
    for line in text.splitlines():
        match = METRIC_LINE.match(line.strip())
        if not match:
            continue
        name, raw = match.group(1), match.group(2)
        try:
            value = float(raw)
        except ValueError:
            continue
        if name == "vllm:num_requests_running":
            sums["running"] = (sums["running"] or 0.0) + value
        elif name == "vllm:num_requests_waiting":
            sums["waiting"] = (sums["waiting"] or 0.0) + value
        elif name == "vllm:num_requests_waiting_by_reason":
            sums["waiting_by_reason"] += value
    return sums


def gpu_apps(system):
    code, out, _ = system.run(["nvidia-smi", "--query-compute-apps=pid",
                               "--format=csv,noheader,nounits"])
    if code != 0:
        raise StopError(2, "gpu_query_failed")
    return sorted({int(item) for item in out.replace(" ", "").splitlines() if item.isdigit()})


def gpu_util(system):
    code, out, _ = system.run(["nvidia-smi", "--query-gpu=utilization.gpu",
                               "--format=csv,noheader,nounits"])
    if code != 0:
        return None
    values = [item.strip() for item in out.splitlines() if item.strip().isdigit()]
    return int(values[0]) if values else None


def verify(system, cfg):
    info = system.lstat(cfg.pid_file)
    if info is None:
        raise StopError(2, "pid_file_missing")
    if info["symlink"] or not info["regular"]:
        raise StopError(2, "pid_file_unsafe")
    raw = system.read_text(cfg.pid_file).strip()
    if not raw.isdigit() or int(raw) <= 1:
        raise StopError(2, "pid_invalid")
    pid = int(raw)
    if system.lstat(f"/proc/{pid}") is None:
        raise StopError(2, "process_missing")

    argv = read_cmdline(system, pid)
    if not check_cmdline(argv, cfg.service_dir, cfg.model_name, cfg.port):
        raise StopError(2, "cmdline_mismatch")
    if proc_uid(system, pid) != cfg.uid:
        raise StopError(2, "process_uid_mismatch")
    stat_info = proc_stat(system, pid)
    if stat_info["state"] == "Z":
        raise StopError(2, "process_zombie")

    tree = process_tree(system, pid)
    if pid not in tree:
        raise StopError(2, "process_tree_missing")

    listeners = parse_tcp_listeners(system.read_text("/proc/net/tcp"), cfg.port)
    listeners6 = parse_tcp_listeners(system.read_text("/proc/net/tcp6"), cfg.port)
    if len(listeners) != 1 or listeners[0]["addr"] != "0100007F":
        raise StopError(2, "listener_not_unique_loopback")
    if listeners6:
        raise StopError(2, "listener_ipv6_present")
    if listeners[0]["uid"] != cfg.uid:
        raise StopError(2, "listener_uid_mismatch")
    if not socket_owned(system, pid, listeners[0]["inode"]):
        raise StopError(2, "listener_not_owned_by_target")

    apps = gpu_apps(system)
    if not apps:
        raise StopError(2, "gpu_process_missing")
    if any(app not in tree for app in apps):
        raise StopError(2, "gpu_process_outside_tree")
    util = gpu_util(system)
    if util is not None and util > MAX_GPU_UTIL:
        raise StopError(2, "gpu_busy")

    status, body = system.http_get("127.0.0.1", cfg.port, "/metrics", timeout=8)
    if status != 200:
        raise StopError(2, "metrics_unavailable")
    sums = parse_request_metrics(body.decode("utf-8", "replace"))
    if sums["running"] is None or sums["waiting"] is None:
        raise StopError(2, "metrics_missing")
    if sums["running"] != 0 or sums["waiting"] != 0 or sums["waiting_by_reason"] != 0:
        raise StopError(2, "requests_in_flight")

    evidence = {
        "schema": SCHEMA,
        "mode": "check_only",
        "ok": True,
        "pid": pid,
        "uid": cfg.uid,
        "port": cfg.port,
        "checks": {
            "pid_file": True,
            "cmdline": True,
            "process_uid": True,
            "listener_unique_loopback": True,
            "listener_owned_by_target": True,
            "gpu_apps_in_tree": True,
            "gpu_apps": len(apps),
            "gpu_util_percent": util,
            "gpu_util_supplementary": util is None or util <= MAX_GPU_UTIL,
            "metrics_present": True,
            "requests_running": sums["running"],
            "requests_waiting": sums["waiting"],
        },
    }
    state = {"pid": pid, "starttime": stat_info["starttime"], "tree": tree}
    return evidence, state


def stop(system, cfg, state, evidence):
    pid = state["pid"]
    try:
        descriptor = system.pidfd_open(pid)
    except (AttributeError, NotImplementedError):
        raise StopError(2, "pidfd_unavailable_no_signal_sent") from None
    except OSError:
        raise StopError(2, "pidfd_open_failed_no_signal_sent") from None
    try:
        again = proc_stat(system, pid)
        argv = read_cmdline(system, pid)
        if (again["starttime"] != state["starttime"]
                or not check_cmdline(argv, cfg.service_dir, cfg.model_name, cfg.port)):
            raise StopError(2, "target_changed_no_signal_sent")
        try:
            system.pidfd_send_signal(descriptor, signal.SIGTERM)
        except (AttributeError, NotImplementedError):
            raise StopError(2, "pidfd_signal_unavailable_no_signal_sent") from None
        except OSError:
            raise StopError(2, "pidfd_signal_failed_no_retry") from None
        deadline = system.monotonic() + cfg.stop_timeout
        exited = False
        while system.monotonic() < deadline:
            if system.wait_pidfd(descriptor, 0.5):
                exited = True
                break
        if not exited:
            raise StopError(1, "target_did_not_exit_within_timeout")
    finally:
        try:
            system.close(descriptor)
        except OSError:
            pass

    remaining = parse_tcp_listeners(system.read_text("/proc/net/tcp"), cfg.port)
    if remaining:
        raise StopError(1, "listener_still_present")
    gpu_deadline = system.monotonic() + 10.0
    stuck = []
    while True:
        apps = gpu_apps(system)
        stuck = [app for app in apps if app in state["tree"]]
        if not stuck or system.monotonic() >= gpu_deadline:
            break
        system.sleep(0.5)
    if stuck:
        raise StopError(1, "gpu_process_still_present")

    evidence["mode"] = "stop"
    evidence["stopped"] = True
    evidence["exit_verified"] = True
    return evidence


def execute(system, cfg, stop_requested):
    try:
        evidence, state = verify(system, cfg)
    except StopError as exc:
        return exc.code, {"schema": SCHEMA, "ok": False,
                          "mode": "stop" if stop_requested else "check_only",
                          "error": exc.reason}
    if stop_requested:
        try:
            evidence = stop(system, cfg, state, evidence)
        except StopError as exc:
            return exc.code, {"schema": SCHEMA, "mode": "stop", "ok": False,
                              "error": exc.reason, "signal_sent": "sigterm_once_or_none"}
    return 0, evidence


def build_parser():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pid-file", default=os.getenv("CT_P5_PID_FILE", "/mnt/workspace/qwen3-14b/run/server.pid"))
    parser.add_argument("--port", type=int, default=int(os.getenv("CT_P5_PORT", "8766")))
    parser.add_argument("--uid", type=int, default=int(os.getenv("CT_P5_UID", "65534")))
    parser.add_argument("--service-dir", default=os.getenv("CT_P5_SERVICE_DIR", "/mnt/workspace/qwen3-14b"))
    parser.add_argument("--model-name", default=os.getenv("CT_P5_MODEL_NAME", "ct-candidate"))
    parser.add_argument("--stop-timeout", type=float, default=60.0)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--check-only", action="store_true", help="read-only verification (default)")
    mode.add_argument("--stop", action="store_true",
                      help="after all checks pass, send one SIGTERM via Linux pidfd")
    return parser


def main(argv=None):
    args = build_parser().parse_args(argv)
    code, result = execute(System(), Config(args), bool(args.stop))
    print(json.dumps(result, ensure_ascii=False, sort_keys=True))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
