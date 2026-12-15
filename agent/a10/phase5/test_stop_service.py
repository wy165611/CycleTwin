"""Offline stdlib tests for stop_service.py using fictional data and processes only."""
import os
import select
import signal
import stat
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import stop_service

PID = 4242
CHILD = 5555
UID = 65534
PORT = 8766
SERVICE = "/srv/model-dir"
MODEL = "ct-candidate"
INODE = "77777"
STARTTIME = "12345"
CMDLINE = ["/usr/bin/python", "/usr/bin/vllm", "serve", SERVICE + "/model",
           "--served-model-name", MODEL, "--host", "127.0.0.1", "--port", str(PORT),
           "--quantization", "awq"]
METRICS = ("# TYPE vllm:num_requests_running gauge\n"
           'vllm:num_requests_running{engine="0",model_name="ct-candidate"} 0.0\n'
           'vllm:num_requests_waiting{engine="0",model_name="ct-candidate"} 0.0\n')


class FakeSystem:
    def __init__(self):
        self.files = {}
        self.dirs = {}
        self.links = {}
        self.stats = {}
        self.denied_dirs = set()
        self.run_results = {}
        self.http = {}
        self.pidfd_opened = []
        self.signals = []
        self.closed = []
        self.sleeps = []
        self.now = 0.0
        self.pidfd_unavailable = False
        self.signal_unavailable = False
        self.wait_exit = True
        self.on_exit = None

    def lstat(self, path):
        if path in self.stats:
            return self.stats[path]
        if path in self.dirs:
            return {"mode": stat.S_IFDIR | 0o755, "uid": 0, "size": 0, "symlink": False,
                    "regular": False, "directory": True}
        if path in self.files:
            return {"mode": stat.S_IFREG | 0o600, "uid": 0, "size": len(self.files[path]),
                    "symlink": False, "regular": True, "directory": False}
        return None

    def read_bytes(self, path):
        if path not in self.files:
            raise FileNotFoundError(path)
        return self.files[path]

    def read_text(self, path):
        return self.read_bytes(path).decode("utf-8", "replace")

    def listdir(self, path):
        if path in self.denied_dirs:
            raise PermissionError(path)
        if path in self.dirs:
            return list(self.dirs[path])
        raise FileNotFoundError(path)

    def readlink(self, path):
        if path not in self.links:
            raise FileNotFoundError(path)
        return self.links[path]

    def run(self, argv, timeout=15):
        return self.run_results.get(tuple(argv), (127, "", ""))

    def http_get(self, host, port, path, timeout=8):
        return self.http.get((host, port, path), (None, b""))

    def pidfd_open(self, pid):
        if self.pidfd_unavailable:
            raise OSError("pidfd unavailable")
        self.pidfd_opened.append(pid)
        return 7

    def pidfd_send_signal(self, descriptor, signum):
        if self.signal_unavailable:
            raise NotImplementedError("pidfd_send_signal unavailable")
        self.signals.append((descriptor, signum))

    def wait_pidfd(self, descriptor, timeout):
        self.now += timeout
        if self.wait_exit:
            if self.on_exit:
                self.on_exit()
            return True
        return False

    def close(self, descriptor):
        self.closed.append(descriptor)

    def monotonic(self):
        return self.now

    def sleep(self, seconds):
        self.sleeps.append(seconds)
        self.now += seconds


def stat_line(pid, state="S", ppid="1", starttime=STARTTIME):
    return f"{pid} (python) {state} {ppid} " + " ".join(["0"] * 16 + [str(starttime), "0", "0"])


def tcp_line(addr, port=PORT, state="0A", uid=UID, inode=INODE):
    return (f"  14: {addr}:{port:04X} 00000000:0000 {state} 00000000:00000000 00:00000000 "
            f"00000000 {uid} 0 {inode} 1 0000000000000000 100 0 0 10 0")


