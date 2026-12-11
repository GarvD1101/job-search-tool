#!/usr/bin/env python3
"""What-if simulation tool for rule-based fresher job filtering.

This script is strictly READ-ONLY. It never writes to the database.
It evaluates raw job posts under the current filter configuration and
an override configuration, reporting decision differences and changed titles.
"""

from __future__ import annotations

import argparse
import copy
import json
import logging
import re
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

from pipeline.filters import FilterRuleEngine, load_filters_config
from pipeline.normalize import normalize_post
from pipeline.sources.base import RawPost
from pipeline.store import get_db_url, load_raw_posts

logger = logging.getLogger(__name__)

FORBIDDEN_WRITE_KEYWORDS = re.compile(
    r"\b(INSERT|UPDATE|DELETE|DROP|ALTER|TRUNCATE|CREATE|REPLACE|GRANT|REVOKE)\b",
    re.IGNORECASE,
)


def assert_read_only(query_or_command: str) -> None:
    """Enforce read-only constraint on any SQL command.

    Raises PermissionError if any write keyword is detected.
    """
    cleaned = query_or_command.strip()
    match = FORBIDDEN_WRITE_KEYWORDS.search(cleaned)
    if match:
        raise PermissionError(
            f"Write operation '{match.group(0).upper()}' is forbidden in what-if filter analysis."
        )


def apply_config_override(config: dict[str, Any], set_expressions: list[str]) -> dict[str, Any]:
    """Apply key=value overrides to a filter configuration dictionary."""
    new_config = copy.deepcopy(config)

    for expr in set_expressions:
        if "=" not in expr:
            raise ValueError(f"Invalid override expression '{expr}'. Must be key=value.")
        key_path, val_str = expr.split("=", 1)
        key_path = key_path.strip()
        val_str = val_str.strip()

        # Parse scalar value
        val: Any
        if val_str.lower() == "true":
            val = True
        elif val_str.lower() == "false":
            val = False
        else:
            try:
                val = int(val_str)
            except ValueError:
                try:
                    val = float(val_str)
                except ValueError:
                    val = val_str

        # Alias mappings for convenience
        if key_path in ("recency_days", "max_age_days"):
            new_config.setdefault("recency", {})["max_age_days"] = val
            continue
        if key_path in ("max_acceptable_years", "experience_years"):
            hr_exp = new_config.setdefault("hard_rejects", {}).setdefault("experience", {})
            hr_exp["max_acceptable_years"] = val
            continue

        # Dotted path traversal
        keys = key_path.split(".")
        target = new_config
        for k in keys[:-1]:
            if k not in target or not isinstance(target[k], dict):
                target[k] = {}
            target = target[k]
        target[keys[-1]] = val

    return new_config


def load_fixture_posts(fixture_path: Path) -> list[RawPost]:
    """Load raw posts from a local JSON fixture file."""
    if not fixture_path.exists():
        raise FileNotFoundError(f"Fixture file not found: {fixture_path}")

    with open(fixture_path, "r", encoding="utf-8") as f:
        data = json.load(f)

    posts: list[RawPost] = []
    if isinstance(data, list):
        for item in data:
            posts.append(
                RawPost(
                    source=item.get("source", "fixture"),
                    source_id=str(item.get("source_id", "")),
                    fetched_at=item.get("fetched_at"),
                    payload=item.get("payload", item),
                )
            )
    elif isinstance(data, dict):
        # Handle structured fixtures like synthetic_fixtures.json
        for source_name, src_data in data.items():
            if isinstance(src_data, dict) and "jobs" in src_data:
                for job_item in src_data["jobs"]:
                    posts.append(
                        RawPost(
                            source=source_name,
                            source_id=str(job_item.get("id", "")),
                            payload=job_item,
                        )
                    )
            elif isinstance(src_data, list):
                for job_item in src_data:
                    posts.append(
                        RawPost(
                            source=source_name,
                            source_id=str(job_item.get("id", "")),
                            payload=job_item,
                        )
                    )
    return posts


def fetch_raw_posts(fixture_path: str | None = None) -> list[RawPost]:
    """Retrieve raw posts with strict read-only guarantee.

    If fixture_path is provided or the database is inaccessible, falls back
    to local fixtures.
    """
    if fixture_path:
        return load_fixture_posts(Path(fixture_path))

    db_url = get_db_url()
    if db_url:
        try:
            # Query strictly SELECT
            query = (
                "SELECT source, source_id, fetched_at, payload "
                "FROM raw_posts ORDER BY fetched_at ASC;"
            )
            assert_read_only(query)
            posts = load_raw_posts(db_url=db_url)
            if posts:
                return posts
        except Exception as exc:
            logger.warning("Could not load from database (%s). Checking local fixtures.", exc)

    # Fallback to synthetic fixtures if available
    default_fixture = Path("tests/fixtures/synthetic_fixtures.json")
    if default_fixture.exists():
        return load_fixture_posts(default_fixture)

    return []


