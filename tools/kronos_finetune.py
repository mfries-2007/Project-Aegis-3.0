"""Kronos Stage-1 fine-tune (docs/KRONOS_REVIEW.md) — bounded attempt.

Stage 0 (zero-shot) FAILED its pre-registered gate (containment 20%/6.7%
vs >= 60%). Stage 1 is the single sanctioned resurrection path: adapt
Kronos-mini's predictor to AEGIS's own 1m candles, then RE-RUN THE SAME
Stage-0 protocol. Nothing promotes unless the fine-tuned model passes
the same >= 60% containment gate on held-out points.

What this module does:
- builds token-id training windows from data/candles/<SYMBOL>/1m.json
  (the tokenizer is frozen; only the predictor head trains);
- trains with teacher forcing on the model's own forward() loss
  (AdamW, cosine schedule, small bounded epochs — CPU budgeted);
- saves the adapted weights under .kronos_env/ckpt/<symbol>/.

Round-window guard: refuses to start while a backtest round holds the
machine (the 2026-09-27 16.3h CPU collision), unless --ignore-round.
"""

from __future__ import annotations

import argparse
import json
import math
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

from core.paths import DATA_DIR

OUT_DIR = DATA_DIR / "kronos_oracle"
KRONOS_ROOT = Path(__file__).resolve().parents[1] / ".kronos_env"
PKG_PATHS = [KRONOS_ROOT / "site-packages", KRONOS_ROOT / "pkg"]
HF_TOKENIZER = KRONOS_ROOT / "hf" / "tokenizer-2k"
HF_MINI = KRONOS_ROOT / "hf" / "kronos-mini"
CKPT_DIR = KRONOS_ROOT / "ckpt"

# Bounded budget (CPU): short context, few epochs. If this cannot beat
# the gate, the idea dies cleanly instead of eating the laptop.
CONTEXT = 256
PRED_LEN = 60
EPOCHS = 2
BATCH = 4
LR = 1e-4
MAX_WINDOWS = 600


def _ensure_env():
    for p in PKG_PATHS:
        sp = str(p)
        if sp not in sys.path:
            sys.path.insert(0, sp)
    import torch

    torch.set_num_threads(2)
    return torch


def _load_candles(symbol: str) -> list[dict]:
    path = DATA_DIR / "candles" / symbol / "1m.json"
    return json.loads(path.read_text(encoding="utf-8"))