def build_system():
    fs = FakeSystem()
    fs.files["/srv/pidfile"] = f"{PID}\n".encode()
    fs.files[f"/proc/{PID}/cmdline"] = ("\0".join(CMDLINE) + "\0").encode()
    fs.files[f"/proc/{PID}/status"] = (
        f"Name:\tpython\nUid:\t{UID}\t{UID}\t{UID}\t{UID}\n").encode()
    fs.files[f"/proc/{PID}/stat"] = stat_line(PID, ppid="1").encode()
    fs.files[f"/proc/{CHILD}/stat"] = stat_line(CHILD, ppid=str(PID)).encode()
    fs.files["/proc/1/stat"] = stat_line(1, ppid="0").encode()
    fs.files["/proc/net/tcp"] = (
        "  sl local_address rem_address st tx_queue rx_queue tr tm->when retrnsmt uid timeout inode\n"
        + tcp_line("0100007F") + "\n").encode()
    fs.files["/proc/net/tcp6"] = (
        "  sl local_address rem_address st tx_queue rx_queue tr tm->when retrnsmt uid timeout inode\n").encode()
    fs.dirs["/proc"] = ["1", str(PID), str(CHILD)]
    fs.dirs[f"/proc/{PID}"] = []
    fs.dirs[f"/proc/{PID}/fd"] = ["0", "23"]
    fs.links[f"/proc/{PID}/fd/0"] = "/dev/null"
    fs.links[f"/proc/{PID}/fd/23"] = f"socket:[{INODE}]"
    fs.run_results[("nvidia-smi", "--query-compute-apps=pid",
                    "--format=csv,noheader,nounits")] = (0, f"{CHILD}\n", "")
    fs.run_results[("nvidia-smi", "--query-gpu=utilization.gpu",
                    "--format=csv,noheader,nounits")] = (0, "0\n", "")
    fs.http[("127.0.0.1", PORT, "/metrics")] = (200, METRICS.encode())
    return fs


def make_cfg(*extra):
    parser = stop_service.build_parser()
    args = parser.parse_args(["--pid-file", "/srv/pidfile", "--service-dir", SERVICE,
                              "--port", str(PORT), "--uid", str(UID),
                              "--model-name", MODEL, *extra])
    return stop_service.Config(args)


