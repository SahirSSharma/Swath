"""Fine-tune the radar ship detector on MRSSD (CC0) + SSDD train (Apache-2.0) on Apple MPS."""
from __future__ import annotations
import argparse, json, math, time
from pathlib import Path

import torch

from datasets import training_sets, ROOT
from model import build, device, ShipDataset, collate
from evaluate import evaluate

OUT = ROOT / 'work/ships/model'


def main():
    p = argparse.ArgumentParser(); p.add_argument('--epochs', type=int, default=8); p.add_argument('--batch', type=int, default=4)
    p.add_argument('--limit', type=int, default=0, help='train on the first N samples (timing runs)'); args = p.parse_args()
    OUT.mkdir(parents=True, exist_ok=True); torch.manual_seed(0)
    sets = training_sets(); train = sets['train'][:args.limit] if args.limit else sets['train']
    dev = device(); model = build().to(dev)
    loader = torch.utils.data.DataLoader(ShipDataset(train, augment=True), batch_size=args.batch, shuffle=True, num_workers=4, collate_fn=collate, persistent_workers=True)
    params = [p for p in model.parameters() if p.requires_grad]
    opt = torch.optim.SGD(params, lr=0.01, momentum=0.9, weight_decay=1e-4)
    steps = args.epochs * len(loader); warm = min(500, steps // 10)
    sched = torch.optim.lr_scheduler.LambdaLR(opt, lambda s: (s + 1) / warm if s < warm else 0.5 * (1 + math.cos(math.pi * (s - warm) / max(1, steps - warm))))
    log, best = [], -1
    for epoch in range(args.epochs):
        model.train(); t0 = time.time(); total = 0
        for i, (images, targets) in enumerate(loader):
            images = [im.to(dev) for im in images]; targets = [{k: v.to(dev) for k, v in t.items()} for t in targets]
            loss = sum(model(images, targets).values())
            opt.zero_grad(); loss.backward(); torch.nn.utils.clip_grad_norm_(params, 10.0); opt.step(); sched.step()
            total += loss.item()
            if i % 100 == 0: print(f'epoch {epoch} step {i}/{len(loader)} loss {loss.item():.3f} {time.time()-t0:.0f}s', flush=True)
        val = evaluate(model, sets['val'], dev)
        log.append({'epoch': epoch, 'train_loss': total / len(loader), 'seconds': round(time.time() - t0), 'val': val}); print(log[-1], flush=True)
        torch.save(model.state_dict(), OUT / 'last.pt')
        if val['AP50'] > best: best = val['AP50']; torch.save(model.state_dict(), OUT / 'best.pt')
        (OUT / 'train-log.json').write_text(json.dumps(log, indent=1))


if __name__ == '__main__':
    main()
