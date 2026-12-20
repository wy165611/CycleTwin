"""Keep torch/OpenCV in a spawned worker, separate from PyAV and the HTTP server."""
from multiprocessing import get_context

from .detectors import VideoError, YoloDetector


def _serve(pipe, settings):
    with pipe:
        try:
            detector = YoloDetector(settings)
            pipe.send(("ok", (detector.task, detector.sha256)))
            while (image := pipe.recv()) is not None:
                pipe.send(("ok", detector.predict(image)))
        except VideoError as exc:
            pipe.send(("error", str(exc)))
        except (EOFError, BrokenPipeError):
            pass
        except Exception:
            pipe.send(("error", None))


class LocalDetector:
    """One model per workspace, used serially. Input never comes from a network pipe."""

    def __init__(self, settings):
        ctx = get_context("spawn")
        self.pipe, child_end = ctx.Pipe()
        self.process = ctx.Process(target=_serve, args=(child_end, settings), name="ct-yolo")
        self.process.start()
        child_end.close()
        try:
            self.task, self.sha256 = self._receive("model_failed", 180)
        except BaseException:
            self.close()
            raise

    def _receive(self, fallback, timeout):
        try:
            if self.pipe.poll(timeout):
                status, result = self.pipe.recv()
                if status == "ok":
                    return result
                raise VideoError(result or fallback)
        except (OSError, EOFError):
            pass
        raise VideoError(fallback)

    def predict(self, image):
        try:
            self.pipe.send(image)
        except (OSError, EOFError) as exc:
            raise VideoError("inference_failed") from exc
        return self._receive("inference_failed", 120)

    def close(self):
        self.pipe.close()
        self.process.join(3)
        if self.process.is_alive():
            self.process.terminate()
            self.process.join(3)
        if self.process.is_alive():
            self.process.kill()
            self.process.join()
        self.process.close()
