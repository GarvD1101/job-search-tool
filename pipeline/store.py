import logging
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import psycopg
import yaml
from psycopg.types.json import Jsonb

from pipeline.sources.base import RawPost

logger = logging.getLogger(__name__)


def get_db_url() -> str | None:
    return os.environ.get("SUPABASE_DB_URL")


def save_raw_posts(posts: list[RawPost], db_url: str | None = None) -> int:
    """Save raw posts to PostgreSQL database with idempotent upsert.

    Returns:
        Number of raw posts inserted or updated.
    """
    target_url = db_url or get_db_url()
    if not target_url:
        logger.info("SUPABASE_DB_URL not set. Skipping database insertion.")
        return 0

    if not posts:
        return 0

    insert_sql = """
    INSERT INTO raw_posts (source, source_id, fetched_at, payload)
    VALUES (%s, %s, %s, %s)
    ON CONFLICT (source, source_id)
    DO UPDATE SET
        fetched_at = EXCLUDED.fetched_at,
        payload = EXCLUDED.payload;
    """

    records = [
        (
            post.source,
            post.source_id,
            post.fetched_at,
            Jsonb(post.payload),
        )
        for post in posts
    ]

    try:
        with psycopg.connect(target_url, autocommit=True) as conn:
            with conn.cursor() as cur:
                cur.executemany(insert_sql, records)
                return len(records)
    except Exception as exc:
        safe_msg = str(exc)
        if "@" in safe_msg:
            safe_msg = "Database connection error (credentials masked)"
        logger.error("Failed saving raw posts to database: %s", safe_msg)
        raise RuntimeError(f"Database raw_posts insertion failed: {safe_msg}") from None


def resolve_run_trigger() -> str:
    """Derive run trigger from GITHUB_EVENT_NAME or default to manual."""
    event_name = (os.getenv("GITHUB_EVENT_NAME") or "").strip().lower()
    if event_name in ("schedule", "workflow_dispatch"):
        return event_name
    return "manual"


def get_github_run_metadata() -> dict[str, str | None]:
    """Extract GitHub Actions run metadata from environment variables."""
    return {
        "run_id": os.getenv("GITHUB_RUN_ID"),
        "event_name": os.getenv("GITHUB_EVENT_NAME"),
        "server_url": os.getenv("GITHUB_SERVER_URL"),
    }


def start_pipeline_run(
    trigger: str | None = None,
    db_url: str | None = None,
) -> int | None:
    target_url = db_url or get_db_url()
    if not target_url:
        return None

    actual_trigger = resolve_run_trigger() if trigger is None else trigger
    gh_meta = get_github_run_metadata()
    initial_stats: dict[str, Any] = {}
    if any(gh_meta.values()):
        initial_stats["github"] = gh_meta

    insert_sql = """
    INSERT INTO runs (trigger, started_at, status, stats)
    VALUES (%s, %s, 'running', %s::jsonb)
    RETURNING id;
    """
    try:
        with psycopg.connect(target_url, autocommit=True) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    insert_sql,
                    (actual_trigger, datetime.now(timezone.utc), Jsonb(initial_stats)),
                )
                row = cur.fetchone()
                return int(row[0]) if row else None
    except Exception as exc:
        logger.warning("Could not record start of run in database: %s", exc)
        return None


def finish_pipeline_run(
    run_id: int | None,
    status: str,
    stats: dict[str, Any],
    db_url: str | None = None,
) -> None:
    if run_id is None:
        return

    target_url = db_url or get_db_url()
    if not target_url:
        return

    gh_meta = get_github_run_metadata()
    if any(gh_meta.values()):
        stats.setdefault("github", gh_meta)
        stats["github_run_id"] = gh_meta.get("run_id")
        stats["github_event_name"] = gh_meta.get("event_name")
        stats["github_server_url"] = gh_meta.get("server_url")

    update_sql = """
    UPDATE runs
    SET finished_at = %s,
        status = %s,
        stats = %s
    WHERE id = %s;
    """
    try:
        with psycopg.connect(target_url, autocommit=True) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    update_sql,
                    (datetime.now(timezone.utc), status, Jsonb(stats), run_id),
                )
    except Exception as exc:
        logger.warning("Could not record completion of run in database: %s", exc)


