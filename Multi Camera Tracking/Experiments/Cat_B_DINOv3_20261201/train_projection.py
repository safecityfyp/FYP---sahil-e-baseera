"""Fit a lightweight residual Re-ID head on frozen DINOv3 features."""
from pathlib import Path
from statistics import mean
import sys
from time import perf_counter
from types import SimpleNamespace

from prepare_pilot import HERE, PROJECT, MANIFEST, assemble, digest, save

sys.path.insert(0, str(PROJECT / ".ModelForRun"))
from benchmark_a1_pairs import embeddings
from extract_vehicles import select_gpu

BACKBONE = "dinov3-small"
STEPS = 24
HIDDEN = 32
SEED = 20261201
MARGIN = 0.15
TEMPERATURE = 0.1


def embedding_inputs(data):
    paths = {}
    for split in ("training", "development_validation"):
        for case in data[split]:
            for view in [case["query"], *case["gallery"]]:
                for crop in view["images"]:
                    path = Path(crop["path"])
                    if path not in paths:
                        if digest(path) != crop["sha256"]:
                            raise ValueError(f"Training or validation crop changed: {path}")
                        paths[path] = SimpleNamespace(path=path, quality=1)
    if len(paths) > 300:
        raise ValueError("Development run exceeded the configured image budget")
    return list(paths.items())


def triplets(cases):
    examples = []
    for q in cases:
        anchors = [Path(r["path"]) for r in q["query"]["images"]]
        positives = [Path(r["path"]) for g in q["gallery"] if g["match"] for r in g["images"]]
        negatives = [Path(g["images"][0]["path"]) for g in q["gallery"] if not g["match"]]
        examples.extend((a, p, n) for a in anchors for p in positives for n in negatives)
    return examples


def evaluate(cases, features):
    rows = []
    for q in cases:
        vector = features[Path(q["query"]["images"][0]["path"])]
        hits = sorted(
            ({"id": g["id"], "score": float(vector @ features[Path(g["images"][0]["path"])]), "match": g["match"]}
             for g in q["gallery"]),
            key=lambda hit: (-hit["score"], hit["id"]),
        )
        ranks = [i for i, hit in enumerate(hits, 1) if hit["match"]]
        rows.append({"id": q["id"], "status": q["status"], "positive_ranks": ranks, "hits": hits})
    positive = [r for r in rows if r["status"] == "match"]
    absent = [r for r in rows if r["status"] == "no_match"]
    return {
        "match_queries": len(positive), "no_match_queries": len(absent),
        "rank_1": sum(r["positive_ranks"][0] == 1 for r in positive),
        "mAP": mean(mean(i / rank for i, rank in enumerate(r["positive_ranks"], 1)) for r in positive),
        "highest_no_match_score": max((r["hits"][0]["score"] for r in absent), default=None),
        "rankings": rows,
    }


def main():
    data = assemble()
    inputs = embedding_inputs(data)
    gpu = select_gpu(1)
    import numpy as np
    import torch
    from torch import nn
    from torch.nn import functional as F

    torch.manual_seed(SEED)
    started = perf_counter()
    fixed, encoder = embeddings(BACKBONE, inputs, 16)
    features = torch.from_numpy(np.stack(list(fixed.values()))).cuda()
    input_dim = features.shape[1]
    position = {path: row for row, path in enumerate(fixed)}
    pairs = triplets(data["training"])
    rows = torch.tensor([[position[v] for v in pair] for pair in pairs], device="cuda")
    train_positions = torch.unique(rows)

    head = nn.Sequential(
        nn.Linear(input_dim, HIDDEN, bias=False), nn.GELU(), nn.Linear(HIDDEN, input_dim, bias=False)
    ).cuda()
    nn.init.zeros_(head[2].weight)
    optimizer = torch.optim.AdamW(head.parameters(), lr=0.003, weight_decay=0.01)

    def embed():
        return F.normalize(features + head(features), dim=1)

    def objective(vectors):
        anchor, positive, negative = (vectors[rows[:, i]] for i in range(3))
        positive_cosine = (anchor * positive).sum(dim=1)
        negative_cosine = (anchor * negative).sum(dim=1)
        residual = vectors[train_positions] - features[train_positions]
        return (F.softplus((negative_cosine - positive_cosine + MARGIN) / TEMPERATURE).mean()
                + 0.15 * residual.square().sum(dim=1).mean())

    with torch.no_grad():
        initial = float(objective(features))
    for _ in range(STEPS):
        optimizer.zero_grad(set_to_none=True)
        loss = objective(embed())
        if not torch.isfinite(loss):
            raise ValueError("Training loss is not finite")
        loss.backward()
        optimizer.step()
    with torch.no_grad():
        trained = embed()
        final = float(objective(trained))
        output = trained.cpu().numpy()
    adapted = dict(zip(fixed, output, strict=True))
    if final >= initial:
        raise ValueError("The embedding head did not reduce the training objective")

    checkpoint = HERE / "DINOv3_S16_Local_Projection.pt"
    torch.save({
        "backbone": BACKBONE, "backbone_sha256": encoder["sha256"],
        "split_sha256": digest(MANIFEST), "input_dim": input_dim, "hidden_dim": HIDDEN,
        "format": "l2_normalize(base + up(gelu(down(base))))",
        "state_dict": {key: value.detach().cpu() for key, value in head.state_dict().items()},
    }, checkpoint)
    saved = torch.load(checkpoint, map_location="cpu", weights_only=True)
    head.load_state_dict(saved["state_dict"], strict=True)
    with torch.no_grad():
        torch.testing.assert_close(embed(), trained)

    validation = data["development_validation"]
    scores = {"frozen_dinov3": evaluate(validation, fixed),
              "local_projection": evaluate(validation, adapted)}
    result = {
        "scope": "Bounded Cat B development run. Latest hard-case gallery stayed reserved. No claims of physical-identity-disjoint test performance.",
        "configuration": {"seed": SEED, "steps": STEPS, "projection_hidden": HIDDEN,
                          "learning_rate": 0.003, "margin": MARGIN, "temperature": TEMPERATURE},
        "data": data["counts"], "split_sha256": digest(MANIFEST), "encoder": encoder, "gpu": gpu,
        "triplets": len(pairs), "trainable_parameters": sum(p.numel() for p in head.parameters()),
        "objective": {"initial": initial, "final": final},
        "checkpoint": {"path": str(checkpoint), "sha256": digest(checkpoint), "reload_verified": True},
        "wall_seconds": round(perf_counter() - started, 3),
        "development": scores,
    }
    save(HERE / "Results.json", result)
    print("Triplets", len(pairs), "objective", round(initial, 5), "to", round(final, 5))
    for label, metrics in scores.items():
        print(label, {key: val for key, val in metrics.items() if key != "rankings"})


if __name__ == "__main__":
    main()
