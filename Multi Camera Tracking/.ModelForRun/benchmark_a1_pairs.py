import argparse
import csv
import gc
import json
import sys
import time
from collections import defaultdict
from pathlib import Path

import numpy as np
from PIL import Image

from benchmark_vric import FRIEND_WEIGHTS, model_for, sha256
from extract_vehicles import ROOT, select_gpu, write_csv
from handoff_pilot import Crop, representative_crops


PROJECT = ROOT.parent
HANDOFF = PROJECT / 'Handoff'
ENCODERS = ('clip-reid', 'fastreid', 'siglip2-vehicle', 'dinov2')


def track_key(row, side):
    return row[f'{side}_camera'], row[f'{side}_clip'], int(row[f'{side}_track'])


def reviewed_pairs():
    ledger = json.loads((HANDOFF / 'A1_Phase1_Cross_Camera_References.json').read_text(encoding='utf-8'))
    latest = {}
    for number, file in enumerate(ledger['source_reviews'], 1):
        with Path(file).open(encoding='utf-8-sig', newline='') as handle:
            for row in csv.DictReader(handle):
                pair = tuple(sorted((track_key(row, 'query'), track_key(row, 'candidate'))))
                latest[pair] = {'round': number, **row}
    provisional = {row['case_id'] for row in ledger['reversed_or_provisional_pairs']
                   if row['review_status'].startswith('needs_')}
    pairs = [row for row in latest.values()
             if row['case_id'] not in provisional and row['decision'] in ('same', 'different')]
    summary = ledger['review_summary']
    assert sum(row['decision'] == 'same' for row in pairs) == summary['reviewer_supported_pairs']
    assert sum(row['decision'] == 'different' for row in pairs) == summary['reviewed_different_pairs']
    return pairs, sorted(provisional)


def shared_views(pairs, output):
    by_clip = defaultdict(set)
    for row in pairs:
        for side in ('query', 'candidate'):
            camera, clip, number = track_key(row, side)
            by_clip[clip].add((camera, clip, number))
    crops = defaultdict(list)
    for clip, keys in by_clip.items():
        root = PROJECT / 'A1' / clip
        with (root / 'Data' / 'crops.csv').open(encoding='utf-8-sig', newline='') as handle:
            for row in csv.DictReader(handle):
                key = row['camera'], clip, int(row['track_id'])
                path = root / row['path']
                if key in keys and path.is_file():
                    crops[key].append(Crop(path, float(row['elapsed_s']), (), float(row['quality_score'])))
    expected = set().union(*by_clip.values())
    if expected != crops.keys():
        raise ValueError(f'Reviewed tracks without available crop views: {expected - crops.keys()}')
    selected = {key: representative_crops(crops[key]) for key in sorted(crops)}
    flat = [(key, crop) for key, choices in selected.items() for crop in choices]
    write_csv(output / 'views.csv', ['camera', 'clip', 'track', 'crop', 'elapsed_s', 'quality'], [
        dict(camera=key[0], clip=key[1], track=key[2], crop=str(crop.path.relative_to(PROJECT)),
             elapsed_s=crop.elapsed, quality=crop.quality) for key, crop in flat
    ])
    return flat


def fastreid():
    import torch

    source = FRIEND_WEIGHTS.parent / 'mtmc_run_c1_c2' / '_fastreid'
    sys.path.insert(0, str(source))
    from fastreid.config import get_cfg
    from fastreid.modeling.meta_arch import build_model

    cfg = get_cfg()
    cfg.merge_from_file(str(source / 'configs' / 'VeRi' / 'sbs_R50-ibn.yml'))
    cfg.MODEL.BACKBONE.PRETRAIN = False
    cfg.MODEL.DEVICE = 'cuda:0'
    weights = FRIEND_WEIGHTS / 'veri_sbs_R50-ibn.pth'
    state = torch.load(weights, map_location='cpu', weights_only=True)['model']
    state = {key.removeprefix('module.'): value for key, value in state.items()}
    # The archived checkpoint predates the classifier rename in the bundled FastReID code.
    state['heads.weight'] = state.pop('heads.classifier.weight')
    cfg.MODEL.HEADS.NUM_CLASSES = state['heads.weight'].shape[0]
    model = build_model(cfg)
    for name in ('pixel_mean', 'pixel_std'):
        saved = state.pop(name)
        current = getattr(model, name).detach().cpu()
        if not torch.allclose(saved.reshape(-1), current.reshape(-1)):
            raise ValueError(f'FastReID normalization mismatch for {name}')
    state.pop('heads.bnneck.num_batches_tracked', None)
    model.load_state_dict(state, strict=True)
    model.eval()

    def encode(images):
        resized = [image.resize((256, 256), Image.Resampling.BICUBIC) for image in images]
        data = torch.from_numpy(np.stack(resized)).to('cuda', dtype=torch.float32).permute(0, 3, 1, 2)
        return (model(data) + model(data.flip((3,)))) / 2

    return encode, weights, 'PyTorch CUDA, FP32, 256px bicubic RGB 0–255 and flip averaging'


