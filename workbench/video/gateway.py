"""A small, optional loopback inference service for DSW plus its frame client."""
import argparse
from hmac import compare_digest
from http.server import BaseHTTPRequestHandler, HTTPServer
from io import BytesIO
import json
import os
import re

import httpx
import numpy as np
from PIL import Image

from sections import unique_keys
from .detectors import MAX_BOXES, Settings, VideoError, YoloDetector, detection
from .media import MAX_PIXELS

MAX_JPEG = 16 * 1024 * 1024
MAX_RESPONSE = 3 * 1024 * 1024
VERSION = "ct-frame/1"


class RemoteDetector:
    """Fixed trusted endpoint, explicit per-job consent. No redirects or proxy discovery."""
    def __init__(self, settings):
        self.settings = settings
        self.client = httpx.Client(timeout=90, trust_env=False, follow_redirects=False)
        self.sha256 = self.task = self.confidence = self.image_size = None

    def close(self):
        self.client.close()

    def predict(self, image):
        h, w = image.shape[:2]
        buffer = BytesIO()
        Image.fromarray(image[:, :, ::-1]).save(buffer, format="JPEG", quality=95)
        headers = {"Authorization": "Bearer " + self.settings.token,
                   "Content-Type": "image/jpeg", "Accept-Encoding": "identity"}
        try:
            with self.client.stream("POST", self.settings.endpoint,
                                    content=buffer.getvalue(), headers=headers) as response:
                if response.status_code != 200 or response.headers.get("content-encoding", "identity") != "identity":
                    raise VideoError("remote_failed")
                raw = bytearray()
                for chunk in response.iter_raw(65536):
                    raw.extend(chunk)
                    if len(raw) > MAX_RESPONSE:
                        raise VideoError("invalid_output")
            data = json.loads(raw, object_pairs_hook=unique_keys)
            key = (data["sha256"], data["task"], data["confidence"], data["image_size"])
            if (data["version"] != VERSION or (data["width"], data["height"]) != (w, h)
                    or not re.fullmatch("[0-9a-f]{64}", key[0])
                    or key[1] not in ("detect", "segment")
                    or not 0 < key[2] <= 1 or not 160 <= key[3] <= 4096
                    or not isinstance(data["detections"], list)
                    or len(data["detections"]) > MAX_BOXES):
                raise VideoError("invalid_output")
            if self.sha256 and key != (self.sha256, self.task, self.confidence, self.image_size):
                raise VideoError("model_changed")
            self.sha256, self.task, self.confidence, self.image_size = key
            result = []
            for item in data["detections"]:
                if (type(item["class_id"]) is not int or not isinstance(item["label"], str)
                        or item["confidence"] < self.confidence):
                    raise VideoError("invalid_output")
                result.append(detection(item["class_id"], item["label"], item["confidence"],
                                        item["box"], item["contour"], w, h))
            return result
        except httpx.HTTPError as exc:
            raise VideoError("remote_failed") from exc
        except (TypeError, KeyError, ValueError, RecursionError, ArithmeticError) as exc:
            raise VideoError("invalid_output") from exc


def make_gateway(detector, token, port):
    if not re.fullmatch(r"[!-~]{16,256}", token):
        raise ValueError("invalid token")

    class Handler(BaseHTTPRequestHandler):
        timeout = 30

        def log_message(self, *args):
            pass

        def reply(self, code, value):
            payload = json.dumps(value, allow_nan=False, separators=(",", ":")).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        def do_POST(self):
            auth = self.headers.get("Authorization", "")
            if (self.path != "/v1/detect" or not auth.isascii()
                    or not compare_digest(auth, "Bearer " + token)):
                return self.reply(403, {"error": "denied"})
            try:
                size = int(self.headers.get("Content-Length", "0"))
                if (not 0 < size <= MAX_JPEG or "Transfer-Encoding" in self.headers
                        or self.headers.get_content_type() != "image/jpeg"):
                    raise ValueError
                raw = self.rfile.read(size)
                if len(raw) != size:
                    raise ValueError
                with Image.open(BytesIO(raw), formats=["JPEG"]) as picture:
                    w, h = picture.size
                    if w * h > MAX_PIXELS:
                        raise ValueError
                    bgr = np.asarray(picture.convert("RGB"))[:, :, ::-1].copy()
            except (ValueError, OSError, Image.DecompressionBombError):
                return self.reply(400, {"error": "invalid_frame"})
            try:
                items = detector.predict(bgr)
            except Exception:
                return self.reply(500, {"error": "inference_failed"})
            self.reply(200, dict(version=VERSION, width=w, height=h, detections=items,
                                 task=detector.task, sha256=detector.sha256,
                                 confidence=detector.settings.confidence,
                                 image_size=detector.settings.image_size))

    return HTTPServer(("127.0.0.1", port), Handler)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8877)
    args = parser.parse_args()
    settings = Settings.configured(False)
    token = os.getenv("CT_VIDEO_TOKEN", "")
    if (settings.mode != "yolo" or not 1024 <= args.port <= 65535
            or not re.fullmatch(r"[!-~]{16,256}", token)):
        parser.error("check CT_VIDEO_WEIGHTS, CT_VIDEO_TOKEN, YOLO dependencies and port")
    try:
        with make_gateway(YoloDetector(settings), token, args.port) as server:
            print(f"http://127.0.0.1:{args.port}/v1/detect", flush=True)
            server.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
