#!/usr/bin/env python3
"""Build the example ground-truth DB.

Mirrors the shape of the real schema this tool was extracted from: an
`experiments` table of backtests the agent actually ran, and a `candidates`
table of strategies it proposed. Numbers here are illustrative.
"""
import sqlite3
from pathlib import Path

DB = Path(__file__).parent / "truth.db"

EXPERIMENTS = [
    # label,                total, win_rate, expectancy, profit_factor
    ("MR_VOL_ATR_V1",         476,   0.521,     0.324,      1.61),
    ("MR_VOL_ATR_EXIT",       478,   0.518,     0.323,      1.59),
    ("MR_CAPITULATION_V1",    422,   0.494,     0.226,      1.38),
    ("MR_ASIAN_VOL_ATR",       72,   0.556,     0.491,      1.94),
    ("MOM_BASELINE_V3",       311,   0.463,    -0.041,      0.94),
]

CANDIDATES = [
    ("MR_RSI_ATR_V1",         198,   0.535,     0.402,      2.13),
]


def main() -> None:
    if DB.exists():
        DB.unlink()
    conn = sqlite3.connect(DB)
    conn.execute(
        "CREATE TABLE experiments (label TEXT, total INT, win_rate REAL,"
        " expectancy REAL, profit_factor REAL)"
    )
    conn.execute(
        "CREATE TABLE candidates (name TEXT, total INT, win_rate REAL,"
        " expectancy REAL, profit_factor REAL)"
    )
    conn.executemany("INSERT INTO experiments VALUES (?,?,?,?,?)", EXPERIMENTS)
    conn.executemany("INSERT INTO candidates VALUES (?,?,?,?,?)", CANDIDATES)
    conn.commit()
    conn.close()
    print(f"wrote {DB} — {len(EXPERIMENTS)} experiments, "
          f"{len(CANDIDATES)} candidates")


if __name__ == "__main__":
    main()
