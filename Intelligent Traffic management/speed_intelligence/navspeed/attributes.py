"""Vehicle attributes from the best crops: body type (for size priors) and colour.

Body type uses zero-shot CLIP until a classifier fine-tuned on local models exists.
"""
import cv2
import numpy as np

BODY_PROMPTS = {
    "small hatchback": ["a photo of a small hatchback car", "a photo of a Suzuki Alto", "a photo of a Suzuki Mehran",
                        "a photo of a Suzuki Cultus hatchback", "a photo of a Suzuki Wagon R"],
    "sedan": ["a photo of a sedan car", "a photo of a Toyota Corolla", "a photo of a Honda City", "a photo of a Honda Civic"],
    "suv": ["a photo of an SUV", "a photo of a crossover SUV", "a photo of a Toyota Fortuner"],
    "pickup truck": ["a photo of a pickup truck", "a photo of a Toyota Hilux"],
    "van": ["a photo of a small van", "a photo of a Suzuki Bolan carry van", "a photo of a Suzuki Ravi pickup"],
    "bus": ["a photo of a bus", "a photo of a coaster minibus"],
    "truck": ["a photo of a truck", "a photo of a tractor"],
    "motorcycle": ["a photo of a motorcycle with a rider"],
    "bicycle": ["a photo of a bicycle with a rider"],
}

COLOURS = ["white", "silver", "grey", "black", "red", "blue", "green", "yellow", "brown", "beige"]


class Attributes:
    def __init__(self, device="cpu"):
        import open_clip
        import torch
        self.torch, self.device = torch, device
        self.model, _, self.pre = open_clip.create_model_and_transforms("ViT-B-32", pretrained="laion2b_s34b_b79k", device=device)
        tok = open_clip.get_tokenizer("ViT-B-32")
        self.body_names, prompts, self.owner = list(BODY_PROMPTS), [], []
        for i, k in enumerate(self.body_names):
            prompts += BODY_PROMPTS[k]
            self.owner += [i] * len(BODY_PROMPTS[k])
        colour_prompts = [f"a photo of a {c} car" for c in COLOURS]
        with torch.no_grad():
            self.body_txt = self._norm(self.model.encode_text(tok(prompts).to(device)))
            self.col_txt = self._norm(self.model.encode_text(tok(colour_prompts).to(device)))
        self.owner = np.array(self.owner)

    def _norm(self, x):
        return x / x.norm(dim=-1, keepdim=True)

    def __call__(self, crops):
        """crops: BGR images of one vehicle. Returns body-type probabilities and colour."""
        from PIL import Image
        imgs = [self.pre(Image.fromarray(cv2.cvtColor(c, cv2.COLOR_BGR2RGB))) for c in crops[:4]]
        with self.torch.no_grad():
            f = self._norm(self.model.encode_image(self.torch.stack(imgs).to(self.device))).mean(0, keepdim=True)
            f = self._norm(f)
            s = (100 * f @ self.body_txt.T).softmax(-1).cpu().numpy()[0]
            c = (100 * f @ self.col_txt.T).softmax(-1).cpu().numpy()[0]
        body = np.array([s[self.owner == i].sum() for i in range(len(self.body_names))])
        return dict(body=self.body_names[int(body.argmax())], body_conf=round(float(body.max()), 3),
                    body_probs={k: round(float(v), 3) for k, v in zip(self.body_names, body)},
                    colour=COLOURS[int(c.argmax())], colour_conf=round(float(c.max()), 3))
