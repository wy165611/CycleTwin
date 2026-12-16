"""Bounded single-image validation for the explicit Qwen4 loopback route.

The browser uploads one base64 JSON image. No URL is accepted or fetched.
"""
import base64
import binascii
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

MAX_IMAGE_BYTES = 4 * 1024 * 1024
MAX_IMAGE_DIMENSION = 2048
MAX_IMAGE_B64 = ((MAX_IMAGE_BYTES + 2) // 3) * 4
MEDIA_TYPES = ("image/png", "image/jpeg", "image/webp")


def _png_size(raw):
    if len(raw) < 24 or raw[:8] != b"\x89PNG\r\n\x1a\n" or raw[12:16] != b"IHDR":
        raise ValueError("invalid PNG")
    return int.from_bytes(raw[16:20], "big"), int.from_bytes(raw[20:24], "big")


def _jpeg_size(raw):
    if len(raw) < 4 or raw[:2] != b"\xff\xd8":
        raise ValueError("invalid JPEG")
    index = 2
    while index < len(raw):
        while index < len(raw) and raw[index] == 0xFF:
            index += 1
        if index >= len(raw):
            break
        marker = raw[index]
        index += 1
        if marker == 0xDA or marker == 0xD9:
            break
        if marker in (0x01, 0xD8) or 0xD0 <= marker <= 0xD7:
            continue
        if index + 2 > len(raw):
            break
        length = int.from_bytes(raw[index:index + 2], "big")
        if length < 2 or index + length > len(raw):
            break
        if marker in {0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7,
                      0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF}:
            if length < 7:
                break
            height = int.from_bytes(raw[index + 3:index + 5], "big")
            width = int.from_bytes(raw[index + 5:index + 7], "big")
            return width, height
        index += length
    raise ValueError("invalid JPEG")


def _webp_size(raw):
    if len(raw) < 30 or raw[:4] != b"RIFF" or raw[8:12] != b"WEBP":
        raise ValueError("invalid WebP")
    chunk = raw[12:16]
    if chunk == b"VP8X":
        width = int.from_bytes(raw[24:27], "little") + 1
        height = int.from_bytes(raw[27:30], "little") + 1
        return width, height
    if chunk == b"VP8 ":
        if raw[23:26] != b"\x9d\x01\x2a":
            raise ValueError("invalid WebP")
        width = int.from_bytes(raw[26:28], "little") & 0x3FFF
        height = int.from_bytes(raw[28:30], "little") & 0x3FFF
        return width, height
    if chunk == b"VP8L":
        if raw[20] != 0x2F:
            raise ValueError("invalid WebP")
        bits = int.from_bytes(raw[21:25], "little")
        return (bits & 0x3FFF) + 1, ((bits >> 14) & 0x3FFF) + 1
    raise ValueError("invalid WebP")


def inspect(media_type, data):
    if media_type not in MEDIA_TYPES:
        raise ValueError("unsupported image type")
    if not isinstance(data, str) or not data or len(data) > MAX_IMAGE_B64:
        raise ValueError("invalid image data")
    try:
        raw = base64.b64decode(data.encode("ascii"), validate=True)
    except (UnicodeEncodeError, binascii.Error, ValueError):
        raise ValueError("invalid image data") from None
    if not 0 < len(raw) <= MAX_IMAGE_BYTES:
        raise ValueError("image too large")
    parser = {"image/png": _png_size, "image/jpeg": _jpeg_size, "image/webp": _webp_size}[media_type]
    width, height = parser(raw)
    if not (0 < width <= MAX_IMAGE_DIMENSION and 0 < height <= MAX_IMAGE_DIMENSION):
        raise ValueError("image dimensions")
    if width * height > MAX_IMAGE_DIMENSION * MAX_IMAGE_DIMENSION:
        raise ValueError("image dimensions")
    return raw, width, height


def data_uri(media_type, data):
    inspect(media_type, data)
    return f"data:{media_type};base64,{data}"


class ImageInput(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)
    media_type: Literal["image/png", "image/jpeg", "image/webp"]
    data: str = Field(min_length=1, max_length=MAX_IMAGE_B64)

    @model_validator(mode="after")
    def check_image(self):
        inspect(self.media_type, self.data)
        return self

    def uri(self):
        return data_uri(self.media_type, self.data)
