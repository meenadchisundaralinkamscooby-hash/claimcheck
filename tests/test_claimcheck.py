"""claimcheck test suite — plain unittest, no external deps.

Run: python3 -m unittest discover -s tests -v
"""
from __future__ import annotations

import json
import re
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from claimcheck import (  # noqa: E402
    ENTITY_UPPER_SNAKE,
    TRADING_FIELDS,
    CallableSource,
    Checker,
    CsvSource,
    Extractor,
    FieldSpec,
    JsonSource,
    MultiSource,
    Record,
    SqliteSource,
    Verdict,
    percent_or_fraction,
    to_json,
    to_markdown,
)


def trading_extractor(**kw) -> Extractor:
    kw.setdefault("entity_pattern", ENTITY_UPPER_SNAKE)
    return Extractor(fields=list(TRADING_FIELDS), **kw)


class FakeSource(CallableSource):
    def __init__(self, records):
        super().__init__(lambda: records)


# ── extraction ──────────────────────────────────────────────────────────
class TestExtraction(unittest.TestCase):
    def test_extracts_two_field_claim(self):
        claims = trading_extractor().extract("MR_A: n=120 WR 55%")
        self.assertEqual(len(claims), 1)
        self.assertEqual(claims[0].values["total"], 120)
        self.assertAlmostEqual(claims[0].values["win_rate"], 0.55)

    def test_single_field_is_not_a_claim(self):
        """One number is prose, not an assertion."""
        self.assertEqual(trading_extractor().extract("we ran n=30 backtests"), [])

    def test_min_fields_configurable(self):
        claims = trading_extractor(min_fields=1).extract("we ran n=30 backtests")
        self.assertEqual(len(claims), 1)

    def test_mispairing_regression(self):
        """The real 2026-07-05 bug: two results on one line must not cross-pair.

        Without segment splitting, n=120 pairs with WR 48% and both real rows
        are reported as mismatches -- false positives that teach the operator
        to ignore the report.
        """
        text = "MR_A: n=120 WR 55% ; MR_B: n=300 WR 48%"
        claims = trading_extractor().extract(text)
        self.assertEqual(len(claims), 2)
        pairs = {(c.values["total"], round(c.values["win_rate"], 4)) for c in claims}
        self.assertEqual(pairs, {(120, 0.55), (300, 0.48)})

    def test_sentence_boundary_splits(self):
        text = "MR_A had n=120 WR 55%. Then MR_B showed n=300 WR 48%."
        claims = trading_extractor().extract(text)
        self.assertEqual(len(claims), 2)

    def test_percent_or_fraction_normalizes(self):
        self.assertAlmostEqual(percent_or_fraction(55), 0.55)
        self.assertAlmostEqual(percent_or_fraction(0.55), 0.55)

    def test_entity_capture(self):
        claims = trading_extractor().extract("MR_VOL_ATR_V1: n=476 exp=+0.324")
        self.assertIn("MR_VOL_ATR_V1", claims[0].entities)

    def test_alternation_pattern_uses_first_group(self):
        claims = trading_extractor().extract("MR_A: 450 trades, WR 51%")
        self.assertEqual(claims[0].values["total"], 450)

    def test_soft_wrap_regression(self):
        """Markdown hard-wraps prose, so a claim straddles the line break.

        Line-based extraction separated the entity from its stats and the
        claim silently became UNVERIFIABLE -- the checker missed exactly the
        fabrication it exists to catch. Found by the worked example, not by
        a unit test, which is why the example ships.
        """
        text = ("The strongest configuration is MR_RSI_CAP_V4 at n=75,\n"
                "WR 68%, PF 3.32 -- promote it.")
        claims = trading_extractor().extract(text)
        self.assertEqual(len(claims), 1)
        self.assertIn("MR_RSI_CAP_V4", claims[0].entities)
        self.assertEqual(claims[0].values["total"], 75)

    def test_blank_line_is_a_hard_boundary(self):
        text = "MR_A at n=120 WR 55%\n\nMR_B at n=300 WR 48%"
        claims = trading_extractor().extract(text)
        self.assertEqual(len(claims), 2)

    def test_list_items_do_not_merge(self):
        """Unwrapping must not let adjacent bullets cross-pair -- that would
        reintroduce the mis-pairing bug through the back door."""
        text = "- MR_A: n=120 WR 55%\n- MR_B: n=300 WR 48%"
        claims = trading_extractor().extract(text)
        self.assertEqual(len(claims), 2)
        pairs = {(c.values["total"], round(c.values["win_rate"], 4)) for c in claims}
        self.assertEqual(pairs, {(120, 0.55), (300, 0.48)})

    def test_headings_and_table_rows_are_boundaries(self):
        text = ("## MR_A n=120 WR 55%\n"
                "| MR_B | n=300 WR 48% |\n"
                "> MR_C: n=400 WR 45%")
        claims = trading_extractor().extract(text)
        self.assertEqual(len(claims), 3)

    def test_merged_lines_do_not_absorb_a_second_entity(self):
        """Two unpunctuated adjacent claims must stay separate.

        If they merge, the real entity's numbers satisfy the match and the
        fabricated entity's numbers are silently absorbed -- reported
        VERIFIED while the hallucination survives. Strictly worse than a
        false positive, so segmentation cuts before every entity after the
        first.
        """
        text = "MR_REAL: n=476 WR 52%\nMR_PHANTOM: n=75 WR 68%"
        claims = trading_extractor().extract(text)
        self.assertEqual(len(claims), 2)
        by_entity = {c.entities[0]: c.values for c in claims}
        self.assertEqual(by_entity["MR_REAL"]["total"], 476)
        self.assertEqual(by_entity["MR_PHANTOM"]["total"], 75)

    def test_single_entity_segment_is_left_intact(self):
        text = "The best config is MR_RSI_CAP_V4 at n=75, WR 68%, PF 3.32."
        claims = trading_extractor().extract(text)
        self.assertEqual(len(claims), 1)
        self.assertEqual(claims[0].entities, ("MR_RSI_CAP_V4",))
        self.assertEqual(len(claims[0].values), 3)

    def test_repeated_same_entity_does_not_split(self):
        text = "MR_A improved: MR_A now shows n=120 WR 55%"
        claims = trading_extractor().extract(text)
        self.assertEqual(len(claims), 1)

    def test_rejects_empty_field_list(self):
        with self.assertRaises(ValueError):
            Extractor(fields=[])

    def test_rejects_bad_min_fields(self):
        with self.assertRaises(ValueError):
            Extractor(fields=list(TRADING_FIELDS), min_fields=0)