def load_raw_posts(db_url: str | None = None) -> list[RawPost]:
    target_url = db_url or get_db_url()
    if not target_url:
        logger.warning("SUPABASE_DB_URL not set. Cannot load raw_posts from DB.")
        return []

    query = """
    SELECT source, source_id, fetched_at, payload
    FROM raw_posts
    ORDER BY fetched_at ASC;
    """
    try:
        with psycopg.connect(target_url) as conn:
            with conn.cursor() as cur:
                cur.execute(query)
                rows = cur.fetchall()
                return [
                    RawPost(
                        source=row[0],
                        source_id=row[1],
                        fetched_at=row[2],
                        payload=row[3],
                    )
                    for row in rows
                ]
    except Exception as exc:
        safe_msg = str(exc)
        if "@" in safe_msg:
            safe_msg = "Database connection error (credentials masked)"
        logger.error("Failed loading raw_posts: %s", safe_msg)
        raise RuntimeError(f"Database raw_posts load failed: {safe_msg}") from None


def save_jobs(jobs_to_save: list[Any], db_url: str | None = None) -> int:
    target_url = db_url or get_db_url()
    if not target_url or not jobs_to_save:
        return 0

    upsert_sql = """
    INSERT INTO jobs (
        source, source_id, dedup_key, canonical_key, title, company,
        location_text, description, url, origin_site, sources, posted_at,
        status, duplicate_of, rule_decision, rule_reason, tag_source,
        first_seen_at, last_seen_at
    )
    VALUES (
        %s, %s, %s, %s, %s, %s,
        %s, %s, %s, %s, %s, %s,
        %s, %s, %s, %s, 'rule',
        COALESCE(%s, NOW()), COALESCE(%s, NOW())
    )
    ON CONFLICT (source, source_id)
    DO UPDATE SET
        dedup_key = EXCLUDED.dedup_key,
        canonical_key = EXCLUDED.canonical_key,
        title = EXCLUDED.title,
        company = EXCLUDED.company,
        location_text = EXCLUDED.location_text,
        description = EXCLUDED.description,
        url = EXCLUDED.url,
        origin_site = EXCLUDED.origin_site,
        sources = EXCLUDED.sources,
        posted_at = EXCLUDED.posted_at,
        status = CASE
            WHEN jobs.tag_source = 'llm' THEN jobs.status
            WHEN jobs.status IN ('active', 'expired', 'needs_review') THEN jobs.status
            ELSE EXCLUDED.status
        END,
        duplicate_of = CASE
            WHEN jobs.status IN ('active', 'expired', 'needs_review') THEN jobs.duplicate_of
            ELSE EXCLUDED.duplicate_of
        END,
        rule_decision = EXCLUDED.rule_decision,
        rule_reason = EXCLUDED.rule_reason,
        last_seen_at = GREATEST(
            jobs.last_seen_at,
            COALESCE(EXCLUDED.last_seen_at, jobs.last_seen_at)
        );
    """
    records = []
    for pj in jobs_to_save:
        fetched_at = getattr(pj.job, "fetched_at", None)
        records.append(
            (
                pj.job.source,
                str(pj.job.source_id),
                getattr(pj, "dedup_key", None) or pj.canonical_key,
                pj.canonical_key,
                pj.job.title,
                pj.job.company,
                pj.job.location_text,
                pj.job.description,
                pj.job.url,
                pj.job.origin_site,
                pj.sources or [pj.job.source],
                pj.job.posted_at,
                pj.status,
                pj.duplicate_of,
                pj.rule_decision,
                pj.rule_reason,
                fetched_at,
                fetched_at,
            )
        )
    try:
        with psycopg.connect(target_url, autocommit=True) as conn:
            with conn.cursor() as cur:
                cur.executemany(upsert_sql, records)
                return len(records)
    except Exception as exc:
        safe_msg = str(exc)
        if "@" in safe_msg:
            safe_msg = "Database connection error (credentials masked)"
        logger.error("Failed saving jobs to database: %s", safe_msg)
        raise RuntimeError(f"Database jobs insertion failed: {safe_msg}") from None


def _to_timestamp(dt: datetime | None) -> float:
    if dt is None:
        return 0.0
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc).timestamp()
    return dt.timestamp()


