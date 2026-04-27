import base64
import zlib

import numpy as np


def encode_mask(mask: np.ndarray) -> str:
    compressed = zlib.compress(mask.astype(np.uint8).tobytes())
    return base64.b64encode(compressed).decode("ascii")


def decode_mask(mask_b64: str, shape_hw) -> np.ndarray:
    raw = zlib.decompress(base64.b64decode(mask_b64.encode("ascii")))
    h, w = shape_hw
    arr = np.frombuffer(raw, dtype=np.uint8)
    if arr.size != h * w:
        raise ValueError("Mask size does not match image dimensions")
    return arr.reshape((h, w)).astype(bool)