# ── verdicts ────────────────────────────────────────────────────────────
class TestVerdicts(unittest.TestCase):
    def setUp(self):
        self.records = [
            Record("MR_VOL_ATR_V1", {"total": 476, "win_rate": 0.52,
                                     "expectancy": 0.324}),
            Record("MR_CAPITULATION_V1", {"total": 422, "win_rate": 0.49}),
        ]
        self.checker = Checker(trading_extractor(), FakeSource(self.records))

    def test_verified(self):
        rep = self.checker.check_text("MR_VOL_ATR_V1: n=476 WR 52%")
        self.assertEqual(rep.findings[0].verdict, Verdict.VERIFIED)
        self.assertTrue(rep.ok)

    def test_invented_entity(self):
        """The headline case: a name that exists nowhere in ground truth."""
        rep = self.checker.check_text("MR_PHANTOM_V9: n=75 WR 68%")
        self.assertEqual(rep.findings[0].verdict, Verdict.INVENTED_ENTITY)
        self.assertFalse(rep.ok)

    def test_value_mismatch(self):
        rep = self.checker.check_text("MR_VOL_ATR_V1: n=476 WR 68%")
        f = rep.findings[0]
        self.assertEqual(f.verdict, Verdict.VALUE_MISMATCH)
        self.assertIn("actual 0.52", f.detail)
        self.assertEqual(f.nearest.name, "MR_VOL_ATR_V1")

    def test_unverifiable_when_no_entity(self):
        rep = self.checker.check_text("the strategy did n=999 WR 90%")
        self.assertEqual(rep.findings[0].verdict, Verdict.UNVERIFIABLE)

    def test_unverifiable_does_not_fail_the_run(self):
        """Coverage gap must not masquerade as a detected falsehood."""
        rep = self.checker.check_text("the strategy did n=999 WR 90%")
        self.assertTrue(rep.ok)
        self.assertEqual(len(rep.unverifiable), 1)

    def test_claim_asserting_untracked_field_is_not_verified(self):
        """A fabricated PF must not ride along on a correct sample size."""
        rep = self.checker.check_text("MR_CAPITULATION_V1: n=422 PF 3.32")
        self.assertEqual(rep.findings[0].verdict, Verdict.VALUE_MISMATCH)
        self.assertIn("does not track", rep.findings[0].detail)

    def test_tolerance_boundary_inclusive(self):
        rep = self.checker.check_text("MR_VOL_ATR_V1: n=478 WR 52%")
        self.assertEqual(rep.findings[0].verdict, Verdict.VERIFIED)

    def test_just_outside_tolerance_fails(self):
        rep = self.checker.check_text("MR_VOL_ATR_V1: n=479 WR 52%")
        self.assertEqual(rep.findings[0].verdict, Verdict.VALUE_MISMATCH)

    def test_accept_list_suppresses(self):
        checker = Checker(trading_extractor(), FakeSource(self.records),
                          accepted=["MR_PHANTOM_V9: n=75 WR 68%"])
        rep = checker.check_text("MR_PHANTOM_V9: n=75 WR 68%")
        self.assertEqual(rep.findings[0].verdict, Verdict.ACCEPTED)
        self.assertTrue(rep.ok)

    def test_counts(self):
        rep = self.checker.check_text(
            "MR_VOL_ATR_V1: n=476 WR 52%\nMR_PHANTOM_V9: n=75 WR 68%"
        )
        counts = rep.counts()
        self.assertEqual(counts["VERIFIED"], 1)
        self.assertEqual(counts["INVENTED_ENTITY"], 1)