def load_existing_dedup_index(db_url: str | None = None) -> dict[str, dict[str, Any]]:
    """Load existing active/pending_tag/needs_review jobs keyed by dedup_key."""
    target_url = db_url or get_db_url()
    if not target_url:
        return {}

    query = """
    SELECT source, source_id, canonical_key, dedup_key, url,
           posted_at, last_seen_at, sources, status
    FROM jobs
    WHERE dedup_key IS NOT NULL
      AND status IN ('active', 'pending_tag', 'needs_review')
    ORDER BY (status = 'active') DESC, last_seen_at DESC;
    """
    index: dict[str, dict[str, Any]] = {}
    try:
        with psycopg.connect(target_url) as conn:
            with conn.cursor() as cur:
                cur.execute(query)
                for row in cur.fetchall():
                    dkey = row[3]
                    if dkey not in index:
                        index[dkey] = {
                            "source": row[0],
                            "source_id": str(row[1]),
                            "canonical_key": row[2],
                            "dedup_key": dkey,
                            "url": row[4],
                            "posted_at": row[5],
                            "last_seen_at": row[6],
                            "sources": list(row[7] or []),
                            "status": row[8],
                        }
    except Exception as exc:
        safe_msg = str(exc)
        if "@" in safe_msg:
            safe_msg = "Database connection error (credentials masked)"
        logger.warning("Could not load existing dedup index: %s", safe_msg)
    return index


def reconcile_cross_run_duplicates(
    processed_jobs: list[Any],
    existing_by_dedup_key: dict[str, dict[str, Any]],
) -> tuple[int, list[dict[str, Any]]]:
    """Match new survivors against existing DB jobs to prevent duplicate cards and refresh URLs."""
    if not existing_by_dedup_key:
        return 0, []

    retagged_as_dup = 0
    refreshes_by_id: dict[tuple[str, str], dict[str, Any]] = {}
    remapped_keys: dict[str, str] = {}

    for pj in processed_jobs:
        if pj.status != "pending_tag":
            continue

        dkey = getattr(pj, "dedup_key", None) or pj.canonical_key
        existing = existing_by_dedup_key.get(dkey)
        if not existing:
            continue

        ex_source = existing["source"]
        ex_source_id = str(existing["source_id"])
        cand_source = pj.job.source
        cand_source_id = str(pj.job.source_id)

        if (ex_source, ex_source_id) == (cand_source, cand_source_id):
            continue

        # Candidate is a newer/rotated source_id for an already tracked job
        remapped_keys[pj.canonical_key] = existing["canonical_key"]
        pj.status = "duplicate"
        pj.rule_decision = "duplicate"
        pj.rule_reason = f"cross_run_match_of_{existing['canonical_key'][:8]}"
        pj.duplicate_of = existing["canonical_key"]
        retagged_as_dup += 1

        # Refresh the existing job URL if upgrading to greenhouse or same-source is fresher
        cand_fetch = getattr(pj.job, "fetched_at", None)
        should_update_url = False
        if ex_source != "greenhouse" and cand_source == "greenhouse":
            should_update_url = True
        elif ex_source == cand_source:
            ex_seen_ts = _to_timestamp(existing.get("last_seen_at"))
            cand_fetch_ts = _to_timestamp(cand_fetch)
            if cand_fetch is None or cand_fetch_ts >= ex_seen_ts:
                should_update_url = True
            elif _to_timestamp(pj.job.posted_at) > _to_timestamp(existing.get("posted_at")):
                should_update_url = True

        merged_sources = sorted(
            set(existing.get("sources") or [ex_source]) | set(pj.sources or [cand_source])
        )
        key = (ex_source, ex_source_id)
        prev = refreshes_by_id.get(key)
        if prev is None or _to_timestamp(cand_fetch) >= _to_timestamp(prev.get("last_seen_at")):
            refreshes_by_id[key] = {
                "source": ex_source,
                "source_id": ex_source_id,
                "url": pj.job.url if (should_update_url and pj.job.url) else existing["url"],
                "posted_at": (
                    pj.job.posted_at
                    if (should_update_url and pj.job.posted_at is not None)
                    else existing.get("posted_at")
                ),
                "last_seen_at": cand_fetch,
                "sources": merged_sources,
            }

    if remapped_keys:
        for pj in processed_jobs:
            if pj.duplicate_of and pj.duplicate_of in remapped_keys:
                pj.duplicate_of = remapped_keys[pj.duplicate_of]

    return retagged_as_dup, list(refreshes_by_id.values())


def apply_existing_job_refreshes(
    refreshes: list[dict[str, Any]],
    db_url: str | None = None,
) -> int:
    """Update url, posted_at, last_seen_at, and sources on existing active jobs."""
    target_url = db_url or get_db_url()
    if not target_url or not refreshes:
        return 0

    update_sql = """
    UPDATE jobs
    SET url = %s,
        posted_at = COALESCE(%s, posted_at),
        last_seen_at = GREATEST(last_seen_at, COALESCE(%s, last_seen_at)),
        sources = %s
    WHERE source = %s AND source_id = %s;
    """
    records = [
        (
            r["url"],
            r.get("posted_at"),
            r.get("last_seen_at"),
            r["sources"],
            r["source"],
            str(r["source_id"]),
        )
        for r in refreshes
    ]
    try:
        with psycopg.connect(target_url, autocommit=True) as conn:
            with conn.cursor() as cur:
                cur.executemany(update_sql, records)
                return len(records)
    except Exception as exc:
        safe_msg = str(exc)
        if "@" in safe_msg:
            safe_msg = "Database connection error (credentials masked)"
        logger.error("Failed refreshing existing jobs: %s", safe_msg)
        raise RuntimeError(f"Database jobs refresh failed: {safe_msg}") from None