def dinov3_small():
    import timm
    import torch

    weights = ROOT / 'models' / 'frontier' / 'dinov3_vits16.safetensors'
    model = timm.create_model('vit_small_patch16_dinov3.lvd1689m', num_classes=0,
                              checkpoint_path=str(weights)).eval().cuda()
    preprocessing = timm.data.create_transform(**timm.data.resolve_model_data_config(model), is_training=False)

    def encode(images):
        return model(torch.stack([preprocessing(image) for image in images]).cuda())

    return encode, weights, 'PyTorch CUDA, FP32, DINOv3 ViT-S/16 with timm validation transform'


def embeddings(name, flat, batch_size):
    import torch

    local_factory = {'fastreid': fastreid, 'dinov3-small': dinov3_small}.get(name)
    encode, weights, description = local_factory() if local_factory else model_for(name)
    vectors = {}
    started = time.perf_counter()
    with torch.inference_mode():
        for start in range(0, len(flat), batch_size):
            batch = flat[start:start + batch_size]
            images = []
            for _, crop in batch:
                with Image.open(crop.path) as image:
                    images.append(image.convert('RGB'))
            result = encode(images)
            if isinstance(result, torch.Tensor):
                result = result.float().cpu().numpy()
            norms = np.linalg.norm(result, axis=1, keepdims=True)
            if not np.isfinite(result).all() or (norms <= 0).any() or len(result) != len(batch):
                raise ValueError(f'Invalid {name} embeddings')
            for (key, crop), v in zip(batch, result / norms, strict=True):
                if key in vectors:
                    vectors[key] += v * crop.quality
                else:
                    vectors[key] = v * crop.quality
    for key, value in vectors.items():
        vectors[key] = value / np.linalg.norm(value)
    return vectors, dict(weights=str(weights), sha256=sha256(weights), configuration=description,
                         embedding_seconds=round(time.perf_counter() - started, 2))


def metrics(scores, labels):
    positives = scores[labels]
    negatives = scores[~labels]
    counts = dict(same=len(positives), different=len(negatives))
    if not len(positives) or not len(negatives):
        return {**counts, 'roc_auc': None, 'average_precision': None}
    gaps = positives[:, None] - negatives
    auc = ((gaps > 0).sum() + 0.5 * (gaps == 0).sum()) / gaps.size
    order = np.argsort(-scores, kind='stable')
    endpoints = np.r_[np.flatnonzero(np.diff(scores[order])), len(order)-1]
    true_positives = np.cumsum(labels[order])[endpoints]
    average_precision = np.sum(np.diff(np.r_[0, true_positives]) * true_positives / (endpoints + 1)) / len(positives)
    return {**counts, 'roc_auc': float(auc), 'average_precision': float(average_precision)}


def main():
    parser = argparse.ArgumentParser(description='Score frozen encoders on the A1 reviewed development pairs.')
    parser.add_argument('--gpu', type=int, default=1)
    parser.add_argument('--include-dinov3-small', action='store_true')
    parser.add_argument('--output', type=Path, default=HANDOFF / 'A1_Pair_Benchmark')
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    pairs, exclusions = reviewed_pairs()
    flat = shared_views(pairs, args.output)
    gpu = select_gpu(args.gpu)
    import torch

    print(f'{len(pairs)} pairs, {len({key for key, _ in flat})} tracks, {len(flat)} shared crop views', flush=True)
    configs, scores = {}, {}
    encoders = (*ENCODERS, 'dinov3-small') if args.include_dinov3_small else ENCODERS
    for name in encoders:
        vectors, configs[name] = embeddings(name, flat, 16)
        scores[name] = np.array([float(vectors[track_key(row, 'query')] @ vectors[track_key(row, 'candidate')])
                                 for row in pairs])
        print(f'Finished {name}', flush=True)
        gc.collect()
        torch.cuda.empty_cache()
    scores['clip-fast-ensemble'] = (scores['clip-reid'] + 0.7**2 * scores['fastreid']) / (1 + 0.7**2)
    labels = np.array([row['decision'] == 'same' for row in pairs])
    car = np.array([row['class'] == 'car' for row in pairs])
    early = np.array([row['round'] < 3 for row in pairs])
    masks = {'all': np.ones(len(pairs), dtype=bool), 'cars': car, 'motorcycles': ~car,
             'rounds_1_2_cars': early & car, 'round_3_cars': ~early & car}
    metrics_by_model = {name: {group: metrics(values[mask], labels[mask]) for group, mask in masks.items()}
                        for name, values in scores.items()}
    pair_rows = [{**row, **{name: float(values[i]) for name, values in scores.items()}}
                 for i, row in enumerate(pairs)]
    write_csv(args.output / 'pair_scores.csv', list(pair_rows[0]), pair_rows)
    summary = dict(scope='reviewed A1 development pairs', gpu=gpu, pair_count=len(pairs), view_count=len(flat),
                   excluded_cases=exclusions, encoders=configs, ensemble='(CLIP + 0.49 * FastReID) / 1.49',
                   pooling='Up to two quality-ranked shared crop views, weighted by saved crop quality',
                   metrics=metrics_by_model)
    (args.output / 'summary.json').write_text(json.dumps(summary, indent=2) + '\n', encoding='utf-8')


if __name__ == '__main__':
    main()
