# Architectural Decisions and Approved Deviations

This document logs approved architectural decisions and plan deviations.

## 2026-11-17  Groq Model Scope, API Verification, and Token Budget Guard

This amendment overrides earlier amendments 2 and 4 regarding Groq candidate models and rate limits.

### 1. Live Groq Model Query
A live query was executed via `GET https://api.groq.com/openai/v1/models` using the configured `GROQ_API_KEY` (never logged or printed).

Result: Exactly 11 models returned for the account:
- Eligible Chat Models (Candidates):
  - `openai/gpt-oss-20b`
  - `openai/gpt-oss-120b`
  - `qwen/qwen3.8-27b`
- Non-candidate Models:
  - `allam-2-7b` (Arabic-focused language model, not suitable for India fresher tagging)
  - `meta-llama/llama-prompt-guard-2-22m` (prompt security classifier)
  - `meta-llama/llama-prompt-guard-2-86m` (prompt security classifier)
  - `openai/gpt-oss-safeguard-20b` (content moderation classifier)
  - `canopylabs/orpheus-arabic-saudi` (specialized model)
  - `canopylabs/orpheus-v1-english` (specialized model)
  - `whisper-large-v3` (audio transcription)
  - `whisper-large-v3-turbo` (audio transcription)
- Llama Chat Models:
  - Models such as `llama-3.1-8b-instant`, `llama-3.3-70b-versatile`, and `llama-4-scout` are absent from the account. They are removed from the plan.

### 2. Benchmark Candidates
The benchmark candidates are exactly:
1. `openai/gpt-oss-20b`
2. `openai/gpt-oss-120b`
3. `qwen/qwen3.8-27b`

### 3. Free-tier Limits
Verified in developer console and recorded in `config/pricing.yaml`:
- Requests per minute (RPM): 30
- Requests per day (RPD): 1,000
- Tokens per minute (TPM): 8,000
- Tokens per day (TPD): 200,000
These limits apply independently per model.

### 4. Token Budget Guard and Pending Queue
- Token usage per model per day is aggregated from the `llm_calls` table.
- Tagging terminates when daily token usage reaches 80 percent of the daily limit (160,000 tokens per day).
- Untagged posts receive status `pending_tag` in the `jobs` table and are processed on the subsequent run, oldest first.
- The user interface displays tagged posts only; the `/stats` endpoint reports the count of posts with status `pending_tag`.
- The provider client enforces a per-minute token throttle and exponential backoff on HTTP 429 status codes.

### 5. Token Reduction Protocol
- Batch size: 10 posts per call.
- Description truncation: Truncated to 600 characters for the tagging prompt (since aggregator snippets are compact).
- Reasoning parameters: Set `reasoning_effort: low` for GPT-OSS reasoning models. Disable thinking on Qwen if supported.
- Reasoning token logging: Reasoning tokens are logged in a dedicated `reasoning_tokens` column in `llm_calls`, as they count against output quotas.

### 6. Official List Pricing
Verified on the official Groq pricing documentation as of 2026-11-17:
- `openai/gpt-oss-20b`: $0.075 input / $0.30 output per 1M tokens.
- `openai/gpt-oss-120b`: $0.15 input / $0.60 output per 1M tokens.
- `qwen/qwen3.8-27b`: $0.80 input / $4.00 output per 1M tokens.

### 7. Development Discipline
- Dry runs using the live Groq API are strictly limited to at most 50 posts and logged, protecting the shared daily budget.
- MockProvider is utilized for test suites, CI, and high-volume dry runs.

---

## 2026-11-17  Step 2 Plan Amendments Approved by Owner

1. LLM Provider Scope:
   - Primary LLM provider is Groq.
   - Provider interface supports MockProvider and GroqProvider.
   - Gemini provider is not implemented unless explicitly requested later.

2. Source Scope:
   - Jooble API is the primary aggregator.
   - Greenhouse public job boards (approximately 30 Indian-hiring companies) serve as the second source.
   - Lever, Ashby, Careerjet, and Adzuna adapters are deferred unless requested.
   - Phase 1 gate target adjusted to at least 300 raw posts across 2 sources.
   - Definition of done requires 200+ unique valid fresher posts across 2 sources.

3. Repository Secrets:
   - Required repository secrets for GitHub Actions: JOOBLE_API_KEY, GROQ_API_KEY, SUPABASE_DB_URL.
   - Keys must never be committed to repository files or printed in logs.

