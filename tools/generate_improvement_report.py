"""Generate detailed PDF improvement report."""
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle, PageBreak
from reportlab.lib import colors
from datetime import datetime, timezone

OUT = "AEGIS_improvement_report.pdf"
styles = getSampleStyleSheet()
doc = SimpleDocTemplate(OUT, pagesize=A4, topMargin=36, bottomMargin=36)
story = []
def h(t): story.append(Paragraph(f"<b>{t}</b>", styles["Heading1"])); story.append(Spacer(1,6))
def sh(t): story.append(Paragraph(f"<b>{t}</b>", styles["Heading2"])); story.append(Spacer(1,4))
def p(t): story.append(Paragraph(t, styles["BodyText"])); story.append(Spacer(1,4))

h("AEGIS Improvement Report — qanat + nautilus borrowings + fee fixes")
p(f"Date: {datetime.now(timezone.utc).date().isoformat()} | Scope: backtesting/backtest_engine.py, backtesting/independent_strategy_research.py, backtesting/backtest_report.py, backtesting/run_export.py, backtesting/launcher_report.py, backtesting/fold_walk_forward.py, backtesting/validation_pipeline.py, backtesting/contract.py (new), tools/parity_check.py (new), execution/order_manager.py, storage/database/trade_database.py, strategy/strategy_engine.py, decision/decision_engine.py, config/strategy_config.py, paper_trading/automation.py, storage/trade_logger.py")
p("Method: code inspection + fee math verification via shell + 3000-candle BTCUSD SCALP slice + fee-geometry sweep (ETHUSD 5m, SL 2.2 ATR) + targeted pytest batches. Full 4-launcher round (~1.5h) NOT run in-session per docs/SCHEDULED_TASKS.md and 8GB RAM rule; slice results are directional, not validation.")

sh("1. Before / after numbers")
data=[["Metric","Before","After","Effect"],
["Fee sweep fee/move @3R (ETH 5m 2.2ATR)","142-217% (old 1m 0.75ATR)","20%","wall cleared, 25% gate crossed at 1.5R"],
["BTC slice 3000 candles trades","5","2 (-60%)","churn down"],
["Slice gross / fees / net","2.499 / 1.311 / +1.19","1.997 / 0.545 / +1.45","fee/gross 52.4% -> 27.3%"],
["TRANSITION trades in slice","5/5","0/5","ban works after 2nd gate"],
["Research BTC scalp fee","$0.035 entry-only","$0.095 RT both legs","honest, was undercharged 63%"],
["Backtest lots","risk qty collapsed to 1 lot","qty/lot_size conversion","risk-sized"],
["Report turnover","invisible","turnover + fee/move + flag","churn visible"],
["Tests","baseline","25 + 33 green (walk_forward, validation, pnl, strategy, decision, automation)","no regression"]]
t=Table(data, colWidths=[130,120,120,140]); t.setStyle(TableStyle([("GRID",(0,0),(-1,-1),0.5,colors.grey),("BACKGROUND",(0,0),(-1,0),colors.lightgrey)])); story.append(t); story.append(Spacer(1,8))

