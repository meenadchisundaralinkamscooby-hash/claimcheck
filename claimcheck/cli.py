"""CLI — run a check from a config file, exit nonzero on problems.

The exit code is the point. A report nobody reads is theatre; a nonzero exit
in CI blocks the merge. Same tool, two very different amounts of leverage.

  0  no problems (verified, accepted, and unverifiable claims only)
  1  at least one INVENTED_ENTITY or VALUE_MISMATCH
  2  configuration or runtime error

Config is TOML (stdlib tomllib on 3.11+). See examples/ for a worked config.
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

from .check import Checker
from .extract import Extractor, FieldSpec, percent_or_fraction
from .report import to_json, to_markdown
from .sources import CsvSource, JsonSource, MultiSource, SqliteSource

try:  # pragma: no cover - version-dependent
    import tomllib
except ModuleNotFoundError:  # pragma: no cover
    tomllib = None

SCALES = {"percent_or_fraction": percent_or_fraction}


class ConfigError(Exception):
    pass


def _build_extractor(cfg: dict) -> Extractor:
    fields_cfg = cfg.get("field")
    if not fields_cfg:
        raise ConfigError("config needs at least one [[field]] table")
    fields = []
    for entry in fields_cfg:
        for required in ("name", "pattern", "tolerance"):
            if required not in entry:
                raise ConfigError(f"[[field]] missing {required!r}: {entry}")
        scale_name = entry.get("scale")
        if scale_name is not None and scale_name not in SCALES:
            raise ConfigError(
                f"unknown scale {scale_name!r} (available: {sorted(SCALES)})"
            )
        try:
            pattern = re.compile(entry["pattern"], re.I)
        except re.error as exc:
            raise ConfigError(
                f"field {entry['name']!r} has an invalid regex: {exc}"
            ) from exc
        fields.append(
            FieldSpec(
                name=entry["name"],
                pattern=pattern,
                tolerance=float(entry["tolerance"]),
                scale=SCALES.get(scale_name) if scale_name else None,
            )
        )

    extract_cfg = cfg.get("extract", {})
    kwargs: dict = {"fields": fields,
                    "min_fields": int(extract_cfg.get("min_fields", 2))}
    if "split_pattern" in extract_cfg:
        kwargs["split_pattern"] = extract_cfg["split_pattern"]
    if "entity_pattern" in extract_cfg:
        try:
            kwargs["entity_pattern"] = re.compile(extract_cfg["entity_pattern"])
        except re.error as exc:
            raise ConfigError(f"invalid entity_pattern: {exc}") from exc
    return Extractor(**kwargs)


def _build_source(cfg: dict, base: Path):
    sources_cfg = cfg.get("source")
    if not sources_cfg:
        raise ConfigError("config needs at least one [[source]] table")
    built = []
    for entry in sources_cfg:
        kind = entry.get("type")
        raw_path = entry.get("path")
        if not raw_path:
            raise ConfigError(f"[[source]] missing path: {entry}")
        path = Path(raw_path)
        if not path.is_absolute():
            path = (base / path).resolve()
        if not path.exists():
            raise ConfigError(f"source path does not exist: {path}")
        if kind == "sqlite":
            queries = entry.get("queries")
            if not queries:
                raise ConfigError("sqlite source needs a queries list")
            built.append(SqliteSource(path, queries))
        elif kind == "csv":
            built.append(CsvSource(path, entry.get("name_column", "name")))
        elif kind == "json":
            built.append(JsonSource(path, entry.get("name_key", "name")))
        else:
            raise ConfigError(
                f"unknown source type {kind!r} (use sqlite, csv, or json)"
            )
    return MultiSource(*built)


def _load_accepted(cfg: dict, base: Path) -> list[str]:
    rel = cfg.get("accepted_file")
    if not rel:
        return []
    path = Path(rel)
    if not path.is_absolute():
        path = (base / path).resolve()
    if not path.exists():
        return []
    out = []
    for line in path.read_text().splitlines():
        line = line.strip()
        if line.startswith("-"):
            out.append(line.lstrip("- ").strip(" `"))
    return [x for x in out if x]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="claimcheck",
        description="Verify quantitative claims in prose against ground truth.",
    )
    parser.add_argument("-c", "--config", required=True, help="TOML config file")
    parser.add_argument("targets", nargs="+",
                        help="text/markdown files whose claims to check")
    parser.add_argument("--format", choices=("markdown", "json"),
                        default="markdown")
    parser.add_argument("-o", "--output",
                        help="append report here instead of stdout")
    parser.add_argument("--fail-on-unverifiable", action="store_true",
                        help="also exit 1 when claims cannot be checked at all")
    args = parser.parse_args(argv)

    if tomllib is None:
        print("claimcheck: needs Python 3.11+ for tomllib", file=sys.stderr)
        return 2

    cfg_path = Path(args.config).resolve()
    try:
        cfg = tomllib.loads(cfg_path.read_text())
    except FileNotFoundError:
        print(f"claimcheck: no such config: {cfg_path}", file=sys.stderr)
        return 2
    except tomllib.TOMLDecodeError as exc:
        print(f"claimcheck: bad TOML in {cfg_path}: {exc}", file=sys.stderr)
        return 2

    base = cfg_path.parent
    try:
        extractor = _build_extractor(cfg)
        source = _build_source(cfg, base)
        accepted = _load_accepted(cfg, base)
    except ConfigError as exc:
        print(f"claimcheck: {exc}", file=sys.stderr)
        return 2

    checker = Checker(extractor, source, accepted)
    claims = []
    for target in args.targets:
        path = Path(target)
        if not path.exists():
            print(f"claimcheck: no such target: {path}", file=sys.stderr)
            return 2
        claims.extend(extractor.extract(path.read_text(), source=path.name))

    try:
        report = checker.check_claims(claims)
    except Exception as exc:  # truth source failures must be loud
        print(f"claimcheck: ground-truth source failed: {exc}", file=sys.stderr)
        return 2

    rendered = (to_json(report) if args.format == "json"
                else to_markdown(report, title=f"claim check ({cfg_path.stem})"))
    if args.output:
        with open(args.output, "a") as fh:
            fh.write(rendered + "\n")
        print(f"claimcheck: {len(report.problems)} problem(s), "
              f"{len(report.findings)} claim(s) -> {args.output}")
    else:
        print(rendered)

    if report.problems:
        return 1
    if args.fail_on_unverifiable and report.unverifiable:
        return 1
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