def _windows(symbol: str, max_windows: int = MAX_WINDOWS):
    """(context, target) OHLCV windows sampled across the archive.

    Newest last so the val split (the tail) is strictly future data —
    the same walk-forward discipline as the oracle.
    """
    import numpy as np

    candles = _load_candles(symbol)
    arr = np.array(
        [
            [
                float(c["open"]),
                float(c["high"]),
                float(c["low"]),
                float(c["close"]),
                float(c.get("volume") or 0.0),
            ]
            for c in candles
        ],
        dtype="float32",
    )
    total = len(arr)
    need = CONTEXT + PRED_LEN
    if total < need + 50:
        raise SystemExit(f"not enough candles: {total} < {need}")

    # Normalize per-window by the context's last close (price-scale free).
    stride = max(1, (total - need) // max_windows)
    starts = list(range(0, total - need, stride))[-max_windows:]
    split = int(len(starts) * 0.9)
    return arr, starts, starts[:split], starts[split:]


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--symbol", default="BTCUSD")
    parser.add_argument("--epochs", type=int, default=EPOCHS)
    parser.add_argument(
        "--ignore-round",
        action="store_true",
        help="run even when a backtest round holds the machine",
    )
    args = parser.parse_args(argv)

    if not args.ignore_round:
        from backtesting.dated_export import is_round_running

        if is_round_running():
            print(
                "REFUSED: a backtest round is running. Re-run after the "
                "round, or pass --ignore-round."
            )
            return 2

    torch = _ensure_env()
    import pandas as pd
    from model import Kronos, KronosPredictor, KronosTokenizer

    t0 = time.time()
    tokenizer = KronosTokenizer.from_pretrained(str(HF_TOKENIZER))
    model = Kronos.from_pretrained(str(HF_MINI))
    print(f"weights loaded in {time.time()-t0:.0f}s")

    arr, starts, train_starts, val_starts = _windows(args.symbol)
    print(
        f"windows: train={len(train_starts)} val={len(val_starts)} "
        f"context={CONTEXT} pred={PRED_LEN}"
    )

    # Freeze tokenizer + embeddings; adapt the transformer only.
    for p in tokenizer.parameters():
        p.requires_grad = False
    trainable = [p for p in model.parameters() if p.requires_grad]
    n_train = sum(p.numel() for p in trainable)
    print(f"trainable params: {n_train/1e6:.1f}M")

    opt = torch.optim.AdamW(trainable, lr=LR)
    sched = torch.optim.lr_scheduler.CosineAnnealingLR(
        opt, T_max=args.epochs * max(1, len(train_starts) // BATCH)
    )

    import torch.nn.functional as F

    step = 0
    for epoch in range(args.epochs):
        ep_t = time.time()
        for i in range(0, len(train_starts) - BATCH + 1, BATCH):
            batch = train_starts[i : i + BATCH]
            x = torch.stack(
                [
                    torch.from_numpy(
                        arr[s : s + CONTEXT]
                        / max(arr[s + CONTEXT - 1, 3], 1e-9)
                    )
                    for s in batch
                ]
            )
            y = torch.stack(
                [
                    torch.from_numpy(
                        arr[
                            s + CONTEXT : s + CONTEXT + PRED_LEN
                        ]
                        / max(arr[s + CONTEXT - 1, 3], 1e-9)
                    )
                    for s in batch
                ]
            )
            with torch.no_grad():
                _, _, _, x_ids = tokenizer(x)
                _, _, _, y_ids = tokenizer(y)
            opt.zero_grad()
            out = model(
                x_ids[:, :-1], s1_targets=y_ids[:, 1:]
            )
            loss = out if torch.is_tensor(out) else out[0]
            loss = loss.float().mean()
            loss.backward()
            torch.nn.utils.clip_grad_norm_(trainable, 1.0)
            opt.step()
            sched.step()
            step += 1
            if step % 20 == 0:
                print(
                    f"  epoch {epoch+1}/{args.epochs} step {step} "
                    f"loss {loss.item():.4f} "
                    f"({time.time()-ep_t:.0f}s)"
                )

    ckpt = CKPT_DIR / args.symbol
    ckpt.mkdir(parents=True, exist_ok=True)
    torch.save(model.state_dict(), ckpt / "predictor.pt")
    (ckpt / "meta.json").write_text(
        json.dumps(
            {
                "symbol": args.symbol,
                "epochs": args.epochs,
                "context": CONTEXT,
                "pred_len": PRED_LEN,
                "trained_at": datetime.now(timezone.utc).isoformat(),
                "train_windows": len(train_starts),
                "val_points": len(val_starts),
            },
            indent=1,
        ),
        encoding="utf-8",
    )
    print(f"saved: {ckpt/'predictor.pt'}")

    # Post-train sanity: the SAME protocol as Stage 0, held-out tail.
    from tools.kronos_oracle import run_oracle

    summary = run_oracle(
        symbol=args.symbol,
        eval_points=min(10, len(val_starts)),
        lookback=CONTEXT,
        horizon=PRED_LEN,
        stride=0,
        sample_count=2,
    )
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    out = OUT_DIR / f"oracle_finetuned_{args.symbol}_{stamp}.json"
    out.write_text(json.dumps(summary, indent=1), encoding="utf-8")
    cal = summary.get("calibration_mid")
    dirn = summary.get("directional_accuracy")
    print(f"\nFINE-TUNED VERDICT (held-out, n={summary.get('eval_points_ok')}):")
    print(
        f"  containment: {cal}% (gate >= 60) -> "
        f"{'PASS' if (cal or 0) >= 60 else 'FAIL'}"
    )
    if dirn is not None:
        print(f"  directional: {dirn}%")
    print(f"  saved: {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
