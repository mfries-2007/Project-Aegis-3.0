"""WS2: audit the SQLite legacy backlog (data/aegis.db `trades` table)
against the learning pipeline.

Decides DATA_ACCRUAL_PLAN's item 3: are the ~92 SQLite rows decision-
context rows worth migrating, fixtures, or already-ingested duplicates?
"""
import sqlite3
import sys

DB = "data/aegis.db"


def main() -> None:
    conn = sqlite3.connect(DB)
    conn.row_factory = sqlite3.Row
    tables = [r[0] for r in conn.execute(
        "select name from sqlite_master where type='table'")]
    print("tables:", tables)
    if "trades" not in tables:
        print("NO trades table")
        return
    cols = [d[1] for d in conn.execute("pragma table_info(trades)")]
    print("cols:", cols)
    total = conn.execute("select count(*) from trades").fetchone()[0]
    print("trades rows:", total)
    rows = conn.execute("select * from trades limit 200").fetchall()
    strat_col = next((c for c in cols if "strat" in c.lower()), None)
    ctx_col = next((c for c in cols
                    if c.lower() in ("context", "decision", "metadata",
                                     "extra", "payload")), None)
    print("strategy col:", strat_col, "| context-ish col:", ctx_col)
    smoke = nullstrat = 0
    for row in rows:
        d = dict(row)
        s = str(d.get(strat_col)) if strat_col else ""
        if s.upper() in ("SMOKE_TEST", "TEST", "GUI_PROOF", "S"):
            smoke += 1
        if not d.get(strat_col):
            nullstrat += 1
    print(f"SMOKE/TEST rows: {smoke} | null-strategy rows: {nullstrat}")
    print("--- first 3 rows (truncated) ---")
    for row in rows[:3]:
        d = dict(row)
        print({k: (str(v)[:60]) for k, v in d.items()})


if __name__ == "__main__":
    sys.exit(main())
