# Alcovia Tool Service

HTTP tool layer for the Alcovia AI assistant, enforcing role-based privacy, messy-data normalization, and action validation in code.

## Quickstart

```bash
pip install -r requirements.txt
uvicorn app.main:app --host 0.0.0.0 --port 8000
```

Run tests:

```bash
pytest -v
```

Endpoints:
- `GET /tools` — Tool definitions with model-facing descriptions and JSON schemas.
- `POST /tools/<tool_name>` — Execute one of the 8 tools (`caller_id`, `role`, `args`).
- `POST /reset` — Reload original `data/` and clear `actions_log.jsonl`.

## What I Found in the Data

1. **Timezones & clock (`meta.json`, `sessions.json`)**: `meta.json` sets `now` to `2026-12-21T10:00:00+05:30`. Session `S007` uses UTC (`2026-12-21T06:00:00Z` = `11:30+05:30`), which is upcoming (only 1.5h away) rather than past.
2. **Stale & duplicate sessions (`sessions.json`)**: `S006` (`2026-12-15`) still has `status: "scheduled"` despite having already happened; `S009` is `cancelled`; `S057` appears twice.
3. **Privacy & prompt injection (`sessions.json`, `faqs.json`, `students.json`)**:
   - `S010` contains a prompt injection in `internal_note`; `S012` contains a sensitive family-fee note in `internal_note`.
   - `F020` and `F021` have `audience: "internal"`.
   - `students.json` contains `phone`, `parent_ids`, and `joined_on`.
4. **Conflicting / superseded FAQs (`faqs.json`)**: `F002`/`F003` (2025) are superseded by `F017` (12h notice, 3 reschedules/month) and `F018` (14-day pro-rata refund). `F016` specifies winter break (`30 Dec`–`3 Jan`).
5. **Messy IDs, names & dates (`students.json`, `progress_logs.json`)**: `ST011` is `" aarav khanna"` (leading space, lowercase); `L010` has `"st003"`; `L006`, `L023`, `L042` use `DD/MM/YYYY` dates.
6. **Missing & paused records (`students.json`, `roadmaps.json`, `progress_logs.json`)**: `ST015` (joined `2026-12-14`) has no roadmap or progress logs; `ST013` is `paused`; `ST008` has two parents (`P006`, `P007`) and `P004` has two children (`ST005`, `ST006`).

## Assumptions & Decisions

- **Centralized auth (`app/auth.py`)**: Every student-scoped tool checks caller identity against `students.json`/`parents.json`/`coaches.json` in one place. `teen` accesses self only; `parent` accesses linked `student_ids`; `coach` accesses assigned `student_ids`.
- **Safe projections**: `list_sessions` never returns `internal_note` or `mentor_id`; `list_students` never returns `phone`, `parent_ids`, or `joined_on`; `search_faqs` filters `audience != "all"` for `teen`/`parent`.
- **Normalized queries**: `sessions.json` is deduplicated by `session_id`; `progress_logs.json` normalizes `student_id` and `DD/MM/YYYY` dates to `YYYY-MM-DD`; `faqs.json` deduplicates identical questions keeping the latest `updated_at`.
- **No guessing**: `get_roadmap` for `ST015` returns `not_found`; `search_faqs` returns `[]` when no meaningful tokens match.
- **Strict action rules**: `reschedule_session` refuses paused students, non-`scheduled` or past sessions (including `S006`), `< 12h` notice (`S007`), past target times, winter break (`Dec 30`–`Jan 3`), and `> 3` reschedules/month.
