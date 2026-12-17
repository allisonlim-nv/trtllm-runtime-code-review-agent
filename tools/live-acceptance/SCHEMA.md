# Live-acceptance schema (v1)

**Schema version:** `1`  
**Frozen (primary labels):** 2026-12-16  
**Additive note (v1.author_feedback):** 2026-12-16 — `author_feedback.json` + optional tags; **primary label names/meanings unchanged**.  
**Rule:** Do not change **primary label** names or meanings after any scored outputs exist without bumping to a new schema version (`schema_version` in `registry.json` / `rates.json`). Additive stash fields and secondary tags may extend v1 while the enrolled registry is empty or when they do not redefine primary rates. If primary labels must change after scored data exists, bump `schema_version`.

## Unit of scoring

One **posted finding** = one harness review comment that was actually published on a PR (row in that PR’s `findings.json`).

Arm 2 rates are over **posted** findings only — not unpublished gated candidates.

## Enrollment source (intake)

`enroll.py --pr <URL|#N>` is enough. Default intake is read-only `gh api`:

- `GET repos/{owner}/{repo}/pulls/{n}/comments`
- `GET repos/{owner}/{repo}/pulls/{n}/reviews`

### Comment filter (when not using `--posting` / `--findings`)

| Step | Rule |
|------|------|
| 1 | Top-level review comments only (skip `in_reply_to_id` replies). |
| 2 | Optional `--author LOGIN` keeps only that poster. |
| 3 | If any remaining body starts with the harness marker `**[question]**` (POSTING history for this harness), keep **only** those. |
| 4 | Else keep **all** remaining top-level comments; labels stay `pending` until humans narrow. |

Overrides: `--posting` (parse POSTING.md candidate rows), `--findings` (pre-built JSON), `--comments` (path recorded in `meta.json` only).

GitHub-sourced `finding_id` values are `gh-<github_comment_id>`. `meta.json` may include `findings_source` and `filter_mode` (additive; does not change primary labels).

## Labels (exactly one per finding) — primary, frozen

| Label | Meaning |
|-------|---------|
| `fix_landed` | Author (or follow-up commit on the PR) addressed the finding with a real code/test/doc change. Prefer evidence: reply + diff, or clear “fixed in …” with a commit. |
| `author_agreed_wontfix` | Author agrees the issue is real but declines to change this PR (won’t-fix / follow-up / out of scope). |
| `author_disputed` | Author rejects the finding (incorrect, N/A, or intentional). |
| `ignored_stale` | No substantive author reply; thread went stale or PR merged/closed without engagement on this item. |
| `superseded` | Finding no longer applies (code moved, tip remapped away, duplicate of another posted item, or PR abandoned for reasons unrelated to the finding). |
| `pending` | Not yet labeled; insufficient evidence. **Default for new enrollments.** |

Do **not** invent `fix_landed` without thread or commit evidence. `isResolved` alone is not ground truth for `fix_landed`.

## Primary rates (printed by `score.py`)

- `fix_landed / posted`
- `(fix_landed + author_agreed_wontfix) / posted`
- `pending` count (and pending / posted)

Denominator `posted` = count of findings in enrolled PRs (all labels including `pending`).

## Author feedback stash (per finding) — secondary

Sibling file `author_feedback.json` (not mixed into primary rates). Purpose: keep what the author **actually said** so later analysis can judge “too many nits”, tone, category mix, etc.

Per `finding_id`:

| Field | Required | Meaning |
|-------|----------|---------|
| `author_reply_quote` | yes (may be `""`) | Verbatim body of the first substantive author reply, or best excerpt if truncated; empty when no author reply yet |
| `author_reply_url` | yes (may be `""`) | HTML URL of that reply comment |
| `author_reply_comment_id` | yes (may be `""`) | GitHub review-comment id |
| `author_login` | yes (may be `""`) | GitHub login of the reply author |
| `reply_summary` | optional | One-line human/agent paraphrase |
| `tags` | optional | Free tags (see below); default `[]` |
| `status` | yes | `pending` (no author reply stashed) or `has_reply` |
| `fetched_at` | optional | ISO time when refresh last wrote the quote |

`refresh.py` fills quote / url / id / login / status from threads automatically. It **preserves** existing non-empty `reply_summary` and `tags` on re-refresh. Empty/`pending` when no non-poster reply exists.

### Optional tags (secondary; not primary rates)

Documented vocabulary (multi-select allowed). New tags may be added later without a schema bump; prefer these when applicable:

| Tag | Intent |
|-----|--------|
| `nit` | Polish / style / noise; weak accept signal |
| `real_bug` | Author treated as a real defect or accepted a fix |
| `docs` | Documentation / comment / warning text |
| `test` | Test coverage / assertion / flake concern |
| `misunderstanding` | Author says the finding misread the code |
| `out_of_scope` | Valid but not for this PR / deferred |

Tag frequencies appear in `ROLLUP.md` / `rates.json` as a **secondary** section only.

## Other secondary notes

- Time to first author reply
- Whether the tip still applies
- Thread resolved flag from GitHub (informational only)

## Files per enrolled PR

Directory: `prs/<owner>__<repo>__<n>/`

| File | Role |
|------|------|
| `meta.json` | PR identity, enrollment source, review ids, artifact paths |
| `findings.json` | Posted items (`finding_id`, path, line, title, github comment/review ids) |
| `labels.json` | Map `finding_id` → `{ "label", "evidence", "labeled_by", "labeled_at" }` |
| `author_feedback.json` | Map `finding_id` → author reply stash (quote, url, tags, …) |
| `thread_cache.json` | Optional read-only GitHub pull (review comments + replies) |

## Registry

Root `registry.json` lists enrolled PRs, `schema_version`, and paths.
