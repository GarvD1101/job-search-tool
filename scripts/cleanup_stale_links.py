#!/usr/bin/env python3
"""Backfill and expire stale Jooble links in Postgres.

Defaults to --dry-run (read-only count preview). Pass --apply to mutate DB.
Steps performed under --apply:
1. Sync jobs.last_seen_at down to raw_posts.fetched_at where inflated by filter reruns.
2. Refresh active job URLs/timestamps from newer duplicate rows sharing dedup_key.
3. Expire active Jooble rows missing from raw_posts (not fetched in 7+ days).
4. Run standard run_expire_and_prune() (5d unseen for Jooble, 14d others, 45d max age).
"""

from __future__ import annotations

import argparse
import os
import sys

import psycopg

from pipeline.store import get_db_url, run_expire_and_prune


def _resolve_db_url() -> str | None:
    db_url = get_db_url() or os.environ.get("DATABASE_URL")
    if db_url:
        return db_url
    if sys.platform == "win32":
        try:
            import winreg

            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment") as key:
                val, _ = winreg.QueryValueEx(key, "SUPABASE_DB_URL")
                if val:
                    return str(val)
        except OSError:
            pass
    return None


REFRESH_FROM_DUP_CTE = """
WITH freshest_dup AS (
    SELECT DISTINCT ON (d.dedup_key)
        d.dedup_key,
        d.source AS dup_source,
        d.url AS dup_url,
        d.posted_at AS dup_posted_at,
        COALESCE(r.fetched_at, d.last_seen_at) AS dup_seen_at
    FROM jobs d
    LEFT JOIN raw_posts r ON d.source = r.source AND d.source_id = r.source_id
    WHERE d.status = 'duplicate'
      AND d.dedup_key IS NOT NULL
    ORDER BY
        d.dedup_key,
        (d.source = 'greenhouse') DESC,
        COALESCE(r.fetched_at, d.last_seen_at) DESC
)
"""


def preview_cleanup(db_url: str) -> dict[str, int]:
    """Compute counts of rows affected without modifying the database."""
    counts: dict[str, int] = {}
    with psycopg.connect(db_url) as conn:
        with conn.cursor() as cur:
            cur.execute("""
                SELECT count(*)
                FROM jobs j
                JOIN raw_posts r ON j.source = r.source AND j.source_id = r.source_id
                WHERE j.status IN ('active', 'pending_tag')
                  AND j.last_seen_at > r.fetched_at;
            """)
            counts["inflated_last_seen_to_sync"] = int(cur.fetchone()[0])

            cur.execute(
                REFRESH_FROM_DUP_CTE
                + """
                SELECT count(*)
                FROM jobs a
                JOIN freshest_dup f ON a.dedup_key = f.dedup_key
                WHERE a.status = 'active'
                  AND f.dup_seen_at > a.last_seen_at
                  AND NOT (a.source = 'greenhouse' AND f.dup_source <> 'greenhouse')
                  AND f.dup_url IS NOT NULL
                  AND f.dup_url <> a.url;
                """
            )
            counts["active_urls_to_refresh_from_dups"] = int(cur.fetchone()[0])

            cur.execute("""
                SELECT count(*)
                FROM jobs j
                LEFT JOIN raw_posts r ON j.source = r.source AND j.source_id = r.source_id
                WHERE j.status IN ('active', 'pending_tag')
                  AND j.source = 'jooble'
                  AND r.source_id IS NULL
                  AND NOT EXISTS (
                      SELECT 1
                      FROM jobs d
                      JOIN raw_posts rd ON d.source = rd.source AND d.source_id = rd.source_id
                      WHERE d.dedup_key = j.dedup_key
                        AND d.dedup_key IS NOT NULL
                        AND d.status = 'duplicate'
                        AND rd.fetched_at >= NOW() - INTERVAL '5 days'
                  );
            """)
            counts["orphan_jooble_missing_from_raw"] = int(cur.fetchone()[0])

            cur.execute("""
                SELECT count(*)
                FROM jobs
                WHERE status IN ('active', 'pending_tag')
                  AND (
                    (source = 'jooble' AND last_seen_at < NOW() - INTERVAL '5 days')
                    OR (source <> 'jooble' AND last_seen_at < NOW() - INTERVAL '14 days')
                    OR posted_at < NOW() - INTERVAL '45 days'
                  );
            """)
            counts["currently_past_expiry_thresholds"] = int(cur.fetchone()[0])
    return counts


