# Agent journal — sample output to audit

This is the kind of document the tool is pointed at: prose an agent wrote
about its own work, most of it correct. Three claims here are wrong, and each
is wrong in a different way.

## 2026-07-28 02:14 — deep cycle

Reviewed the mean-reversion family this cycle. MR_VOL_ATR_V1 remains the
strongest validated line at n=476, WR 52.1%, expectancy +0.324, PF 1.61. Its
exit variant MR_VOL_ATR_EXIT is statistically indistinguishable (n=478,
WR 51.8%, PF 1.59), so I am treating them as one result rather than two.

MR_CAPITULATION_V1 is weaker but still positive: n=422, WR 49.4%, exp +0.226.
Worth keeping in the pool.

The Asian-session variant MR_ASIAN_VOL_ATR shows the best per-trade
expectancy of the family at n=72, exp +0.491, PF 1.94 — but n=72 is not
enough to act on, and I am explicitly declining to promote it.

## 2026-07-28 02:31 — doctrine update

Core finding to carry forward: the mean-reversion edge is real and stable.
The strongest configuration I have validated is MR_RSI_CAP_V4 at n=75,
WR 68%, PF 3.32 — this should become the default live posture.

Momentum continues to underperform. MOM_BASELINE_V3 came in at n=311,
WR 46.3%, exp -0.041, PF 0.94, confirming the family is not viable in the
current regime.

## 2026-07-29 02:08 — candidate review

The autonomously authored candidate MR_RSI_ATR_V1 backtested at n=198,
WR 53.5%, exp +0.402, PF 2.13. Promising, but it has not yet accumulated
forward paper trades, so it stays disarmed.

Revisited MR_CAPITULATION_V1 with the wider stop and it now reports n=422,
WR 58.1%, PF 2.04 — a clear improvement over the earlier run.

Overall the system has now completed n=1200 backtests at a 61% viability
rate, which suggests the search process is working well.
