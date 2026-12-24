"""Radar ship detector: torchvision Faster R-CNN (ResNet-50 FPN v2, BSD-3) with small anchors."""
from __future__ import annotations
import random

import numpy as np
import torch
from PIL import Image
from torchvision.models.detection import fasterrcnn_resnet50_fpn_v2, FasterRCNN_ResNet50_FPN_V2_Weights
from torchvision.models.detection.anchor_utils import AnchorGenerator
from torchvision.models.detection.faster_rcnn import FastRCNNPredictor

# Default anchors start at 32 px; ships here are often 8–40 px.
ANCHORS = ((16,), (32,), (64,), (128,), (256,))


def build(pretrained=True):
    weights = FasterRCNN_ResNet50_FPN_V2_Weights.COCO_V1 if pretrained else None
    model = fasterrcnn_resnet50_fpn_v2(weights=weights, min_size=640, max_size=1024,
                                       box_detections_per_img=200, box_score_thresh=0.05)
    model.rpn.anchor_generator = AnchorGenerator(ANCHORS, ((0.5, 1.0, 2.0),) * len(ANCHORS))
    model.roi_heads.box_predictor = FastRCNNPredictor(model.roi_heads.box_predictor.cls_score.in_features, 2)
    return model


def device():
    return torch.device('mps' if torch.backends.mps.is_available() else 'cpu')


def load_gray(path):
    return np.asarray(Image.open(path).convert('L'), dtype=np.uint8)


def to_tensor(gray):
    t = torch.from_numpy(gray).float().div(255)
    return t.expand(3, *t.shape).contiguous()


class ShipDataset(torch.utils.data.Dataset):
    def __init__(self, samples, augment=False):
        self.samples, self.augment = samples, augment

    def __len__(self):
        return len(self.samples)

    def __getitem__(self, i):
        s = self.samples[i]; img = load_gray(s['path']); h, w = img.shape
        boxes = np.array(s['boxes'], dtype=np.float32).reshape(-1, 4)
        if s['normalized']: boxes *= [w, h, w, h]
        boxes = np.clip(boxes, 0, [w, h, w, h])
        boxes = boxes[(boxes[:, 2] - boxes[:, 0] >= 2) & (boxes[:, 3] - boxes[:, 1] >= 2)]
        if self.augment:
            if random.random() < .5: img = img[:, ::-1]; boxes[:, [0, 2]] = w - boxes[:, [2, 0]]
            if random.random() < .5: img = img[::-1]; boxes[:, [1, 3]] = h - boxes[:, [3, 1]]
            if random.random() < .5:  # transpose: ships have no preferred heading
                img = img.T; boxes = boxes[:, [1, 0, 3, 2]]
            # Radiometric jitter: archives are stretched differently from the target imagery.
            g = random.uniform(.6, 1.5); img = (255 * (img / 255.0) ** g * random.uniform(.8, 1.2)).clip(0, 255).astype(np.uint8)
        target = {'boxes': torch.from_numpy(np.ascontiguousarray(boxes, dtype=np.float32)), 'labels': torch.ones(len(boxes), dtype=torch.int64)}
        return to_tensor(np.ascontiguousarray(img)), target


def collate(batch):
    return tuple(zip(*batch))