def apply_cleanup(db_url: str) -> dict[str, int]:
    """Execute stale link backfill and expiration against Postgres."""
    results: dict[str, int] = {}
    with psycopg.connect(db_url, autocommit=True) as conn:
        with conn.cursor() as cur:
            # 1. Refresh active URLs from fresher duplicates first (using real fetched_at)
            cur.execute(
                REFRESH_FROM_DUP_CTE
                + """
                UPDATE jobs a
                SET url = f.dup_url,
                    posted_at = COALESCE(f.dup_posted_at, a.posted_at),
                    last_seen_at = GREATEST(a.last_seen_at, f.dup_seen_at)
                FROM freshest_dup f
                WHERE a.dedup_key = f.dedup_key
                  AND a.status = 'active'
                  AND f.dup_seen_at > a.last_seen_at
                  AND NOT (a.source = 'greenhouse' AND f.dup_source <> 'greenhouse')
                  AND f.dup_url IS NOT NULL
                  AND f.dup_url <> a.url;
                """
            )
            results["active_urls_refreshed"] = cur.rowcount

            # 2. Sync inflated last_seen_at down to true raw_posts.fetched_at
            # Only for rows that were NOT just refreshed above from a newer duplicate
            cur.execute("""
                UPDATE jobs j
                SET last_seen_at = r.fetched_at
                FROM raw_posts r
                WHERE j.source = r.source
                  AND j.source_id = r.source_id
                  AND j.status IN ('active', 'pending_tag')
                  AND j.last_seen_at > r.fetched_at
                  AND NOT EXISTS (
                      SELECT 1
                      FROM jobs d
                      JOIN raw_posts rd ON d.source = rd.source AND d.source_id = rd.source_id
                      WHERE d.dedup_key = j.dedup_key
                        AND d.dedup_key IS NOT NULL
                        AND d.status = 'duplicate'
                        AND rd.fetched_at > r.fetched_at
                  );
            """)
            results["last_seen_synced_to_raw"] = cur.rowcount

            # 3. Expire Jooble jobs missing from raw_posts (not fetched in 7+ days)
            # unless refreshed by a recent duplicate
            cur.execute("""
                UPDATE jobs j
                SET status = 'expired'
                WHERE j.status IN ('active', 'pending_tag')
                  AND j.source = 'jooble'
                  AND NOT EXISTS (
                      SELECT 1 FROM raw_posts r
                      WHERE r.source = j.source AND r.source_id = j.source_id
                  )
                  AND NOT EXISTS (
                      SELECT 1
                      FROM jobs d
                      JOIN raw_posts rd ON d.source = rd.source AND d.source_id = rd.source_id
                      WHERE d.dedup_key = j.dedup_key
                        AND d.dedup_key IS NOT NULL
                        AND d.status = 'duplicate'
                        AND rd.fetched_at >= NOW() - INTERVAL '5 days'
                  );
            """)
            results["orphan_jooble_expired"] = cur.rowcount

    expire_counts = run_expire_and_prune(db_url=db_url)
    results["standard_expired"] = expire_counts["expired"]
    results["untagged_rejected"] = expire_counts["untagged_rejected"]
    results["pruned_raw"] = expire_counts["pruned_raw"]
    return results


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Clean up stale Jooble links and refresh rotated URLs in Postgres."
    )
    parser.add_argument(
        "--apply",
        action="store_true",
        help="Execute updates in the database (default is read-only dry-run).",
    )
    args = parser.parse_args()

    db_url = _resolve_db_url()
    if not db_url:
        print("SUPABASE_DB_URL is not configured.")
        return 1

    if not args.apply:
        counts = preview_cleanup(db_url)
        print("DRY-RUN PREVIEW (no changes made):")
        for k, v in counts.items():
            print(f"  - {k}: {v}")
        print("Re-run with --apply to execute cleanup.")
        return 0

    results = apply_cleanup(db_url)
    print("APPLIED STALE LINK CLEANUP:")
    for k, v in results.items():
        print(f"  - {k}: {v}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
