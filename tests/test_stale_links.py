from datetime import datetime, timedelta, timezone

from pipeline.dedup import Deduplicator
from pipeline.normalize import NormalizedJob, normalize_post
from pipeline.store import load_recency_settings, reconcile_cross_run_duplicates


def test_normalize_post_preserves_fetched_at() -> None:
    fetched = datetime(2026, 12, 10, 9, 0, 0, tzinfo=timezone.utc)
    jooble_job = normalize_post(
        source="jooble",
        source_id="12345",
        payload={
            "title": "Software Engineer Intern",
            "company": "Acme",
            "location": "Bengaluru",
            "snippet": "Entry level role",
            "link": "https://in.jooble.org/desc/12345",
            "updated": "2026-12-09T10:00:00Z",
        },
        fetched_at=fetched,
    )
    assert jooble_job.fetched_at == fetched

    gh_job = normalize_post(
        source="greenhouse",
        source_id="999",
        payload={
            "title": "Graduate Engineer",
            "company_token": "acme",
            "location": {"name": "Pune, India"},
            "content": "<p>Fresher role</p>",
            "absolute_url": "https://boards.greenhouse.io/acme/jobs/999",
            "updated_at": "2026-12-09T10:00:00Z",
        },
        fetched_at=fetched,
    )
    assert gh_job.fetched_at == fetched


def test_dedup_prefers_newest_jooble_url_over_stale_longer_snippet() -> None:
    dedup = Deduplicator()
    older_fetch = datetime(2026, 12, 4, 5, 0, 0, tzinfo=timezone.utc)
    newer_fetch = datetime(2026, 12, 10, 5, 0, 0, tzinfo=timezone.utc)

    old_post = NormalizedJob(
        source="jooble",
        source_id="111",
        origin_site="highlisted.com",
        title="Jr. Machine Learning Engineer",
        company="Cloud Counselage",
        location_text="Mumbai",
        description="A slightly longer description snippet with extra trailing filler words.",
        url="https://in.jooble.org/desc/111?jobAge=713",
        posted_at=datetime(2026, 11, 20, 0, 0, tzinfo=timezone.utc),
        fetched_at=older_fetch,
    )
    new_post = NormalizedJob(
        source="jooble",
        source_id="222",
        origin_site="highlisted.com",
        title="Jr. Machine Learning Engineer",
        company="Cloud Counselage",
        location_text="Mumbai",
        description="Shorter snippet.",
        url="https://in.jooble.org/desc/222?jobAge=857",
        posted_at=datetime(2026, 11, 20, 0, 0, tzinfo=timezone.utc),
        fetched_at=newer_fetch,
    )

    processed, stats = dedup.deduplicate(
        [
            (old_post, "accept", "title_signal"),
            (new_post, "accept", "title_signal"),
        ]
    )
    masters = [p for p in processed if p.status == "pending_tag"]
    dups = [p for p in processed if p.status == "duplicate"]

    assert len(masters) == 1
    assert len(dups) == 1
    assert masters[0].job.source_id == "222"
    assert masters[0].job.url == "https://in.jooble.org/desc/222?jobAge=857"
    assert masters[0].job.fetched_at == newer_fetch
    assert stats["tier1_duplicates"] == 1


def test_dedup_tier2_updates_fresher_jooble_url() -> None:
    dedup = Deduplicator()
    older_fetch = datetime(2026, 12, 4, 5, 0, 0, tzinfo=timezone.utc)
    newer_fetch = datetime(2026, 12, 10, 5, 0, 0, tzinfo=timezone.utc)

    old_post = NormalizedJob(
        source="jooble",
        source_id="111",
        origin_site="portal",
        title="Data Analyst Trainee",
        company="Acme Labs",
        location_text="Bengaluru",
        description=(
            "Join our analytics engineering team working on SQL dashboards and ETL pipelines."
        ),
        url="https://in.jooble.org/desc/111",
        posted_at=datetime(2026, 12, 1, 0, 0, tzinfo=timezone.utc),
        fetched_at=older_fetch,
    )
    new_post = NormalizedJob(
        source="jooble",
        source_id="222",
        origin_site="portal",
        title="Data Analyst Trainee (2026)",
        company="Acme Labs",
        location_text="Bengaluru",
        description=(
            "Join our analytics engineering team working on SQL dashboards and ETL pipelines."
        ),
        url="https://in.jooble.org/desc/222",
        posted_at=datetime(2026, 12, 10, 0, 0, tzinfo=timezone.utc),
        fetched_at=newer_fetch,
    )

    processed, stats = dedup.deduplicate(
        [
            (old_post, "accept", "title_signal"),
            (new_post, "accept", "title_signal"),
        ]
    )
    masters = [p for p in processed if p.status == "pending_tag"]
    dups = [p for p in processed if p.status == "duplicate"]

    assert len(masters) == 1
    assert len(dups) == 1
    assert masters[0].job.url == "https://in.jooble.org/desc/222"
    assert masters[0].job.fetched_at == newer_fetch
    assert stats["tier2_duplicates"] == 1


