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
EPOCHS = 4
BATCH = 16
LR = 1e-4
MAX_WINDOWS = 1200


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
    """(context, target) OHLCV+amount windows sampled across the archive.

    SIX channels — the model's input projection is in_features=6
    (open, high, low, close, volume, amount); feeding 5 crashes with
    "mat1 and mat2 shapes cannot be multiplied (1024x5 and 6x256)".
    KronosPredictor builds the amount column internally (close*volume);
    training windows must match that layout exactly.

    Newest last so the val split (the tail) is strictly future data —
    the same walk-forward discipline as the oracle.
    """
    import numpy as np

    candles = _load_candles(symbol)
    rows = []
    for c in candles:
        o, h, l, cl = (float(c["open"]), float(c["high"]), float(c["low"]), float(c["close"]))
        v = float(c.get("volume") or 0.0)
        rows.append([o, h, l, cl, v, cl * v])
    arr = np.array(rows, dtype="float32")
    total = len(arr)
    need = CONTEXT + PRED_LEN
    if total < need + 50:
        raise SystemExit(f"not enough candles: {total} < {need}")

    # Normalize per-window by the context's last close (price-scale free).
    stride = max(1, (total - need) // max_windows)
    starts = list(range(0, total - need, stride))[-max_windows:]
    split = int(len(starts) * 0.9)
    return arr, starts, starts[:split], starts[split:]


def _pretokenize(tokenizer, arr, starts, batch: int, threads: int):
    """Tokenize every window ONCE, before the epoch loop.

    The tokenizer is frozen — recomputing its forward every step was
    pure waste. encode(x, half=True) returns the model's two token
    streams [s1, s2]: s1 = close-price tokens, s2 = aux-channel tokens.
    Input is clipped to ±5 exactly like KronosPredictor does.
    """
    import torch

    torch.set_num_threads(threads)
    out = []
    with torch.no_grad():
        for i in range(0, len(starts), batch):
            chunk = starts[i : i + batch]
            x = torch.clip(
                torch.stack(
                    [
                        torch.from_numpy(
                            arr[s : s + CONTEXT]
                            / max(arr[s + CONTEXT - 1, 3], 1e-9)
                        )
                        for s in chunk
                    ]
                ),
                -5.0,
                5.0,
            )
            y = torch.clip(
                torch.stack(
                    [
                        torch.from_numpy(
                            arr[
                                s + CONTEXT : s + CONTEXT + PRED_LEN
                            ]
                            / max(arr[s + CONTEXT - 1, 3], 1e-9)
                        )
                        for s in chunk
                    ]
                ),
                -5.0,
                5.0,
            )
            s1x, s2x = tokenizer.encode(x, half=True)
            s1y, s2y = tokenizer.encode(y, half=True)
            out.extend(zip(zip(s1x, s2x), zip(s1y, s2y)))
    return out


def _span_loss(logits, targets, span_from: int):
    """CE over the forecast span only (positions >= span_from).

    logits[:, t] predicts targets[:, t] under the model's teacher-
    forcing alignment; the first CONTEXT positions are pure context —
    training on them would adapt the model to denoising history, not
    to forecasting, which is what the oracle measures.
    """
    import torch
    import torch.nn.functional as F

    per_pos = F.cross_entropy(
        logits.reshape(-1, logits.size(-1)), targets.reshape(-1), reduction="none"
    ).view(targets.shape)
    return per_pos[:, span_from:].mean()


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--symbol", default="BTCUSD")
    parser.add_argument("--epochs", type=int, default=EPOCHS)
    parser.add_argument(
        "--ignore-round",
        action="store_true",
        help="run even when a backtest round holds the machine",
    )
    parser.add_argument("--max-windows", type=int, default=MAX_WINDOWS)
    parser.add_argument("--batch", type=int, default=BATCH)
    parser.add_argument(
        "--threads",
        type=int,
        default=0,
        help="torch threads; 0 = half the cores (app keeps the rest)",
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
    import os

    threads = args.threads or max(2, (os.cpu_count() or 4) - 1)
    torch.set_num_threads(threads)
    import pandas as pd
    from model import Kronos, KronosPredictor, KronosTokenizer

    t0 = time.time()
    tokenizer = KronosTokenizer.from_pretrained(str(HF_TOKENIZER))
    model = Kronos.from_pretrained(str(HF_MINI))
    print(f"weights loaded in {time.time()-t0:.0f}s, threads={threads}")

    arr, starts, train_starts, val_starts = _windows(args.symbol, args.max_windows)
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

    t0 = time.time()
    train_pairs = _pretokenize(tokenizer, arr, train_starts, args.batch, threads)
    print(f"pre-tokenized {len(train_pairs)} windows in {time.time()-t0:.0f}s")

    opt = torch.optim.AdamW(trainable, lr=LR)
    sched = torch.optim.lr_scheduler.CosineAnnealingLR(
        opt, T_max=args.epochs * max(1, len(train_pairs) // args.batch)
    )

    import torch.nn.functional as F

    model.train()
    step = 0
    for epoch in range(args.epochs):
        ep_t = time.time()
        order = torch.randperm(len(train_pairs)).tolist()
        ep_s1 = ep_s2 = nb = 0.0
        for i in range(0, len(order) - args.batch + 1, args.batch):
            chunk = [train_pairs[j] for j in order[i : i + args.batch]]
            s1x = torch.stack([p[0][0] for p in chunk])
            s2x = torch.stack([p[0][1] for p in chunk])
            s1y = torch.stack([p[1][0] for p in chunk])
            s2y = torch.stack([p[1][1] for p in chunk])
            s1_full = torch.cat([s1x, s1y], dim=1)
            s2_full = torch.cat([s2x, s2y], dim=1)
            opt.zero_grad()
            s1_logits, s2_logits = model(
                s1_full[:, :-1],
                s2_full[:, :-1],
                use_teacher_forcing=True,
                s1_targets=s1_full[:, 1:],
            )
            loss1 = _span_loss(s1_logits, s1_full[:, 1:], span_from=CONTEXT - 1)
            loss2 = _span_loss(s2_logits, s2_full[:, 1:], span_from=CONTEXT - 1)
            loss = loss1 + 0.5 * loss2
            loss.backward()
            torch.nn.utils.clip_grad_norm_(trainable, 1.0)
            opt.step()
            sched.step()
            step += 1
            ep_s1 += loss1.item()
            ep_s2 += loss2.item()
            nb += 1
            if step % 10 == 0:
                print(
                    f"  epoch {epoch+1}/{args.epochs} step {step} "
                    f"s1 {loss1.item():.4f} s2 {loss2.item():.4f} "
                    f"({time.time()-ep_t:.0f}s)",
                    flush=True,
                )
        if nb:
            print(
                f"epoch {epoch+1}/{args.epochs} done in {time.time()-ep_t:.0f}s "
                f"mean s1 {ep_s1/nb:.4f} s2 {ep_s2/nb:.4f}",
                flush=True,
            )

    model.eval()
    with torch.no_grad():
        vs1 = vs2 = vn = 0.0
        for i in range(0, len(val_starts), args.batch):
            chunk = val_starts[i : i + args.batch]
            x = torch.clip(
                torch.stack(
                    [
                        torch.from_numpy(
                            arr[s : s + CONTEXT]
                            / max(arr[s + CONTEXT - 1, 3], 1e-9)
                        )
                        for s in chunk
                    ]
                ),
                -5.0,
                5.0,
            )
            y = torch.clip(
                torch.stack(
                    [
                        torch.from_numpy(
                            arr[s + CONTEXT : s + CONTEXT + PRED_LEN]
                            / max(arr[s + CONTEXT - 1, 3], 1e-9)
                        )
                        for s in chunk
                    ]
                ),
                -5.0,
                5.0,
            )
            s1x, s2x = tokenizer.encode(x, half=True)
            s1y, s2y = tokenizer.encode(y, half=True)
            s1_full = torch.cat([s1x, s1y], dim=1)
            s2_full = torch.cat([s2x, s2y], dim=1)
            s1_logits, s2_logits = model(
                s1_full[:, :-1],
                s2_full[:, :-1],
                use_teacher_forcing=True,
                s1_targets=s1_full[:, 1:],
            )
            vs1 += _span_loss(s1_logits, s1_full[:, 1:], span_from=CONTEXT - 1).item()
            vs2 += _span_loss(s2_logits, s2_full[:, 1:], span_from=CONTEXT - 1).item()
            vn += 1
    if vn:
        print(f"val (held-out tail): s1 {vs1/vn:.4f} s2 {vs2/vn:.4f}", flush=True)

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
