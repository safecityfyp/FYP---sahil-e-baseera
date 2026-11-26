import argparse
import hashlib
import importlib.util
import io
import json
import math
import re
import time
from pathlib import Path
from zipfile import ZipFile

from extract_vehicles import ROOT, select_gpu


BENCH = ROOT / "runtime" / "frontier"
MODELS = ROOT / "models" / "frontier"
FRIEND_WEIGHTS = ROOT.parent.parent.parent / "RE-ID" / "naval-reid-weights"
MODEL_NAMES = ("dinov2", "dinov3", "dinov3-padded", "siglip2-vehicle", "clip-reid")


def sha256(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def load_split(archive, name):
    rows = [line.split() for line in archive.read(f"vric_{name}.txt").decode().splitlines() if line.strip()]
    if len(rows) != len({row[0] for row in rows}):
        raise ValueError(f"Duplicate {name} filename")
    return [(f"{name}_images/{image}", int(identity), int(camera)) for image, identity, camera in rows]


def simveri_splits(archive):
    with ZipFile(BENCH / "SimVeRi-metadata.zip") as metadata:
        annotations = json.loads(metadata.read("metadata/spatiotemporal.json"))["annotations"]
        split = json.loads(metadata.read("metadata/splits.json"))
    train_ids = set(split["train_vehicle_ids"])
    test_ids = set(split["test_vehicle_ids"])
    if train_ids & test_ids:
        raise ValueError("SimVeRi original identity split overlaps")
    query, gallery = [], []
    for name in sorted(archive.namelist()):
        match = re.fullmatch(r"images/(query|gallery)/(\d+)_c(\d+)_\d+\.jpg", name)
        if match is None:
            continue
        group, identity, camera = match.groups()
        record = annotations[Path(name).name]
        if (record["original_id"] not in test_ids or int(record["vehicle_id"]) != int(identity)
                or int(record["camera_id"][1:]) != int(camera)):
            raise ValueError(f"SimVeRi split and metadata disagree for {name}")
        (query if group == "query" else gallery).append((name, int(identity), int(camera)))
    if (len(query), len(gallery)) != (825, 4738):
        raise ValueError("Expected the complete released SimVeRi core test split")
    return query, gallery


def siglip_inputs(images):
    import numpy as np
    from PIL import Image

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


def model_for(name):
    import numpy as np
    import torch
    from PIL import Image, ImageOps

    if name == "siglip2-vehicle":
        import onnxruntime as ort

        weights = MODELS / "vehicle_reid_siglip2_naflex_512d.onnx"
        ort.preload_dlls()
        session = ort.InferenceSession(str(weights), providers=["CUDAExecutionProvider", "CPUExecutionProvider"])
        if session.get_providers()[0] != "CUDAExecutionProvider":
            raise RuntimeError("ONNX Runtime failed to initialize CUDA")
        return lambda images: session.run(None, siglip_inputs(images))[0], weights, "ONNX CUDA, FP32, NaFlex bilinear"

    if name in ("dinov3", "dinov3-padded"):
        import timm
        from torchvision.transforms import Compose, Normalize, ToTensor

        weights = MODELS / "dinov3_convnext_base.safetensors"
        model = timm.create_model("convnext_base.dinov3_lvd1689m", num_classes=0, checkpoint_path=str(weights))
        cfg = timm.data.resolve_model_data_config(model)
        transform = timm.data.create_transform(**cfg, is_training=False)
        description = "timm validation transform"
        if name == "dinov3-padded":
            height, width = cfg["input_size"][-2:]
            fill = tuple(round(255 * value) for value in cfg["mean"])
            transform = Compose([
                lambda image: ImageOps.pad(image, (width, height), Image.Resampling.BICUBIC, color=fill),
                ToTensor(), Normalize(cfg["mean"], cfg["std"]),
            ])
            description = "full crop with aspect-ratio-preserving pad"
        model.eval().cuda()
        return lambda images: model(torch.stack([transform(image) for image in images]).cuda()), weights, f"PyTorch CUDA, FP32, {description}"

    if name == "dinov2":
        dino = ROOT / "runtime" / "dinov2"
        revision = (dino / "revision.txt").read_text().strip()
        weights = ROOT / "models" / "DINOv2" / "dinov2_vits14_pretrain.pth"
        model = torch.hub.load(str(dino / f"dinov2-{revision}"), "dinov2_vits14", source="local", pretrained=False)
        model.load_state_dict(torch.load(weights, weights_only=True, map_location="cpu"), strict=True)
        model.eval().cuda().half()
        mean = torch.tensor([.485, .456, .406], device="cuda", dtype=torch.float16)[None, :, None, None]
        std = torch.tensor([.229, .224, .225], device="cuda", dtype=torch.float16)[None, :, None, None]

        def encode(images):
            padded = [ImageOps.pad(image, (224, 224), Image.Resampling.BICUBIC, color=(124, 116, 104))
                      for image in images]
            batch = torch.from_numpy(np.stack(padded)).to("cuda", dtype=torch.float16).permute(0, 3, 1, 2)
            return model((batch / 255 - mean) / std)

        return encode, weights, "PyTorch CUDA, FP16, SafeCity 224px pad"

    weights = FRIEND_WEIGHTS / "clipreid_veri_vit.pth"
    spec = importlib.util.spec_from_file_location("clipreid_vit", FRIEND_WEIGHTS / "clipreid_vit.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    state = torch.load(weights, map_location="cpu", weights_only=True)
    model = module.VisionTransformer(16, 16, 16, 16, 768, 12, 12, 512)
    neck = torch.nn.BatchNorm1d(768)
    projection_neck = torch.nn.BatchNorm1d(512)
    for target, prefix in ((model, "image_encoder."), (neck, "bottleneck."), (projection_neck, "bottleneck_proj.")):
        target.load_state_dict({key.removeprefix(prefix): value for key, value in state.items() if key.startswith(prefix)})
        target.eval().cuda()

    def encode(images):
        resized = [image.resize((256, 256), Image.Resampling.BICUBIC) for image in images]
        batch = torch.from_numpy(np.stack(resized)).to("cuda", dtype=torch.float32).permute(0, 3, 1, 2) / 127.5 - 1
        embeddings = []
        for views in (batch, batch.flip((3,))):
            _, cls, projected = model(views)
            embeddings.append(torch.cat((neck(cls[:, 0]), projection_neck(projected[:, 0])), dim=1))
        return (embeddings[0] + embeddings[1]) / 2

    return encode, weights, "PyTorch CUDA, FP32, friend's 256px resize and flip averaging"


def embed(archive, rows, encode, batch_size):
    import numpy as np
    import torch
    from PIL import Image

    outputs = []
    with torch.inference_mode():
        for start in range(0, len(rows), batch_size):
            images = []
            for path, _, _ in rows[start:start + batch_size]:
                with Image.open(io.BytesIO(archive.read(path))) as image:
                    images.append(image.convert("RGB"))
            result = encode(images)
            if isinstance(result, torch.Tensor):
                result = result.float().cpu().numpy()
            if result.ndim != 2 or len(result) != len(images) or not np.isfinite(result).all():
                raise ValueError("Unexpected embedding dimensions or values")
            norms = np.linalg.norm(result, axis=1, keepdims=True)
            if (norms <= 0).any():
                raise ValueError("Zero-norm embedding")
            outputs.append(result / norms)
    return np.concatenate(outputs)


def evaluate(query, gallery, features):
    import numpy as np

    query_features, gallery_features = np.split(features, [len(query)])
    gallery_ids = np.array([row[1] for row in gallery])
    gallery_cameras = np.array([row[2] for row in gallery])
    average_precisions, first_ranks = [], []
    for start in range(0, len(query), 128):
        scores = query_features[start:start + 128] @ gallery_features.T
        for row, (_, identity, camera) in zip(scores, query[start:start + 128]):
            positive = gallery_ids == identity
            keep = ~(positive & (gallery_cameras == camera))
            order = np.argsort(-row[keep], kind="stable")
            ranks = np.flatnonzero(positive[keep][order]) + 1
            if len(ranks):
                average_precisions.append(float(np.mean(np.arange(1, len(ranks) + 1) / ranks)))
                first_ranks.append(ranks[0])
    if not first_ranks:
        raise ValueError("No queries have eligible gallery positives")
    return {"queries": len(query), "gallery": len(gallery), "scored_queries": len(first_ranks),
            "mAP": float(np.mean(average_precisions) * 100),
            **{f"rank_{k}": float(np.mean(np.array(first_ranks) <= k) * 100) for k in (1, 5, 20)}}


def main():
    parser = argparse.ArgumentParser(description="Benchmark frozen appearance embeddings on a released vehicle Re-ID test split.")
    parser.add_argument("model", choices=MODEL_NAMES)
    parser.add_argument("--gpu", type=int, default=0)
    parser.add_argument("--batch-size", type=int, default=32)
    parser.add_argument("--dataset", choices=("vric", "simveri"), default="vric")
    parser.add_argument("--archive", type=Path)
    args = parser.parse_args()
    if args.batch_size < 1:
        parser.error("Batch size must be positive")
    archive_path = args.archive or BENCH / ("VRIC.zip" if args.dataset == "vric" else "SimVeRi-core-test.zip")
    gpu = select_gpu(args.gpu)
    encode, weights, config = model_for(args.model)
    with ZipFile(archive_path) as archive:
        if args.dataset == "simveri":
            query, gallery = simveri_splits(archive)
        else:
            query, gallery = load_split(archive, "probe"), load_split(archive, "gallery")
            train_ids = {row[1] for row in load_split(archive, "train")}
            if train_ids & {row[1] for row in query + gallery}:
                raise ValueError("VRIC test/train identity overlap")
        started = time.perf_counter()
        features = embed(archive, query + gallery, encode, args.batch_size)
        embedding_seconds = time.perf_counter() - started
    result = {"dataset": args.dataset, "model": args.model, "weights": str(weights), "weights_sha256": sha256(weights),
              "data_sha256": sha256(archive_path), "config": config, "gpu": gpu["name"],
              "gpu_index": args.gpu, "batch_size": args.batch_size, "embedding_dimensions": features.shape[1],
              "embedding_wall_s": round(embedding_seconds, 2), **evaluate(query, gallery, features)}
    path = BENCH / f"{args.dataset}_{args.model}.json"
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    temporary.replace(path)
    print(json.dumps(result, indent=2), flush=True)


if __name__ == "__main__":
    main()