def test_reconcile_cross_run_duplicates_refreshes_rotated_jooble_url() -> None:
    dedup = Deduplicator()
    t_old = datetime(2026, 12, 1, 5, 0, 0, tzinfo=timezone.utc)
    t_new = datetime(2026, 12, 10, 5, 0, 0, tzinfo=timezone.utc)

    fresh_post = NormalizedJob(
        source="jooble",
        source_id="new_999",
        origin_site="highlisted.com",
        title="Jr. Machine Learning Engineer",
        company="Cloud Counselage",
        location_text="Mumbai",
        description="Looking for a Junior Machine Learning Engineer.",
        url="https://in.jooble.org/desc/new_999",
        posted_at=datetime(2026, 12, 9, 0, 0, tzinfo=timezone.utc),
        fetched_at=t_new,
    )
    processed, _ = dedup.deduplicate([(fresh_post, "accept", "title_signal")])
    dkey = processed[0].dedup_key
    assert dkey is not None

    existing_index = {
        dkey: {
            "source": "jooble",
            "source_id": "old_111",
            "canonical_key": "existing_canon_abc123",
            "dedup_key": dkey,
            "url": "https://in.jooble.org/desc/old_111",
            "posted_at": datetime(2026, 11, 20, 0, 0, tzinfo=timezone.utc),
            "last_seen_at": t_old,
            "sources": ["jooble"],
            "status": "active",
        }
    }

    retagged, refreshes = reconcile_cross_run_duplicates(processed, existing_index)

    assert retagged == 1
    assert processed[0].status == "duplicate"
    assert processed[0].duplicate_of == "existing_canon_abc123"
    assert len(refreshes) == 1
    assert refreshes[0]["source_id"] == "old_111"
    assert refreshes[0]["url"] == "https://in.jooble.org/desc/new_999"
    assert refreshes[0]["last_seen_at"] == t_new


def test_reconcile_cross_run_never_overwrites_greenhouse_url_with_jooble() -> None:
    dedup = Deduplicator()
    t_old = datetime(2026, 12, 1, 5, 0, 0, tzinfo=timezone.utc)
    t_new = datetime(2026, 12, 10, 5, 0, 0, tzinfo=timezone.utc)

    jooble_post = NormalizedJob(
        source="jooble",
        source_id="j_555",
        origin_site="jooble",
        title="Software Engineer Intern",
        company="Groww",
        location_text="Bengaluru",
        description="Entry level engineering internship.",
        url="https://in.jooble.org/desc/j_555",
        posted_at=t_new,
        fetched_at=t_new,
    )
    processed, _ = dedup.deduplicate([(jooble_post, "accept", "title_signal")])
    dkey = processed[0].dedup_key
    assert dkey is not None

    existing_index = {
        dkey: {
            "source": "greenhouse",
            "source_id": "gh_100",
            "canonical_key": "gh_canon_key",
            "dedup_key": dkey,
            "url": "https://boards.greenhouse.io/groww/jobs/100",
            "posted_at": t_old,
            "last_seen_at": t_old,
            "sources": ["greenhouse"],
            "status": "active",
        }
    }

    retagged, refreshes = reconcile_cross_run_duplicates(processed, existing_index)

    assert retagged == 1
    assert len(refreshes) == 1
    assert refreshes[0]["url"] == "https://boards.greenhouse.io/groww/jobs/100"
    assert refreshes[0]["sources"] == ["greenhouse", "jooble"]
    assert refreshes[0]["last_seen_at"] == t_new


def test_recency_config_has_source_unseen_windows() -> None:
    max_age, default_unseen, jooble_unseen = load_recency_settings("config/filters.yaml")
    assert max_age == 45
    assert default_unseen == 14
    assert jooble_unseen == 5
    assert timedelta(days=jooble_unseen) < timedelta(days=default_unseen)