def load_recency_settings(config_path: str = "config/filters.yaml") -> tuple[int, int, int]:
    """Load (max_age_days, unseen_expire_days, jooble_unseen_expire_days) from filters.yaml."""
    path = Path(config_path)
    if not path.exists():
        return 45, 14, 5
    try:
        cfg = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        rec = cfg.get("recency", {})
        return (
            int(rec.get("max_age_days", 45)),
            int(rec.get("unseen_expire_days", 14)),
            int(rec.get("jooble_unseen_expire_days", 5)),
        )
    except Exception:
        return 45, 14, 5


def run_expire_and_prune(
    db_url: str | None = None,
    max_age_days: int | None = None,
    default_unseen_days: int | None = None,
    jooble_unseen_days: int | None = None,
) -> dict[str, int]:
    """Expire stale or unseen jobs and prune raw_posts older than 7 days."""
    target_url = db_url or get_db_url()
    if not target_url:
        return {"expired": 0, "untagged_rejected": 0, "pruned_raw": 0}

    cfg_max_age, cfg_default_unseen, cfg_jooble_unseen = load_recency_settings()
    age_days = max_age_days if max_age_days is not None else cfg_max_age
    unseen_days = (
        default_unseen_days if default_unseen_days is not None else cfg_default_unseen
    )
    jooble_days = (
        jooble_unseen_days if jooble_unseen_days is not None else cfg_jooble_unseen
    )

    counts = {"expired": 0, "untagged_rejected": 0, "pruned_raw": 0}
    try:
        with psycopg.connect(target_url, autocommit=True) as conn:
            with conn.cursor() as cur:
                # 1. Expire active/pending_tag jobs past unseen threshold or max age
                cur.execute(
                    """
                    UPDATE jobs
                    SET status = 'expired'
                    WHERE status IN ('active', 'pending_tag')
                      AND (
                        (source = 'jooble' AND last_seen_at < NOW() - make_interval(days => %s))
                        OR (source <> 'jooble' AND last_seen_at < NOW() - make_interval(days => %s))
                        OR posted_at < NOW() - make_interval(days => %s)
                      );
                    """,
                    (jooble_days, unseen_days, age_days),
                )
                counts["expired"] = cur.rowcount

                # 2. Untagged rows that fail rules become rejected
                cur.execute("""
                    UPDATE jobs
                    SET status = 'rejected'
                    WHERE (tag_source IS NULL OR tag_source = 'rule')
                      AND rule_decision = 'reject'
                      AND status = 'pending_tag';
                """)
                counts["untagged_rejected"] = cur.rowcount

                # 3. Prune raw_posts older than 7 days
                cur.execute("""
                    DELETE FROM raw_posts
                    WHERE fetched_at < NOW() - INTERVAL '7 days';
                """)
                counts["pruned_raw"] = cur.rowcount
    except Exception as exc:
        safe_msg = str(exc)
        if "@" in safe_msg:
            safe_msg = "Database connection error (credentials masked)"
        logger.error("Failed running expire and prune step: %s", safe_msg)

    return counts



def record_llm_call(
    model: str,
    prompt_version: str,
    batch_size: int,
    input_tokens: int,
    output_tokens: int,
    reasoning_tokens: int,
    latency_ms: int,
    status: str = "success",
    run_id: int | None = None,
    db_url: str | None = None,
) -> int | None:
    target_url = db_url or get_db_url()
    if not target_url:
        return None

    insert_sql = """
    INSERT INTO llm_calls (
        run_id, model, prompt_version, batch_size, input_tokens,
        output_tokens, reasoning_tokens, latency_ms, status
    )
    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
    RETURNING id;
    """
    try:
        with psycopg.connect(target_url, autocommit=True) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    insert_sql,
                    (
                        run_id,
                        model,
                        prompt_version,
                        batch_size,
                        input_tokens,
                        output_tokens,
                        reasoning_tokens,
                        latency_ms,
                        status,
                    ),
                )
                row = cur.fetchone()
                return int(row[0]) if row else None
    except Exception as exc:
        logger.warning("Could not record llm_call in database: %s", exc)
        return None