def run_whatif_analysis(
    base_config: dict[str, Any],
    override_config: dict[str, Any],
    posts: list[RawPost],
    limit: int | None = None,
    current_time: datetime | None = None,
) -> dict[str, Any]:
    """Compare filter decisions across raw posts under base and override configurations."""
    base_engine = FilterRuleEngine(base_config)
    override_engine = FilterRuleEngine(override_config)

    candidates = posts[:limit] if limit else posts

    base_counts = {"accept": 0, "ambiguous": 0, "reject": 0}
    override_counts = {"accept": 0, "ambiguous": 0, "reject": 0}
    changed_decisions: list[dict[str, Any]] = []

    for raw in candidates:
        norm = normalize_post(raw.source, raw.source_id, raw.payload)
        base_dec, base_reason = base_engine.evaluate(norm, current_time=current_time)
        ov_dec, ov_reason = override_engine.evaluate(norm, current_time=current_time)

        base_counts[base_dec] = base_counts.get(base_dec, 0) + 1
        override_counts[ov_dec] = override_counts.get(ov_dec, 0) + 1

        if base_dec != ov_dec:
            changed_decisions.append(
                {
                    "source": norm.source,
                    "title": norm.title,
                    "company": norm.company,
                    "base_decision": base_dec,
                    "base_reason": base_reason,
                    "override_decision": ov_dec,
                    "override_reason": ov_reason,
                }
            )

    diff = {
        dec: override_counts[dec] - base_counts[dec]
        for dec in ("accept", "ambiguous", "reject")
    }

    return {
        "total_evaluated": len(candidates),
        "base_counts": base_counts,
        "override_counts": override_counts,
        "diff": diff,
        "changed_count": len(changed_decisions),
        "changed_samples": changed_decisions[:15],
    }


def print_whatif_report(results: dict[str, Any], override_label: str) -> None:
    """Print readable analysis of decision differences."""
    print("=" * 65)
    print("WHAT-IF FILTER SIMULATION REPORT (READ-ONLY)")
    print("=" * 65)
    print(f"Total posts evaluated: {results['total_evaluated']}")
    print(f"Override applied: {override_label}")
    print()
    print("DECISION COUNTS COMPARISON:")
    print(f"{'Decision':<12} {'Base':>8} {'Override':>10} {'Diff':>8}")
    print("-" * 42)
    for dec in ("accept", "ambiguous", "reject"):
        base_val = results["base_counts"].get(dec, 0)
        ov_val = results["override_counts"].get(dec, 0)
        diff_val = results["diff"].get(dec, 0)
        diff_str = f"+{diff_val}" if diff_val > 0 else str(diff_val)
        print(f"{dec:<12} {base_val:>8} {ov_val:>10} {diff_str:>8}")
    print("-" * 42)
    print(f"Total decisions changed: {results['changed_count']}")
    print()

    samples = results["changed_samples"]
    if samples:
        print(f"FIRST {len(samples)} TITLES THAT CHANGED DECISION:")
        print("-" * 65)
        for idx, item in enumerate(samples, 1):
            comp = item["company"] or "Unknown"
            print(f"{idx:2d}. [{comp}] {item['title']}")
            print(
                f"    Base:     {item['base_decision']} ({item['base_reason']})"
            )
            print(
                f"    Override: {item['override_decision']} ({item['override_reason']})"
            )
            print()
    else:
        print("No job posts changed decision under this configuration override.")
    print("=" * 65)


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Run what-if simulation on filter rules without modifying database."
    )
    parser.add_argument(
        "--config",
        type=str,
        default="config/filters.yaml",
        help="Path to baseline filters configuration (default: config/filters.yaml)",
    )
    parser.add_argument(
        "--override-config",
        type=str,
        default=None,
        help="Path to alternative filters configuration file",
    )
    parser.add_argument(
        "--set",
        action="append",
        dest="overrides",
        default=[],
        help="Override config values (e.g. --set recency_days=30)",
    )
    parser.add_argument(
        "--fixture",
        type=str,
        default=None,
        help="Path to local fixture JSON file of raw posts",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=None,
        help="Limit number of posts to process",
    )

    args = parser.parse_args()

    # Load baseline config
    base_config = load_filters_config(args.config)

    # Build override config
    if args.override_config:
        override_config = load_filters_config(args.override_config)
    else:
        override_config = copy.deepcopy(base_config)

    if args.overrides:
        override_config = apply_config_override(override_config, args.overrides)
        override_label = ", ".join(args.overrides)
    elif args.override_config:
        override_label = f"file: {args.override_config}"
    else:
        override_label = "none (baseline comparison)"

    posts = fetch_raw_posts(fixture_path=args.fixture)
    if not posts:
        print("No raw posts found to evaluate. Provide --fixture or verify database.")
        sys.exit(0)

    results = run_whatif_analysis(
        base_config=base_config,
        override_config=override_config,
        posts=posts,
        limit=args.limit,
    )

    print_whatif_report(results, override_label)


if __name__ == "__main__":
    main()
