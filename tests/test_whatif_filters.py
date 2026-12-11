from datetime import datetime, timedelta, timezone

import pytest

from pipeline.sources.base import RawPost
from scripts.whatif_filters import (
    apply_config_override,
    assert_read_only,
    run_whatif_analysis,
)


def test_assert_read_only_blocks_writes():
    """Verify that assert_read_only raises PermissionError on SQL write keywords."""
    forbidden = [
        "INSERT INTO jobs (title) VALUES ('test')",
        "UPDATE jobs SET status = 'active'",
        "DELETE FROM raw_posts WHERE id = 1",
        "DROP TABLE jobs",
        "ALTER TABLE jobs ADD COLUMN test text",
        "TRUNCATE jobs",
        "CREATE TABLE test (id int)",
        "GRANT ALL ON jobs TO public",
    ]
    for sql in forbidden:
        with pytest.raises(PermissionError) as exc_info:
            assert_read_only(sql)
        assert "forbidden" in str(exc_info.value).lower()


def test_assert_read_only_allows_selects():
    """Verify that pure read operations pass the guard without error."""
    allowed = [
        "SELECT * FROM raw_posts",
        "SELECT id, title, company FROM jobs WHERE status = 'active'",
        "SELECT count(*) FROM llm_calls",
    ]
    for sql in allowed:
        assert_read_only(sql)


def test_apply_config_override():
    """Verify key-value override application on config dictionaries."""
    base = {
        "recency": {"max_age_days": 45},
        "hard_rejects": {"experience": {"max_acceptable_years": 1}},
        "location": {"known_non_india": ["usa", "canada"]},
    }

    # Test alias recency_days
    cfg1 = apply_config_override(base, ["recency_days=30"])
    assert cfg1["recency"]["max_age_days"] == 30
    assert base["recency"]["max_age_days"] == 45  # ensure deepcopy

    # Test dotted key path
    cfg2 = apply_config_override(base, ["hard_rejects.experience.max_acceptable_years=2"])
    assert cfg2["hard_rejects"]["experience"]["max_acceptable_years"] == 2

    # Test boolean parsing
    cfg3 = apply_config_override(base, ["feature.enabled=true"])
    assert cfg3["feature"]["enabled"] is True


def test_run_whatif_analysis_with_fake_posts():
    """Verify what-if analysis correctly detects decision shifts with fake data."""
    reference_time = datetime(2026, 11, 20, 12, 0, 0, tzinfo=timezone.utc)
    dt_35d_ago = (reference_time - timedelta(days=35)).isoformat()
    dt_5d_ago = (reference_time - timedelta(days=5)).isoformat()

    fake_posts = [
        # Post 1: Software Engineer Trainee posted 35 days ago.
        # Under 45-day window: ACCEPT. Under 30-day window: REJECT (stale).
        RawPost(
            source="jooble",
            source_id="fake-1",
            payload={
                "title": "Software Engineer Trainee",
                "company": "Alpha Corp",
                "location": "Bengaluru, India",
                "snippet": "Entry level engineering role for freshers.",
                "updated": dt_35d_ago,
                "type": "Full-time",
                "link": "https://example.com/job/fake-1",
            },
        ),
        # Post 2: Senior Staff Engineer.
        # REJECT under both configs (seniority).
        RawPost(
            source="jooble",
            source_id="fake-2",
            payload={
                "title": "Senior Staff Architect",
                "company": "Big Enterprise",
                "location": "Pune, India",
                "snippet": "Requires 10 years experience in distributed systems.",
                "updated": dt_5d_ago,
                "type": "Full-time",
                "link": "https://example.com/job/fake-2",
            },
        ),
        # Post 3: Graduate QA Intern posted 5 days ago.
        # ACCEPT under both configs.
        RawPost(
            source="greenhouse",
            source_id="fake-3",
            payload={
                "title": "Graduate QA Intern",
                "company_token": "gamelab",
                "location": {"name": "Hyderabad, India"},
                "content": "<p>Internship program for 2026 graduates.</p>",
                "updated_at": dt_5d_ago,
                "absolute_url": "https://example.com/job/fake-3",
            },
        ),
    ]

    base_config = {
        "recency": {"max_age_days": 45},
        "location": {
            "known_non_india": [],
            "india_keywords": ["india", "bengaluru", "pune", "hyderabad"],
        },
        "hard_rejects": {
            "seniority": {
                "keywords": ["senior", "staff", "architect"],
                "exempt_entry_signals": ["intern", "trainee"],
            },
            "experience": {
                "max_acceptable_years": 1,
                "patterns": [r"(?P<min>\d+)\+?\s*years?"],
            },
        },
        "positive_signals": {
            "title_keywords": ["trainee", "intern", "graduate"],
            "explicit_experience_patterns": [r"fresh\s*graduates?"],
        },
    }

    override_config = apply_config_override(base_config, ["recency_days=30"])
    results = run_whatif_analysis(
        base_config,
        override_config,
        fake_posts,
        current_time=reference_time,
    )

    assert results["total_evaluated"] == 3
    # In base: fake-1 (accept), fake-2 (reject), fake-3 (accept) -> 2 accept, 1 reject
    assert results["base_counts"]["accept"] == 2
    assert results["base_counts"]["reject"] == 1

    # In override: fake-1 (reject/stale), fake-2 (reject), fake-3 (accept) -> 1 accept, 2 reject
    assert results["override_counts"]["accept"] == 1
    assert results["override_counts"]["reject"] == 2

    # Delta: accept -1, reject +1
    assert results["diff"]["accept"] == -1
    assert results["diff"]["reject"] == 1

    # Changed titles
    assert results["changed_count"] == 1
    sample = results["changed_samples"][0]
    assert sample["title"] == "Software Engineer Trainee"
    assert sample["base_decision"] == "accept"
    assert sample["override_decision"] == "reject"
    assert sample["override_reason"] == "stale"