def get_today_token_usage(model: str, db_url: str | None = None) -> int:
    target_url = db_url or get_db_url()
    if not target_url:
        return 0

    query = """
    SELECT COALESCE(SUM(input_tokens + output_tokens), 0)
    FROM llm_calls
    WHERE model = %s
      AND created_at >= CURRENT_DATE AT TIME ZONE 'UTC';
    """
    try:
        with psycopg.connect(target_url) as conn:
            with conn.cursor() as cur:
                cur.execute(query, (model,))
                row = cur.fetchone()
                return int(row[0]) if row else 0
    except Exception as exc:
        logger.warning("Could not query today's token usage from database: %s", exc)
        return 0


def load_pending_jobs(limit: int | None = None, db_url: str | None = None) -> list[dict[str, Any]]:
    target_url = db_url or get_db_url()
    if not target_url:
        return []

    query = """
    SELECT id, canonical_key, title, company, location_text, description, url, source, posted_at
    FROM jobs
    WHERE status = 'pending_tag'
    ORDER BY posted_at DESC NULLS LAST
    """
    if limit is not None and limit > 0:
        query += f" LIMIT {int(limit)}"

    try:
        with psycopg.connect(target_url) as conn:
            with conn.cursor() as cur:
                cur.execute(query)
                rows = cur.fetchall()
                return [
                    {
                        "id": row[0],
                        "canonical_key": row[1],
                        "title": row[2],
                        "company": row[3],
                        "location_text": row[4],
                        "description": row[5],
                        "url": row[6],
                        "source": row[7],
                        "posted_at": row[8],
                    }
                    for row in rows
                ]
    except Exception as exc:
        logger.error("Failed loading pending jobs: %s", exc)
        return []


def update_tagged_jobs(tagged_records: list[dict[str, Any]], db_url: str | None = None) -> int:
    target_url = db_url or get_db_url()
    if not target_url or not tagged_records:
        return 0

    update_sql = """
    UPDATE jobs
    SET status = %s,
        role = %s,
        city = %s,
        post_type = %s,
        is_fresher = %s,
        is_remote = %s,
        rule_reason = COALESCE(%s, rule_reason),
        tag_source = %s,
        tagger_model = %s,
        prompt_version = %s
    WHERE canonical_key = %s;
    """
    records = [
        (
            rec["status"],
            rec.get("role"),
            rec.get("city"),
            rec.get("post_type"),
            rec.get("is_fresher"),
            rec.get("is_remote", False),
            rec.get("rule_reason"),
            rec.get("tag_source", "llm"),
            rec.get("tagger_model"),
            rec.get("prompt_version"),
            rec["canonical_key"],
        )
        for rec in tagged_records
    ]
    try:
        with psycopg.connect(target_url, autocommit=True) as conn:
            with conn.cursor() as cur:
                cur.executemany(update_sql, records)
                return len(records)
    except Exception as exc:
        logger.error("Failed updating tagged jobs: %s", exc)
        raise


def get_job_stats(db_url: str | None = None) -> dict[str, Any]:
    """Query current jobs status, reject reasons, and tagged role/city distributions."""
    target_url = db_url or get_db_url()
    if not target_url:
        return {}

    stats: dict[str, Any] = {
        "status_counts": {},
        "rejected_reasons": {},
        "role_distribution": {},
        "city_distribution": {},
        "total_jobs": 0,
    }
    try:
        with psycopg.connect(target_url) as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT status, count(*) FROM jobs GROUP BY status;")
                for s, c in cur.fetchall():
                    stats["status_counts"][s] = c
                    stats["total_jobs"] += c

                cur.execute(
                    "SELECT COALESCE(rule_reason, 'unknown'), count(*) "
                    "FROM jobs WHERE status = 'rejected' "
                    "GROUP BY rule_reason ORDER BY count(*) DESC;"
                )
                for r, c in cur.fetchall():
                    stats["rejected_reasons"][r] = c

                cur.execute(
                    "SELECT role, count(*) FROM jobs "
                    "WHERE role IS NOT NULL GROUP BY role ORDER BY count(*) DESC;"
                )
                for r, c in cur.fetchall():
                    stats["role_distribution"][r] = c

                cur.execute(
                    "SELECT city, count(*) FROM jobs "
                    "WHERE city IS NOT NULL GROUP BY city ORDER BY count(*) DESC;"
                )
                for city, c in cur.fetchall():
                    stats["city_distribution"][city] = c
    except Exception as exc:
        logger.warning("Could not fetch job stats from database: %s", exc)

    return stats

