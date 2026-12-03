"""Re-ID helper for live mode: embeds live vehicle crops with the same frozen Occurra model as the index.

Model: .ModelForRun/models/frontier/vehicle_reid_siglip2_naflex_512d.onnx (SigLIP2 NaFlex, 512-d), on GPU 1.
Pooling as in Occurra_Full_NVR_20261202/index_tracks.py: L2-normalise each crop, average, L2-normalise.
Preprocessing: siglip_inputs() copied from .ModelForRun/benchmark_vric.py (bilinear NaFlex, 256 patches of 16 px).

stdin  one JSON line per vehicle: {"key": "...", "crops": [paths]}
stdout one line per vehicle, "@E " + JSON (other lines are library noise): {"key": "...", "vec": base64 float32[512]} (or "error")
"""
import base64
import json
import math
import os
import sys

os.environ.setdefault("CUDA_VISIBLE_DEVICES", "1")
import numpy as np  # noqa: E402
import torch  # noqa: E402,F401  (loads the CUDA DLLs onnxruntime-gpu needs)
import onnxruntime as ort  # noqa: E402
from PIL import Image  # noqa: E402

WEIGHTS = r"D:\Oc16CCTV\SafeCity-Vehicle-ReID\.ModelForRun\models\frontier\vehicle_reid_siglip2_naflex_512d.onnx"


def siglip_inputs(images):
    values = np.zeros((len(images), 256, 768), dtype=np.float32)
    mask = np.zeros((len(images), 256), dtype=np.int64)
    shapes = np.zeros((len(images), 2), dtype=np.int64)
    for index, image in enumerate(images):
        low, high = 1e-6, 100.0
        while high - low >= 1e-5:
            scale = (low + high) / 2
            height = max(1, math.ceil(image.height * scale / 16))
            width = max(1, math.ceil(image.width * scale / 16))
            if height * width <= 256:
                low = scale
            else:
                high = scale
        rows = max(1, math.ceil(image.height * low / 16))
        cols = max(1, math.ceil(image.width * low / 16))
        rgb = np.asarray(image.resize((16 * cols, 16 * rows), Image.Resampling.BILINEAR), dtype=np.float32)
        patches = rgb.reshape(rows, 16, cols, 16, 3).transpose(0, 2, 1, 3, 4).reshape(rows * cols, 768)
        values[index, :rows * cols] = patches / 127.5 - 1
        mask[index, :rows * cols] = 1
        shapes[index] = rows, cols
    return dict(pixel_values=values, pixel_attention_mask=mask, spatial_shapes=shapes)


def main():
    sess = ort.InferenceSession(WEIGHTS, providers=["CUDAExecutionProvider", "CPUExecutionProvider"])
    sys.stdout.write("@E " + json.dumps({"ready": True, "provider": sess.get_providers()[0]}) + "\n")
    sys.stdout.flush()
    for line in sys.stdin:
        req = json.loads(line)
        try:
            imgs = []
            for p in req["crops"]:
                with Image.open(p) as im:
                    imgs.append(im.convert("RGB"))
            v = sess.run(None, siglip_inputs(imgs))[0].astype(np.float32)
            v /= np.linalg.norm(v, axis=1, keepdims=True)
            t = v.mean(axis=0)
            t /= np.linalg.norm(t)
            out = {"key": req["key"], "vec": base64.b64encode(t.astype(np.float32).tobytes()).decode()}
        except Exception as e:
            out = {"key": req["key"], "error": str(e)}
        sys.stdout.write("@E " + json.dumps(out) + "\n")
        sys.stdout.flush()


if __name__ == "__main__":
    main()