4. Database Security and Row Level Security:
   - Row Level Security (RLS) enabled on all tables (runs, raw_posts, jobs, llm_calls) with zero policies.
   - Prevents unauthorized reads via PostgREST / public Data API.
   - Ingestion pipeline connects directly via Postgres owner role over the Supabase Session pooler (port 5432).

---

## 2026-11-19  Strict Taxonomy Alignment and tag_v3 Prompt Revision

1. Canonical Taxonomy Restoration:
   - Reverted role definitions and prompt keys to canonical taxonomy: `hr_recruitment`, `finance_banking`, and `operations_logistics`.
   - Removed temporary aliases (`human_resources`, `finance_accounting`, `operations_supply_chain`) from `Role` enum in `pipeline/llm/base.py`.
   - Enforced that `TagResult` strictly validates against canonical enums without coercion.

2. Validation Failure Protocol:
   - On out-of-enum output, the provider performs exactly one repair retry that explicitly restates the allowed lists for `role`, `city`, and `post_type`.
   - If repair also fails, the job record receives status `needs_review` with rule reason `invalid_llm_json`. Coercion or guessing is forbidden.

3. Database CHECK Constraints:
   - Confirmed and applied explicit CHECK constraints on the `jobs` table for `role`, `city`, and `post_type`.
   - Schema re-applied to Supabase database.

4. Prompt Versioning:
   - Introduced `pipeline/llm/prompts/tag_v3.txt` incorporating canonical role names. `tag_v1.txt` and `tag_v2.txt` remain frozen.

---

## 2026-11-19  tag_v4 Verbatim Definitions, Job Identity Migration, and Query Caching

1. Verbatim Role Definitions (tag_v4.txt):
   - Created `tag_v4.txt` using verbatim role definitions matching project specification.
   - Updated `config/taxonomy.yaml` with the identical definitions.
   - Preserved `tag_v1.txt`, `tag_v2.txt`, and `tag_v3.txt` as immutable historical versions.

2. Job Identity Migration:
   - Migrated `jobs` primary natural identity from volatile hash keys to `UNIQUE (source, source_id)`.
   - Repurposed `dedup_key` as a non-unique clustering attribute.
   - Deduplicated existing records while preserving all 440 tagged posts.
   - Bound deduplication master-pointer via `duplicate_of` to the canonical survivor.

3. Performance Optimization via Server-Side Caching:
   - Wrapped database access in Next.js `unstable_cache` (`revalidate: 300`) for `/api/jobs` and `getLastRefresh()`.
   - Ensured zero uncached database round trips on warm page visits.

---

## 2026-12-11  Jooble Link Freshness, Cross-Run Dedup Refresh, and Unseen Expiry

1. True Fetch Timestamp Tracking (`last_seen_at`):
   - `save_jobs()` previously set `last_seen_at = NOW()` on every `filter` stage run across the 7-day `raw_posts` retention window, inflating `last_seen_at` by up to 7 days after upstream removal.
   - `NormalizedJob` now carries `raw_posts.fetched_at`, and `save_jobs()` updates `last_seen_at` using `GREATEST(jobs.last_seen_at, COALESCE(EXCLUDED.last_seen_at, jobs.last_seen_at))`.

2. Cross-Run Duplicate URL Refresh:
   - Jooble periodically rotates listing `source_id`s and marks old `desc/<id>` / `away/<id>` URLs unavailable while keeping the role live under a new `source_id`.
   - `Deduplicator` now ranks same-cluster candidates preferring direct ATS (`greenhouse`) first, then newest `(fetched_at, posted_at)` before richness score.
   - `reconcile_cross_run_duplicates()` matches new survivors against existing `active`/`pending_tag` rows by `dedup_key`, marks rotated IDs as `duplicate`, and refreshes the existing active row's `url`, `posted_at`, `last_seen_at`, and `sources` (without overwriting direct `greenhouse` URLs with `jooble` URLs).

3. Source-Specific Unseen Expiry Window (Deviation from 14-day uniform rule):
   - Set `jooble_unseen_expire_days: 5` in `config/filters.yaml` while retaining `unseen_expire_days: 14` for Greenhouse boards and `max_age_days: 45` on `posted_at`.
   - `run_expire_and_prune()` also runs at the end of `TagManager.run_production_mode()` so newly promoted jobs older than 45 days do not remain active.