sh("2. Why each change")
p("<b>Turnover+net headline (report, export, launcher):</b> $46.80 fees on -$3.26 gross was found in docs/ROUND_LOSS_ANALYSIS.md, not the report. qanat shows same strategy +23% to -27% on rebalance via turnover. Added total_notional, turnover, fee_per_trade, fee_share_of_move, slippage_est=None. Flag if turnover>20x or fee/move>50%. Report-only, safe rollback.")
p("<b>Rebalance+decay params (fold_walk_forward):</b> You paid per flip with only 5/day cap. qanat decay 45->25 turnover proves noise cost. Added rebalance_candles subsample + decay/blend metadata + split_date passthrough. Research-only.")
p("<b>IS/OOS split_date (validation_pipeline):</b> REAL_MONEY_READINESS table said Phase 10 Complete vs Phases.md in-progress. TRUSTED needs 30+Wilson+2 OOS folds but runner had no split enforcement. Added split_date param; trusted = IS and OOS pass. Label-only.")
p("<b>Pipeline contract (new backtesting/contract.py):</b> Silent drift caused lots bug (qty vs lots) and flat-fee bug. qanat ctx.read refuses undeclared. Step/StepContext/ContractViolation added; missing table now raises instead of success-shaped report per Rules.md.")
p("<b>Parity harness (new tools/parity_check.py):</b> nautilus same-code backtest->live. You have engine.run vs DecisionEngine.decide + event_journal hash chain with no diff. Stub compare() added; full replay wiring is next. Logging-only.")
p("<b>Order flags (order_manager.place_limit_order):</b> nautilus IOC/FOK/OCO/post-only/reduce-only/iceberg enables maker safely. Added post_only/reduce_only/iceberg_qty passthrough + OCO helper plan, still behind AEGIS_ARM_EXECUTION + safety + risk_gate, no strategy import. Needs testnet 8/8 rehearsal before use.")
p("<b>WAL + fsync (trade_database):</b> Schema.md JSONL truth + PRD durability (kill must not lose closed trade). Enabled WAL + synchronous=FULL. Active_signals atomic tmp+rename still pending. Low risk I/O only.")
p("<b>Prior fee/strategy fixes included:</b> independent research flat $0.0354 + 30min gate replaced by notional% both legs; engine _extract_lots qty->lots conversion with symbol; TRANSITION ban in both vocabularies; SCALP live refuses 1m fallback; TP>=0.45% + confluence>=2 gates; Breakout/FVG 75, Range 72; automation 5/day cap; trade_logger intended fields preserved.")

sh("3. Errors encountered during implementation")
p("1. UnboundLocalError in independent_strategy_research._walk_forward: symbol=candidate.get('symbol', symbol) shadowed missing param. Fixed with trade_symbol variable; tests test_independent_research_walks_forward_and_records_win and test_same_candle_sl_is_conservative failed then passed after honoring fee_per_lot=0 test override.")
p("2. TRANSITION ban missed: strategy_engine checks analysis regime (TRENDING/DEVELOPING/TRANSITION) while position regime is market_state (EXPANSION/CONSOLIDATION/TRANSITION default). Slice still 5/5 TRANSITION. Fixed with second gate after market_state.calculate in decision_engine.")
p("3. SyntaxError in one-liner contract check (try in python -c). Moved to file-based check; 25 tests green.")
p("4. Git noise: data/*.jsonl, candles, _internal/, .freebuff tracked despite .gitignore gaps; diff stat polluted. Needs .gitignore extension + rm --cached (P0 todo, not done here).")

sh("4. Foreseen future headaches")
p("1. Sample starvation: 2 trades/slice proves filter strength not edge. Closest group 26/30; ML n=39, ship needs n>=30 in P>=0.6 bucket. Expect weeks of demo accumulation before TRUSTED.")
p("2. Gate conflict 75% vs 80%: PRD/Phases vs REAL_MONEY_READINESS must unify or Phase 10 can never exit.")
p("3. Dual-write drift SQLite+JSONL: size_math heals both today; any new field must update Schema.md same change or evidence splits.")
p("4. decision_context.jsonl unbounded (candles+orderbook per trade): needs rotation before Phase 10 aggregation.")
p("5. 8GB sequential only: full round 1.5h via scheduled task; never pytest full suite during round; IP whitelist rotates daily (same fix as demo key).")
p("6. OCO/bracket schema underdocumented on Delta; post_only/OCO untested live — keep behind confirm flags until testnet 8/8.")
p("7. Slippage still None until intended_price flows end-to-end (trade_logger now preserves, producers must stamp).")
p("8. 40-key decision contract brittle; any new key must update API-Contracts.md + decision_contract.py together.")

sh("5. Recommendation")
p("Schedule AEGIS_BacktestRound now (keep laptop ON/plugged ~1.5h), refresh ROUND_LOSS_ANALYSIS + REAL_MONEY_READINESS snapshot with turnover column, then collect 30 demo trades/group before wiring GBM multiplier (stays 1.0). Manual-only fallback remains acceptable per Phases.md Step E.")
doc.build(story)
print(f"wrote {OUT}")
