"""
File-based learning database.

Every closed trade becomes one durable, human-readable record on disk:

    data/learning/trades/<source>/<trade_id>.json
    data/learning/index.jsonl  (append-only, one line per ingested trade)

Records are deduplicated by trade id, so re-ingesting is always safe. The
learning store never writes to the trade stores; it only reads them.
"""

import json
from pathlib import Path

from core.paths import DATA_DIR

from paper_trading.context import json_safe
from learning.context_join import (
    _regime_from_context,
    extract_market_state,
)

from reports.excel_export import (
    normalize_paper_trade,
    normalize_signal_trade,
)


LEARNING_DIR = DATA_DIR / "learning"

# Test/probe strategy names that must never reach the evidence table,
# the ML frame, memory/decay or bayesian cells (load_all filters them).
# Exact match only — a real strategy that merely contains one of these
# words is unaffected.
POISON_STRATEGIES = frozenset(
    {"TEST", "SMOKE_TEST", "GUI_PROOF", "S"}
)
INDEX_FILE = LEARNING_DIR / "index.jsonl"


def _regime_from_context(context):
    """Extract a regime label from a decision context, or None."""
    if not context:
        return None
    regime = context.get("regime")
    if isinstance(regime, dict):
        return regime.get("state") or regime.get("regime") or None
    return regime or None


def _decision_confidence(context):
    """Extract the decision confidence from a context, or None."""
    if not context:
        return None
    decision = context.get("decision")
    if isinstance(decision, dict):
        return decision.get("confidence")
    return None


def _load_jsonl(path):
    if not path.exists():
        return []
    records = []
    with path.open(encoding="utf-8") as stream:
        for line in stream:
            if line.strip():
                records.append(json.loads(line))
    return records


def _write_jsonl(path, records):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as stream:
        for record in records:
            stream.write(json.dumps(record, sort_keys=True) + "\n")