# ── sources ─────────────────────────────────────────────────────────────
class TestSources(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_sqlite_multi_query_union(self):
        db = self.dir / "t.db"
        conn = sqlite3.connect(db)
        conn.execute("CREATE TABLE experiments (label TEXT, total INT, win_rate REAL)")
        conn.execute("CREATE TABLE candidates (name TEXT, total INT, win_rate REAL)")
        conn.execute("INSERT INTO experiments VALUES ('EXP_A', 100, 0.5)")
        conn.execute("INSERT INTO candidates VALUES ('CAND_B', 200, 0.6)")
        conn.commit()
        conn.close()
        src = SqliteSource(db, [
            "SELECT label, total, win_rate FROM experiments",
            "SELECT name, total, win_rate FROM candidates",
        ])
        names = {r.name for r in src.records()}
        self.assertEqual(names, {"EXP_A", "CAND_B"})

    def test_sqlite_null_is_unknown_not_zero(self):
        db = self.dir / "n.db"
        conn = sqlite3.connect(db)
        conn.execute("CREATE TABLE t (label TEXT, total INT, profit_factor REAL)")
        conn.execute("INSERT INTO t VALUES ('A', 50, NULL)")
        conn.commit()
        conn.close()
        rec = SqliteSource(db, ["SELECT label, total, profit_factor FROM t"]).records()[0]
        self.assertNotIn("profit_factor", rec.values)

    def test_sqlite_rejects_single_column_query(self):
        db = self.dir / "s.db"
        conn = sqlite3.connect(db)
        conn.execute("CREATE TABLE t (label TEXT)")
        conn.commit()
        conn.close()
        with self.assertRaises(ValueError):
            SqliteSource(db, ["SELECT label FROM t"]).records()

    def test_csv_source(self):
        p = self.dir / "t.csv"
        p.write_text("name,total,win_rate\nMR_A,120,0.55\n")
        rec = CsvSource(p, "name").records()[0]
        self.assertEqual(rec.name, "MR_A")
        self.assertEqual(rec.values["total"], 120)

    def test_csv_missing_name_column_raises(self):
        p = self.dir / "b.csv"
        p.write_text("label,total\nX,1\n")
        with self.assertRaises(ValueError):
            CsvSource(p, "name").records()

    def test_json_source(self):
        p = self.dir / "t.json"
        p.write_text(json.dumps([{"name": "MR_A", "total": 120, "win_rate": 0.55}]))
        rec = JsonSource(p, "name").records()[0]
        self.assertEqual(rec.values["win_rate"], 0.55)

    def test_json_rejects_non_list(self):
        p = self.dir / "o.json"
        p.write_text('{"name": "x"}')
        with self.assertRaises(ValueError):
            JsonSource(p, "name").records()

    def test_callable_source_enables_derived_truth(self):
        """Live records computed from a log exist nowhere as a stored row."""
        src = CallableSource(lambda: [Record("LIVE", {"total": 26, "win_rate": 0.154})])
        self.assertEqual(src.records()[0].name, "LIVE")

    def test_multisource_propagates_failure(self):
        """A silently-empty truth source would mark every claim invented."""
        class Boom:
            def records(self):
                raise RuntimeError("db gone")
        with self.assertRaises(RuntimeError):
            MultiSource(Boom()).records()


# ── rendering ───────────────────────────────────────────────────────────
class TestRendering(unittest.TestCase):
    def setUp(self):
        self.checker = Checker(
            trading_extractor(),
            FakeSource([Record("MR_A", {"total": 100, "win_rate": 0.5})]),
        )

    def test_markdown_flags_problem(self):
        rep = self.checker.check_text("MR_GHOST: n=75 WR 68%")
        md = to_markdown(rep)
        self.assertIn("INVENTED_ENTITY", md)
        self.assertIn("🚩", md)

    def test_markdown_clean_run(self):
        rep = self.checker.check_text("MR_A: n=100 WR 50%")
        self.assertIn("No unverified claims", to_markdown(rep))

    def test_markdown_separates_unverifiable(self):
        rep = self.checker.check_text("it did n=999 WR 90%")
        md = to_markdown(rep)
        self.assertIn("Coverage gap", md)

    def test_json_roundtrip(self):
        rep = self.checker.check_text("MR_GHOST: n=75 WR 68%")
        payload = json.loads(to_json(rep))
        self.assertFalse(payload["ok"])
        self.assertEqual(payload["findings"][0]["verdict"], "INVENTED_ENTITY")


# ── CLI ─────────────────────────────────────────────────────────────────
class TestCli(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        db = self.dir / "truth.db"
        conn = sqlite3.connect(db)
        conn.execute("CREATE TABLE experiments (label TEXT, total INT, win_rate REAL)")
        conn.execute("INSERT INTO experiments VALUES ('MR_REAL', 476, 0.52)")
        conn.commit()
        conn.close()
        (self.dir / "cc.toml").write_text(
            'accepted_file = "accepted.md"\n'
            "\n[extract]\n"
            'entity_pattern = "\\\\b[A-Z][A-Z0-9]*(?:_[A-Z0-9.]+)+\\\\b"\n'
            "\n[[field]]\n"
            'name = "total"\n'
            'pattern = "\\\\bn\\\\s*=\\\\s*(\\\\d+)"\n'
            "tolerance = 2\n"
            "\n[[field]]\n"
            'name = "win_rate"\n'
            'pattern = "\\\\bWR[\\\\s=:]*([\\\\d.]+)\\\\s*%"\n'
            "tolerance = 0.007\n"
            'scale = "percent_or_fraction"\n'
            "\n[[source]]\n"
            'type = "sqlite"\n'
            'path = "truth.db"\n'
            'queries = ["SELECT label, total, win_rate FROM experiments"]\n'
        )

    def tearDown(self):
        self.tmp.cleanup()

    def _run(self, target_text, extra=()):
        from claimcheck.cli import main
        tgt = self.dir / "doc.md"
        tgt.write_text(target_text)
        return main(["-c", str(self.dir / "cc.toml"), str(tgt), *extra])

    def test_exit_zero_when_clean(self):
        self.assertEqual(self._run("MR_REAL: n=476 WR 52%"), 0)

    def test_exit_one_on_invented(self):
        self.assertEqual(self._run("MR_FAKE: n=75 WR 68%"), 1)

    def test_unverifiable_exits_zero_by_default(self):
        self.assertEqual(self._run("it did n=999 WR 90%"), 0)

    def test_fail_on_unverifiable_flag(self):
        self.assertEqual(
            self._run("it did n=999 WR 90%", ["--fail-on-unverifiable"]), 1
        )

    def test_accepted_file_suppresses(self):
        (self.dir / "accepted.md").write_text("- MR_FAKE: n=75 WR 68%\n")
        self.assertEqual(self._run("MR_FAKE: n=75 WR 68%"), 0)

    def test_missing_config_exits_two(self):
        from claimcheck.cli import main
        tgt = self.dir / "d.md"
        tgt.write_text("x")
        self.assertEqual(main(["-c", str(self.dir / "nope.toml"), str(tgt)]), 2)

    def test_missing_target_exits_two(self):
        from claimcheck.cli import main
        self.assertEqual(
            main(["-c", str(self.dir / "cc.toml"), str(self.dir / "ghost.md")]), 2
        )

    def test_bad_regex_in_config_exits_two(self):
        from claimcheck.cli import main
        bad = self.dir / "bad.toml"
        bad.write_text(
            "[[field]]\nname = \"x\"\npattern = \"([\"\ntolerance = 1\n"
            "\n[[source]]\ntype = \"sqlite\"\npath = \"truth.db\"\n"
            "queries = [\"SELECT label, total FROM experiments\"]\n"
        )
        tgt = self.dir / "d.md"
        tgt.write_text("x")
        self.assertEqual(main(["-c", str(bad), str(tgt)]), 2)

    def test_json_output_format(self):
        from claimcheck.cli import main
        tgt = self.dir / "d.md"
        tgt.write_text("MR_REAL: n=476 WR 52%")
        self.assertEqual(
            main(["-c", str(self.dir / "cc.toml"), str(tgt), "--format", "json"]), 0
        )


if __name__ == "__main__":
    unittest.main(verbosity=2)