class StopServiceTests(unittest.TestCase):
    def execute(self, fs, stop=False):
        extra = ["--stop"] if stop else []
        return stop_service.execute(fs, make_cfg(*extra), stop)

    def test_default_check_only_passes_without_signal(self):
        fs = build_system()
        code, result = self.execute(fs)
        self.assertEqual(code, 0)
        self.assertTrue(result["ok"])
        self.assertEqual(result["mode"], "check_only")
        self.assertEqual(result["pid"], PID)
        self.assertEqual(result["checks"]["gpu_util_percent"], 0)
        self.assertEqual(result["checks"]["requests_running"], 0.0)
        self.assertEqual(fs.pidfd_opened, [])
        self.assertEqual(fs.signals, [])

    def test_explicit_stop_uses_single_pidfd_sigterm(self):
        fs = build_system()

        def exit_effect():
            fs.files["/proc/net/tcp"] = b"  sl local_address\n"
            fs.run_results[("nvidia-smi", "--query-compute-apps=pid",
                            "--format=csv,noheader,nounits")] = (0, "", "")

        fs.on_exit = exit_effect
        code, result = self.execute(fs, stop=True)
        self.assertEqual(code, 0, result)
        self.assertEqual(result["mode"], "stop")
        self.assertTrue(result["stopped"])
        self.assertEqual(fs.pidfd_opened, [PID])
        self.assertEqual(fs.signals, [(7, signal.SIGTERM)])
        self.assertEqual(fs.closed, [7])

    def test_pidfd_unavailable_fails_without_signal(self):
        fs = build_system()
        fs.pidfd_unavailable = True
        code, result = self.execute(fs, stop=True)
        self.assertEqual(code, 2)
        self.assertFalse(result["ok"])
        self.assertEqual(result["error"], "pidfd_open_failed_no_signal_sent")
        self.assertEqual(fs.signals, [])

    def test_signal_function_unavailable_fails_without_fallback(self):
        fs = build_system()
        fs.signal_unavailable = True
        code, result = self.execute(fs, stop=True)
        self.assertEqual(code, 2)
        self.assertEqual(result["error"], "pidfd_signal_unavailable_no_signal_sent")
        self.assertEqual(fs.signals, [])

    def test_stop_timeout_fails_without_second_signal(self):
        fs = build_system()
        fs.wait_exit = False
        code, result = self.execute(fs, stop=True)
        self.assertEqual(code, 1)
        self.assertEqual(result["error"], "target_did_not_exit_within_timeout")
        self.assertEqual(len(fs.signals), 1)
        self.assertEqual(fs.closed, [7])

    def test_listener_remaining_after_stop_fails(self):
        fs = build_system()
        code, result = self.execute(fs, stop=True)
        self.assertEqual(code, 1)
        self.assertEqual(result["error"], "listener_still_present")
        self.assertEqual(len(fs.signals), 1)

    def test_verification_failures_are_nonzero_and_silent(self):
        def mutate(mutator, reason):
            fs = build_system()
            mutator(fs)
            for stop in (False, True):
                with self.subTest(reason=reason, stop=stop):
                    code, result = self.execute(fs, stop=stop)
                    self.assertEqual(code, 2)
                    self.assertFalse(result["ok"])
                    self.assertEqual(result["error"], reason)
                    self.assertEqual(fs.signals, [])

        def missing_pidfile(fs):
            del fs.files["/srv/pidfile"]

        def symlink_pidfile(fs):
            fs.stats["/srv/pidfile"] = {"mode": stat.S_IFLNK | 0o777, "uid": 0, "size": 0,
                                        "symlink": True, "regular": False, "directory": False}

        def nonnumeric(fs):
            fs.files["/srv/pidfile"] = b"abc\n"

        def wrong_host(fs):
            argv = list(CMDLINE)
            argv[argv.index("--host") + 1] = "0.0.0.0"
            fs.files[f"/proc/{PID}/cmdline"] = ("\0".join(argv) + "\0").encode()

        def wrong_port(fs):
            argv = list(CMDLINE)
            argv[argv.index("--port") + 1] = "8767"
            fs.files[f"/proc/{PID}/cmdline"] = ("\0".join(argv) + "\0").encode()

        def wrong_model_name(fs):
            argv = list(CMDLINE)
            argv[argv.index("--served-model-name") + 1] = "other"
            fs.files[f"/proc/{PID}/cmdline"] = ("\0".join(argv) + "\0").encode()

        def uid_mismatch(fs):
            fs.files[f"/proc/{PID}/status"] = b"Name:\tpython\nUid:\t0\t0\t0\t0\n"

        def zombie(fs):
            fs.files[f"/proc/{PID}/stat"] = stat_line(PID, state="Z").encode()

        def public_listener(fs):
            fs.files["/proc/net/tcp"] = (
                "  sl local_address\n" + tcp_line("00000000") + "\n").encode()

        def two_listeners(fs):
            fs.files["/proc/net/tcp"] = (
                "  sl local_address\n" + tcp_line("0100007F") + "\n" + tcp_line("0100007F") + "\n").encode()

        def ipv6_listener(fs):
            fs.files["/proc/net/tcp6"] = (
                "  sl local_address\n   0: " + "0" * 32 + f":{PORT:04X} 0 " + "0A" + " 0 0 0 " +
                f"{UID} 0 {INODE} 1 0 100 0 0 10 0\n").encode()

        def listener_uid_mismatch(fs):
            fs.files["/proc/net/tcp"] = (
                "  sl local_address\n" + tcp_line("0100007F", uid=0) + "\n").encode()

        def inode_not_owned(fs):
            fs.links[f"/proc/{PID}/fd/23"] = "socket:[99999]"

        def fd_denied(fs):
            fs.denied_dirs.add(f"/proc/{PID}/fd")

        def gpu_outside_tree(fs):
            fs.dirs["/proc"].append("9999")
            fs.files["/proc/9999/stat"] = stat_line(9999, ppid="1").encode()
            fs.run_results[("nvidia-smi", "--query-compute-apps=pid",
                            "--format=csv,noheader,nounits")] = (0, "9999\n", "")

        def gpu_busy(fs):
            fs.run_results[("nvidia-smi", "--query-gpu=utilization.gpu",
                            "--format=csv,noheader,nounits")] = (0, "3\n", "")

        def metrics_down(fs):
            fs.http[("127.0.0.1", PORT, "/metrics")] = (503, b"")

        def metrics_missing(fs):
            fs.http[("127.0.0.1", PORT, "/metrics")] = (200, b"vllm:other 1\n")

        def running_request(fs):
            fs.http[("127.0.0.1", PORT, "/metrics")] = (
                200, METRICS.replace("num_requests_running{engine=\"0\",model_name=\"ct-candidate\"} 0.0",
                                     "num_requests_running{engine=\"0\",model_name=\"ct-candidate\"} 1.0").encode())

        def waiting_request(fs):
            fs.http[("127.0.0.1", PORT, "/metrics")] = (
                200, METRICS.replace("num_requests_waiting{engine=\"0\",model_name=\"ct-candidate\"} 0.0",
                                     "num_requests_waiting{engine=\"0\",model_name=\"ct-candidate\"} 2.0").encode())

        cases = [
            (missing_pidfile, "pid_file_missing"),
            (symlink_pidfile, "pid_file_unsafe"),
            (nonnumeric, "pid_invalid"),
            (wrong_host, "cmdline_mismatch"),
            (wrong_port, "cmdline_mismatch"),
            (wrong_model_name, "cmdline_mismatch"),
            (uid_mismatch, "process_uid_mismatch"),
            (zombie, "process_zombie"),
            (public_listener, "listener_not_unique_loopback"),
            (two_listeners, "listener_not_unique_loopback"),
            (ipv6_listener, "listener_ipv6_present"),
            (listener_uid_mismatch, "listener_uid_mismatch"),
            (inode_not_owned, "listener_not_owned_by_target"),
            (fd_denied, "fd_access_denied_run_as_service_uid"),
            (gpu_outside_tree, "gpu_process_outside_tree"),
            (gpu_busy, "gpu_busy"),
            (metrics_down, "metrics_unavailable"),
            (metrics_missing, "metrics_missing"),
            (running_request, "requests_in_flight"),
            (waiting_request, "requests_in_flight"),
        ]
        for mutate_fn, reason in cases:
            mutate(mutate_fn, reason)

    def test_wrapper_defaults_to_check_only_and_stop_is_explicit(self):
        with tempfile.TemporaryDirectory() as folder:
            bindir = os.path.join(folder, "bin")
            os.mkdir(bindir)
            log = os.path.join(folder, "argv.txt")
            fake = os.path.join(bindir, "python3")
            with open(fake, "w", encoding="utf-8") as stream:
                stream.write("#!/bin/sh\nprintf '%s\\n' \"$@\" > " + log + "\n")
            os.chmod(fake, 0o755)
            env = dict(os.environ, PATH=bindir + os.pathsep + os.environ.get("PATH", ""))
            wrapper = os.path.join(HERE, "stop_service.example.sh")
            first = subprocess.run(["bash", wrapper], env=env, capture_output=True, text=True)
            self.assertEqual(first.returncode, 0, first.stderr)
            with open(log, encoding="utf-8") as stream:
                default_args = stream.read().splitlines()
            self.assertNotIn("--stop", default_args)
            second = subprocess.run(["bash", wrapper, "--stop"], env=env, capture_output=True, text=True)
            self.assertEqual(second.returncode, 0, second.stderr)
            with open(log, encoding="utf-8") as stream:
                stop_args = stream.read().splitlines()
            self.assertIn("--stop", stop_args)


@unittest.skipUnless(sys.platform.startswith("linux") and hasattr(os, "pidfd_open")
                     and hasattr(signal, "pidfd_send_signal"), "requires Linux pidfd")
class RealPidfdTests(unittest.TestCase):
    def test_pidfd_single_sigterm_on_dummy_child(self):
        child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
        descriptor = None
        try:
            descriptor = os.pidfd_open(child.pid)
            signal.pidfd_send_signal(descriptor, signal.SIGTERM)
            ready, _, _ = select.select([descriptor], [], [], 5)
            self.assertTrue(ready)
            code = child.wait(timeout=5)
            self.assertEqual(code, -signal.SIGTERM)
        finally:
            if descriptor is not None:
                os.close(descriptor)
            if child.poll() is None:
                child.kill()
                child.wait()


if __name__ == "__main__":
    unittest.main()