class LearningDatabase:
    """Durable per-trade learning records stored as JSON files."""

    def __init__(self, base_dir: Path = None):
        self.base_dir = Path(base_dir) if base_dir else LEARNING_DIR
        self.index_path = self.base_dir / "index.jsonl"

    # -------------------------------------------------
    # Ingest
    # -------------------------------------------------

    def _trade_dir(self, source):
        return self.base_dir / "trades" / str(source).lower()

    def _record_path(self, record):
        return self._trade_dir(record["source"]) / f"{record['trade_id']}.json"

    def build_record(self, normalized_trade, extra=None):
        """Normalize an export row into a learning record."""
        record = {
            "trade_id": str(normalized_trade.get("id")),
            "source": str(normalized_trade.get("source", "UNKNOWN")),
            "symbol": normalized_trade.get("symbol"),
            "strategy": normalized_trade.get("strategy"),
            "side": normalized_trade.get("side"),
            "timeframe": normalized_trade.get("timeframe"),
            "session": normalized_trade.get("mode"),
            "regime": normalized_trade.get("regime"),
            # The hold span, carried through from the trade row. This
            # used to be (None, timestamp) — and `timestamp` was stamped
            # at INSERT time, i.e. the OPEN instant for every A2-lifecycle
            # trade — so the corpus's only close stamp was actually an
            # open stamp and every hold period collapsed to a point.
            # opened_at/closed_at are the real edges; timestamp stays as
            # the display/close fallback for legacy rows that have no
            # closed_at.
            "opened_at": normalized_trade.get("opened_at"),
            "closed_at": (
                normalized_trade.get("closed_at")
                or normalized_trade.get("timestamp")
            ),
            "quantity": normalized_trade.get("quantity"),
            "leverage": normalized_trade.get("leverage"),
            "entry": normalized_trade.get("entry"),
            "intended_entry": normalized_trade.get("intended_entry"),
            "entry_fill_price": normalized_trade.get("entry_fill_price"),
            "entry_slippage_bps": normalized_trade.get(
                "entry_slippage_bps"
            ),
            "stop_loss": normalized_trade.get("stop_loss"),
            "take_profit": normalized_trade.get("take_profit"),
            "exit_price": normalized_trade.get("exit_price"),
            "fees": normalized_trade.get("fees"),
            "pnl_per_unit": normalized_trade.get("pnl_per_unit"),
            "pnl": normalized_trade.get("pnl"),
            "r_multiple": normalized_trade.get("r_multiple"),
            "confidence": normalized_trade.get("confidence"),
            "result": normalized_trade.get("result"),
            # Market-state enrichment fields (joined from the entry
            # decision context; None when the context was not captured).
            "trend": None,
            "momentum": None,
            "strength": None,
            "atr": None,
            "ema20": None,
            "ema50": None,
            "macd": None,
            "risk_score": None,
            "spread": None,
            "bid_depth": None,
            "ask_depth": None,
            "context": None,
        }
        if extra:
            record.update(extra)
        return json_safe(record)

    def ingest_trade(self, record):
        """
        Persist one trade record.

        Returns "added" for new trades, "duplicate" when the trade id
        already exists (the existing file is left untouched), or
        "skipped" when the record has no trade id.
        """
        trade_id = record.get("trade_id")
        if not trade_id or str(trade_id) == "None":
            return "skipped", None

        record["trade_id"] = str(trade_id)
        path = self._record_path(record)

        if path.exists():
            return "duplicate", path

        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps(record, sort_keys=True, indent=2), encoding="utf-8"
        )

        from core.jsonl_append import append_jsonl

        append_jsonl(
            {
                "trade_id": record["trade_id"],
                "source": record["source"],
                "symbol": record.get("symbol"),
                "strategy": record.get("strategy"),
                "closed_at": record.get("closed_at"),
                "pnl": record.get("pnl"),
                "result": record.get("result"),
            },
            self.index_path,
        )
        return "added", path

    def ingest_all(self, completed_trades=None, paper_trades=None, context_list=None):
        """
        Ingest every closed trade from both trade stores.

        Paper trades are enriched with their decision-context regime and
        session. Legacy SIGNAL records (ingested before strategy/regime
        were carried through the trade path) are healed from the durable
        signal history (data/signals/signals.jsonl) so the evidence
        table is not stuck on unknown groups. Returns a summary dict:
        {"added": n, "duplicate": n, "skipped": n, "legacy_enriched": n}.
        """
        if completed_trades is None:
            from storage.database.trade_database import TradeDatabase

            completed_trades = TradeDatabase().all()

        if paper_trades is None:
            from paper_trading.storage import PaperTradeStorage

            paper_trades = PaperTradeStorage().load_latest()

        from learning.enrich_legacy import (
            build_signal_index,
            enrich_legacy_records,
            is_missing,
            legacy_extra_for,
        )

        signal_index = None

        def _signal_index():
            nonlocal signal_index
            if signal_index is None:
                from learning.enrich_legacy import load_signals

                signal_index = build_signal_index(load_signals())
            return signal_index

        summary = {"added": 0, "duplicate": 0, "skipped": 0}
        for raw in completed_trades:
            if raw.get("exit_price") is None:
                continue
            normalized = normalize_signal_trade(raw)
            extra = None
            if normalized.get("strategy") is None:
                # Legacy trade path: heal strategy/regime from the
                # durable signal history (data/signals/signals.jsonl).
                extra = legacy_extra_for(
                    _signal_index(),
                    normalized.get("symbol"),
                    normalized.get("side"),
                    normalized.get("entry"),
                    closed_at=normalized.get("timestamp"),
                )
            record = self.build_record(normalized, extra=extra or None)
            status, _ = self.ingest_trade(record)
            summary[status] += 1

        # Decision contexts carry the market regime behind each paper entry;
        # join the opening context (the one holding "decision") per trade.
        context_by_trade = {}
        if paper_trades:
            from paper_trading.storage import PaperTradeStorage

            contexts = context_list or PaperTradeStorage().load_context()
            for context in contexts:
                trade_id = context.get("trade_id")
                if trade_id and "decision" in context:
                    context_by_trade[trade_id] = context

        for raw in paper_trades:
            if str(raw.get("status", "")).upper() != "CLOSED":
                continue
            context = context_by_trade.get(raw.get("id"))
            # The opening decision context is the authoritative source
            # record; trade metadata is only a fallback.
            source = (context or {}).get("source") or (
                raw.get("metadata") or {}
            ).get("source")
            # Full market-state enrichment: regime, indicators, orderbook,
            # and the untouched context for auditability (Phase 9).
            market_state = extract_market_state(context)
            extra = {
                "source": source,
                "timeframe": raw.get("timeframe") or None,
                "session": (raw.get("metadata") or {}).get("session")
                or market_state.get("session"),
                "regime": market_state.get("regime"),
                "context_confidence": _decision_confidence(context),
            }
            if context:
                extra["context"] = context
            # Market-state fields (regime, strategy/regime healing for
            # legacy rows without a decision context; the metadata
            # session stays authoritative over the context).
            if (raw.get("metadata") or {}).get("session"):
                market_state.pop("session", None)
            extra.update(market_state)
            normalized_paper = normalize_paper_trade(raw)
            if is_missing(normalized_paper.get("strategy")):
                # Legacy paper trade (no decision context captured):
                # heal strategy/regime from the durable signal history.
                extra.update(
                    legacy_extra_for(
                        _signal_index(),
                        normalized_paper.get("symbol"),
                        normalized_paper.get("side"),
                        normalized_paper.get("entry"),
                        closed_at=normalized_paper.get("timestamp"),
                    )
                )
            record = self.build_record(
                normalized_paper,
                extra=extra,
            )
            status, _ = self.ingest_trade(record)
            summary[status] += 1

        # Heal still-unknown legacy records already on disk (older
        # ingests that predate the signal join above).
        legacy = enrich_legacy_records(self.base_dir)
        summary["legacy_enriched"] = legacy["enriched"]
        return summary

    # -------------------------------------------------
    # Query
    # -------------------------------------------------

    def load_all(self):
        """Load every stored trade record, oldest index entry first.

        Test/probe artefacts (POISON_STRATEGIES) are filtered HERE — the
        single read choke point every consumer (evidence table, ML
        frame, memory/decay scans, bayesian cells, stats) goes through.
        The 'S' row of 2026-09-27 and the SMOKE_TEST/TEST/GUI_PROOF rows
        had poisoned win-rate cells (a 100%-WR 'Pullback' group built
        purely from fixtures). Exact-match so a real strategy whose name
        merely CONTAINS one of these tokens is unaffected.
        """
        records = {}
        for entry in _load_jsonl(self.index_path):
            trade_id = entry.get("trade_id")
            if not trade_id:
                continue
            source = str(entry.get("source", "UNKNOWN")).lower()
            path = self.base_dir / "trades" / source / f"{trade_id}.json"
            if path.exists():
                records[trade_id] = json.loads(
                    path.read_text(encoding="utf-8")
                )
        return [
            record
            for record in records.values()
            if str(record.get("strategy") or "") not in POISON_STRATEGIES
        ]

    def stats(self):
        """Aggregate outcome statistics over all stored records."""
        records = self.load_all()
        wins = sum(1 for r in records if (r.get("pnl") or 0) > 0)
        losses = sum(1 for r in records if (r.get("pnl") or 0) < 0)
        total_pnl = sum(r.get("pnl") or 0 for r in records)
        return {
            "trades": len(records),
            "wins": wins,
            "losses": losses,
            "win_rate": (wins / len(records) * 100) if records else 0.0,
            "total_pnl": total_pnl,
            "expectancy": (total_pnl / len(records)) if records else 0.0,
        }

    # -------------------------------------------------
    # Maintenance
    # -------------------------------------------------

    def reindex(self):
        """Rebuild index.jsonl from the trade files on disk."""
        entries = []
        for path in sorted((self.base_dir / "trades").rglob("*.json")):
            try:
                record = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                continue
            entries.append(
                {
                    "trade_id": record.get("trade_id"),
                    "source": record.get("source"),
                    "symbol": record.get("symbol"),
                    "strategy": record.get("strategy"),
                    "closed_at": record.get("closed_at"),
                    "pnl": record.get("pnl"),
                    "result": record.get("result"),
                }
            )
        _write_jsonl(self.index_path, entries)
        return len(entries)
