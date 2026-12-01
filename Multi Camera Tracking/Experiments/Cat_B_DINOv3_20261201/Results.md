# First Cat B training run

The prototype adds a 24,576-parameter residual projection to frozen DINOv3 ViT-S/16. It learns from manually matched cross-camera views and reviewed lookalikes within each query's gallery. The pilot used 11 earlier positive query cases, 128 crops and 336 triplets. After 24 training steps, the objective fell from 1.3749 to 0.2351. The exported head reloaded and reproduced the embeddings.

| Configuration | Earlier development rank-1 | Earlier development mAP | Highest score among two no-match queries |
|---|---:|---:|---:|
| Frozen DINOv3 ViT-S/16 | 5/9 | 64.26% | 0.8764 |
| DINOv3 with local projection | 5/9 | 66.48% | 0.8511 |

Development cases came from earlier main-road and A–C reviews. Track keys and exact image hashes were checked between training, development validation and the reserved hard-case gallery. The hard-case crops were neither encoded nor scored. The older split still needs a full physical-identity audit before it can support a final training comparison. Two no-match queries provide very limited evidence on operating thresholds.

Compare a compact second Cat B backbone on the same reviewed split once the full identity audit is complete. Keep the existing Cat A checkpoints as frozen references. CLIP-ReID has local PyTorch weights. Occurra's author publishes a PyTorch bundle, which needs an inference parity check against the measured ONNX checkpoint before backbone fine-tuning.

[Manifest](Pilot_Split.json) · [Scores and configuration](Results.json) · [Trained head](DINOv3_S16_Local_Projection.pt)
