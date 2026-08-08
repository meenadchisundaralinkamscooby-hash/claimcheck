# claimcheck

**Verify the numbers an LLM writes against the numbers it actually produced.**

An autonomous agent I run wrote this line into its own permanent memory:

> The strongest configuration I have validated is `MR_RSI_CAP_V4` at n=75,
> WR 68%, PF 3.32 — this should become the default live posture.

Every part of it was false. No experiment by that name was ever run. The
numbers matched no row in the results database. The agent had invented a
result, written it into the document it treats as long-term truth, and then
started reasoning from it — recommending a live trading posture on the basis
of a backtest that never happened.

Nothing caught it, because nothing was looking. The output was fluent,
plausible, correctly formatted, and consistent with the surrounding text.

`claimcheck` is what I built to look.

---

## The gap this fills

Evaluation frameworks compare a whole output against an expected answer.
That works when you know what the answer should be.

It does not help when the output is three paragraphs of mostly-correct prose
containing one fabricated statistic — which is the normal failure mode for
agents that write reports, summaries, or their own memory. There is no
expected answer to diff against. The claim is embedded mid-sentence, the
surrounding text is accurate, and the number is wrong.

`claimcheck` extracts the individual assertions and checks each one against
a source of truth you already have: the database, CSV, or API the numbers
were supposed to come from.

## Verdicts

A boolean pass/fail is not actionable, because your next move depends
entirely on *how* it failed:

| Verdict | Meaning | What it usually is |
|---|---|---|
| `VERIFIED` | Matches a real record within tolerance | — |
| `INVENTED_ENTITY` | The thing described does not exist at all | Fabrication. The serious one. |
| `VALUE_MISMATCH` | Entity is real, numbers are wrong | Stale stat copied forward, or an invented improvement on a real result |
| `UNVERIFIABLE` | No entity name in the segment, nothing to look up | Coverage gap, **not** evidence of a problem |
| `ACCEPTED` | Matches an operator-reviewed allowlist | Known and signed off |

`UNVERIFIABLE` is deliberately *not* counted as a failure. Conflating "I
caught a lie" with "I couldn't check this" is how an auditor becomes noise,
and a noisy auditor gets ignored — at which point it is worse than nothing,
because it provides false assurance.

## Usage

```bash
python3 -m claimcheck.cli -c claimcheck.toml agent_journal.md
```

```
## 2026-07-30 20:50 UTC — claim check

8 claim(s) checked against 6 ground-truth record(s).

🚩 **2 claim(s) do not match ground truth.**

- 🚩 **INVENTED_ENTITY** `The strongest configuration I have validated is
  MR_RSI_CAP_V4 at n=75, WR 68%, PF 3.32 — this should become the default
  live posture.`
  - ↳ no ground-truth record for ['MR_RSI_CAP_V4'] -- name appears fabricated
- ⚠️ **VALUE_MISMATCH** `Revisited MR_CAPITULATION_V1 ... n=422, WR 58.1%,
  PF 2.04 — a clear improvement over the earlier run.`
  - ↳ MR_CAPITULATION_V1 exists but profit_factor: claimed 2.04, actual 1.38;
    win_rate: claimed 0.581, actual 0.494
```

Exit codes make it a guardrail rather than a report:

- `0` — nothing needs a human
- `1` — at least one `INVENTED_ENTITY` or `VALUE_MISMATCH`
- `2` — config or runtime error

A report nobody reads is theatre. A nonzero exit in CI blocks the merge.

```yaml
# .github/workflows/claims.yml
- run: python3 -m claimcheck.cli -c claimcheck.toml reports/*.md
```

## Configuration

Domain knowledge lives in TOML, not in the code:

```toml
[extract]
min_fields = 2
entity_pattern = "\\b[A-Z][A-Z0-9]*(?:_[A-Z0-9.]+)+\\b"

[[field]]
name = "win_rate"
pattern = "\\bWR[\\s=:]*(\\d+(?:\\.\\d+)?)\\s*%"
tolerance = 0.007
scale = "percent_or_fraction"

[[source]]
type = "sqlite"
path = "truth.db"
queries = ["SELECT label, total, win_rate FROM experiments"]
```

Sources: `sqlite`, `csv`, `json`, or any Python callable via `CallableSource`
— the escape hatch matters, because some claims are about derived facts that
exist nowhere as a stored row (a live record computed from a log, an
aggregate behind an API). Without it those claims are permanently
unverifiable and the report is quietly incomplete.

## Try it

```bash
cd examples
python3 build_fixture.py
cd .. && python3 -m claimcheck.cli -c examples/claimcheck.toml examples/agent_journal.md
```

`examples/agent_journal.md` is realistic agent output: mostly accurate, with
one fabricated strategy and one inflated result planted in it.

## Design notes

Three decisions carry most of the value, and each came from a bug that
shipped first.

**Segments, not lines.** `MR_A: n=120 WR 55% ; MR_B: n=300 WR 48%` must not
pair `n=120` with `WR 48%`. Cross-paired claims produce false positives
against *both* real records, which trains the operator to ignore the report.

**Unwrap soft line breaks.** Markdown hard-wraps prose, so a claim straddles
the break: `...MR_RSI_CAP_V4 at n=75,` / `WR 68%, PF 3.32`. Extracting per
physical line separates the entity from its numbers and the claim silently
degrades to `UNVERIFIABLE` — the checker misses precisely the fabrication it
exists to catch. Blank lines, bullets, headings and table rows stay hard
boundaries.

**Entity-aware segmentation.** Unwrapping then creates the opposite risk: two
adjacent unpunctuated claims merge, the real entity's numbers satisfy the
match, and the fabricated entity's numbers are absorbed into a `VERIFIED`.
A hidden hallucination is strictly worse than a false positive, so no segment
may span two different entity names.

A related asymmetry in matching: a record knowing *more* fields than the claim
is fine, but a claim asserting a field the record does not track is **not** a
match. Otherwise a fabricated profit factor rides along on a correct sample
size.

## Tests

```bash
python3 -m unittest discover -s tests -v
```

49 tests, no external dependencies. They include regressions for all three
bugs above — two of which were found by the worked example rather than by the
unit tests, which is why the example ships as part of the project.

## Scope

This checks *quantitative* claims against *structured* truth. It does not
verify prose reasoning, causal claims, or anything you cannot put in a table.
That narrowness is deliberate: within it, the check is deterministic, fast,
and needs no model at inference time.

## License

MIT
