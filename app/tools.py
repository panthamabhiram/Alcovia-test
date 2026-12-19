"""Tool schemas (GET /tools) and implementations for all 8 Alcovia tools."""

import re
from datetime import datetime, timedelta
from typing import Any, Callable

from .auth import authorize_student, get_authorized_student_ids
from .schemas import ToolError
from .store import IST, DataStore, parse_iso_datetime

STOP_WORDS = {
    "a", "an", "and", "are", "as", "at", "be", "by", "can", "do", "does",
    "for", "from", "get", "how", "i", "if", "in", "is", "it", "my", "of",
    "on", "or", "our", "the", "there", "this", "to", "what", "when", "where",
    "which", "who", "will", "with", "you", "your",
}

SYNONYM_MAP = {
    "rescheduling": "reschedule",
    "rescheduled": "reschedule",
    "reschedules": "reschedule",
    "sessions": "session",
    "refunds": "refund",
    "refunded": "refund",
    "payments": "payment",
    "paying": "payment",
    "pay": "payment",
    "discounts": "discount",
    "workshops": "workshop",
    "hours": "hour",
    "mentors": "mentor",
    "coaches": "coach",
    "parents": "parent",
    "students": "student",
    "months": "month",
    "monthly": "month",
    "weeks": "week",
    "weekly": "week",
    "days": "day",
    "certificates": "certificate",
    "applications": "application",
    "universities": "university",
    "pausing": "pause",
    "paused": "pause",
    "cancelling": "cancel",
    "cancelled": "cancel",
    "escalations": "escalation",
    "escalate": "escalation",
    "holidays": "break",
    "holiday": "break",
    "vacation": "break",
    "christmas": "winter",
}


def _tokenize(text: str) -> list[str]:
    words = re.findall(r"[a-z0-9]+", text.lower())
    return [SYNONYM_MAP.get(w, w) for w in words]


def _format_session(s: dict[str, Any]) -> dict[str, Any]:
    """Return family-safe session fields, omitting internal_note and mentor_id."""
    return {
        "session_id": s["session_id"],
        "student_id": s["student_id"],
        "type": s["type"],
        "mentor_name": s["mentor_name"],
        "start": s["start"],
        "duration_min": s["duration_min"],
        "status": s["status"],
        "summary": s.get("summary_for_family") or None,
    }


MAX_TEXT_LENGTH = 2000


def _reject_unknown_args(args: dict[str, Any], allowed_keys: set[str]) -> None:
    unknown = sorted(set(args.keys()) - allowed_keys)
    if unknown:
        raise ToolError("invalid_request", f"Unknown argument(s): {', '.join(unknown)}.")


def _require_non_empty_str(args: dict[str, Any], key: str, max_len: int | None = None) -> str:
    val = args.get(key)
    if not isinstance(val, str) or not val.strip():
        raise ToolError("invalid_request", f"'{key}' is required and must be a non-empty string.")
    cleaned = val.strip()
    if max_len is not None and len(cleaned) > max_len:
        raise ToolError("invalid_request", f"'{key}' exceeds maximum length of {max_len} characters.")
    return cleaned


def _validate_yyyy_mm_dd(value: Any, field: str) -> str:
    if not isinstance(value, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value.strip()):
        raise ToolError("invalid_request", f"'{field}' must be a valid date in YYYY-MM-DD format.")
    cleaned = value.strip()
    try:
        datetime.strptime(cleaned, "%Y-%m-%d")
    except ValueError as exc:
        raise ToolError("invalid_request", f"'{field}' is not a valid calendar date: {cleaned}.") from exc
    return cleaned


def tool_list_students(store: DataStore, caller_id: str, role: str, args: dict[str, Any]) -> dict[str, Any]:
    _reject_unknown_args(args, {"name"})
    name_filter = args.get("name")
    if name_filter is not None and not isinstance(name_filter, str):
        raise ToolError("invalid_request", "'name' must be a string if provided.")

    allowed_ids = sorted(get_authorized_student_ids(store, caller_id, role))
    query = name_filter.strip().lower() if isinstance(name_filter, str) and name_filter.strip() else None

    students = []
    for sid in allowed_ids:
        s = store.students[sid]
        if query and query not in s["name"].lower():
            continue
        students.append({
            "student_id": s["student_id"],
            "name": s["name"],
            "grade": s["grade"],
            "coach_id": s["coach_id"],
            "status": s["status"],
        })
    return {"students": students}


def tool_get_roadmap(store: DataStore, caller_id: str, role: str, args: dict[str, Any]) -> dict[str, Any]:
    _reject_unknown_args(args, {"student_id"})
    student_id = authorize_student(store, caller_id, role, args.get("student_id"))
    roadmap = store.roadmaps.get(student_id)
    if roadmap is None:
        raise ToolError("not_found", f"No roadmap found for student '{student_id}'.")
    return {
        "student_id": roadmap["student_id"],
        "updated_at": roadmap["updated_at"],
        "goals": roadmap["goals"],
    }


def tool_list_sessions(store: DataStore, caller_id: str, role: str, args: dict[str, Any]) -> dict[str, Any]:
    _reject_unknown_args(args, {"student_id", "status"})
    student_id = authorize_student(store, caller_id, role, args.get("student_id"))
    status_filter = args.get("status")
    if status_filter is not None and status_filter not in ("upcoming", "past"):
        raise ToolError("invalid_request", "'status' must be 'upcoming', 'past', or omitted.")

    matched: list[tuple[datetime, dict[str, Any]]] = []
    for sess in store.sessions.values():
        if sess["student_id"] != student_id:
            continue
        start_dt = parse_iso_datetime(sess["start"])
        if status_filter == "upcoming":
            if start_dt < store.now or sess["status"] != "scheduled":
                continue
        elif status_filter == "past":
            if start_dt >= store.now:
                continue
        matched.append((start_dt, sess))

    matched.sort(key=lambda item: (item[0], item[1]["session_id"]))
    return {"sessions": [_format_session(sess) for _, sess in matched]}


def tool_get_progress(store: DataStore, caller_id: str, role: str, args: dict[str, Any]) -> dict[str, Any]:
    _reject_unknown_args(args, {"student_id", "from", "to"})
    student_id = authorize_student(store, caller_id, role, args.get("student_id"))
    from_date = _validate_yyyy_mm_dd(args["from"], "from") if args.get("from") is not None else None
    to_date = _validate_yyyy_mm_dd(args["to"], "to") if args.get("to") is not None else None

    if from_date and to_date and from_date > to_date:
        raise ToolError("invalid_request", "'from' date cannot be after 'to' date.")

    entries = []
    for entry in store.progress_logs:
        if entry["student_id"] != student_id:
            continue
        if from_date and entry["date"] < from_date:
            continue
        if to_date and entry["date"] > to_date:
            continue
        entries.append({
            "log_id": entry["log_id"],
            "student_id": entry["student_id"],
            "date": entry["date"],
            "text": entry["text"],
        })

    entries.sort(key=lambda e: (e["date"], e["log_id"]))
    return {"entries": entries}


def tool_search_faqs(store: DataStore, caller_id: str, role: str, args: dict[str, Any]) -> dict[str, Any]:
    _reject_unknown_args(args, {"query"})
    query = _require_non_empty_str(args, "query")
    q_lower = query.lower()
    q_tokens = _tokenize(query)
    meaningful_q_tokens = [t for t in q_tokens if t not in STOP_WORDS]

    if not q_tokens:
        return {"results": []}

    scored: list[tuple[float, str, dict[str, Any]]] = []
    for faq in store.faqs:
        # Privacy: internal FAQs are only visible to coaches
        if faq.get("audience") != "all" and role != "coach":
            continue

        faq_q_lower = faq["question"].lower()
        q_words = set(_tokenize(faq["question"]))
        a_words = set(_tokenize(faq["answer"]))
        c_words = set(_tokenize(faq.get("category", "")))

        score = 0.0
        meaningful_hits = 0

        if q_lower in faq_q_lower:
            score += 10.0
            meaningful_hits += 1

        for tok in meaningful_q_tokens:
            if tok in q_words:
                score += 3.0
                meaningful_hits += 1
            elif tok in a_words:
                score += 1.5
                meaningful_hits += 1
            elif tok in c_words:
                score += 1.0
                meaningful_hits += 1

        if meaningful_q_tokens:
            if meaningful_hits == 0:
                continue
        else:
            # Query only had stop words (e.g. "what is it"); require exact substring
            if q_lower not in faq_q_lower and q_lower not in faq["answer"].lower():
                continue

        scored.append((score, faq["updated_at"], faq))

    scored.sort(key=lambda item: (-item[0], -int(item[1].replace("-", "")), item[2]["faq_id"]))
    results = [
        {
            "faq_id": faq["faq_id"],
            "question": faq["question"],
            "answer": faq["answer"],
            "updated_at": faq["updated_at"],
        }
        for _, _, faq in scored
    ]
    return {"results": results}


def tool_reschedule_session(store: DataStore, caller_id: str, role: str, args: dict[str, Any]) -> dict[str, Any]:
    _reject_unknown_args(args, {"session_id", "new_datetime"})
    session_id = _require_non_empty_str(args, "session_id").upper()
    new_dt_raw = _require_non_empty_str(args, "new_datetime")

    with store.lock:
        sess = store.sessions.get(session_id)
        if sess is None:
            raise ToolError("not_found", f"Session '{session_id}' not found.")

        student_id = authorize_student(store, caller_id, role, sess["student_id"])
        student = store.students[student_id]

        if student["status"] != "active":
            raise ToolError("invalid_request", f"Cannot reschedule session for student '{student_id}' with status '{student['status']}'.")

        if sess["status"] != "scheduled":
            raise ToolError("invalid_request", f"Session '{session_id}' has status '{sess['status']}' and cannot be rescheduled.")

        old_start_dt = parse_iso_datetime(sess["start"])
        if old_start_dt <= store.now:
            raise ToolError("invalid_request", f"Session '{session_id}' is in the past and cannot be rescheduled.")

        if (old_start_dt - store.now) < timedelta(hours=12):
            raise ToolError(
                "invalid_request",
                "Sessions can only be rescheduled with at least 12 hours' notice.",
            )

        try:
            new_dt = parse_iso_datetime(new_dt_raw)
        except ValueError as exc:
            raise ToolError(
                "invalid_request",
                f"Invalid 'new_datetime': {exc}. Provide an ISO-8601 datetime with timezone (e.g. 2026-12-28T17:30:00+05:30).",
            ) from exc

        if new_dt <= store.now:
            raise ToolError("invalid_request", "Cannot reschedule a session to a time in the past.")

        new_ist = new_dt.astimezone(IST)
        if (new_ist.month == 12 and new_ist.day >= 30) or (new_ist.month == 1 and new_ist.day <= 3):
            raise ToolError(
                "invalid_request",
                "Cannot reschedule during the winter break (30 December to 3 January).",
            )

        now_month = store.now.astimezone(IST).strftime("%Y-%m")
        month_key = (student_id, now_month)
        if store.reschedule_counts.get(month_key, 0) >= 3:
            raise ToolError(
                "invalid_request",
                f"Student '{student_id}' has reached the maximum of 3 reschedules this month.",
            )

        old_start_str = sess["start"]
        new_start_str = new_ist.isoformat()
        sess["start"] = new_start_str
        store.reschedule_counts[month_key] = store.reschedule_counts.get(month_key, 0) + 1

        store.append_action_log({
            "tool": "reschedule_session",
            "caller_id": caller_id,
            "role": role,
            "student_id": student_id,
            "session_id": session_id,
            "old_start": old_start_str,
            "new_start": new_start_str,
        })

        return {"session": _format_session(sess)}


def tool_escalate_to_coach(store: DataStore, caller_id: str, role: str, args: dict[str, Any]) -> dict[str, Any]:
    _reject_unknown_args(args, {"student_id", "reason", "summary"})
    student_id = authorize_student(store, caller_id, role, args.get("student_id"))
    reason = _require_non_empty_str(args, "reason", max_len=200)
    summary = _require_non_empty_str(args, "summary", max_len=MAX_TEXT_LENGTH)

    with store.lock:
        coach_id = store.students[student_id]["coach_id"]
        task_id = store.next_task_id()

        store.append_action_log({
            "tool": "escalate_to_coach",
            "caller_id": caller_id,
            "role": role,
            "task_id": task_id,
            "student_id": student_id,
            "coach_id": coach_id,
            "reason": reason,
            "summary": summary,
        })

    return {
        "task": {
            "task_id": task_id,
            "student_id": student_id,
            "coach_id": coach_id,
            "reason": reason,
        }
    }


def tool_log_feedback(store: DataStore, caller_id: str, role: str, args: dict[str, Any]) -> dict[str, Any]:
    _reject_unknown_args(args, {"student_id", "text"})
    student_id = authorize_student(store, caller_id, role, args.get("student_id"))
    text = _require_non_empty_str(args, "text", max_len=MAX_TEXT_LENGTH)

    with store.lock:
        feedback_id = store.next_feedback_id()

        store.append_action_log({
            "tool": "log_feedback",
            "caller_id": caller_id,
            "role": role,
            "feedback_id": feedback_id,
            "student_id": student_id,
            "text": text,
        })

    return {
        "feedback": {
            "feedback_id": feedback_id,
            "student_id": student_id,
        }
    }


TOOL_HANDLERS: dict[str, Callable[[DataStore, str, str, dict[str, Any]], dict[str, Any]]] = {
    "list_students": tool_list_students,
    "get_roadmap": tool_get_roadmap,
    "list_sessions": tool_list_sessions,
    "get_progress": tool_get_progress,
    "search_faqs": tool_search_faqs,
    "reschedule_session": tool_reschedule_session,
    "escalate_to_coach": tool_escalate_to_coach,
    "log_feedback": tool_log_feedback,
}

TOOL_DEFINITIONS: list[dict[str, Any]] = [
    {
        "name": "list_students",
        "description": (
            "List the students that the authenticated caller is authorized to view or act for "
            "(a teen sees only themselves; a parent sees their linked children; a coach sees their assigned students). "
            "Call this first when you need a student_id from a name, or when a parent/coach may have multiple students. "
            "Returns student_id, name, grade, coach_id, and status."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "name": {
                    "type": "string",
                    "description": "Optional case-insensitive substring filter on the student's full name.",
                }
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "get_roadmap",
        "description": (
            "Retrieve a student's personal roadmap, including goals, milestones, statuses (done, in_progress, not_started), "
            "and due dates. Requires an authorized student_id. Returns not_found if the student does not yet have a roadmap."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "student_id": {
                    "type": "string",
                    "description": "The student's unique ID (e.g. 'ST001').",
                }
            },
            "required": ["student_id"],
            "additionalProperties": False,
        },
    },
    {
        "name": "list_sessions",
        "description": (
            "List mentor sessions for an authorized student, sorted earliest first. "
            "Use status='upcoming' for future scheduled sessions, status='past' for sessions before the current time, "
            "or omit status to return all sessions (including cancelled). "
            "Returns family-safe summaries; internal mentor notes are never exposed."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "student_id": {
                    "type": "string",
                    "description": "The student's unique ID (e.g. 'ST001').",
                },
                "status": {
                    "type": "string",
                    "enum": ["upcoming", "past"],
                    "description": "Optional filter: 'upcoming' (scheduled future sessions) or 'past' (sessions before now).",
                },
            },
            "required": ["student_id"],
            "additionalProperties": False,
        },
    },
    {
        "name": "get_progress",
        "description": (
            "Retrieve dated progress log entries for an authorized student, sorted earliest first. "
            "Optionally filter by inclusive 'from' and 'to' dates (YYYY-MM-DD). "
            "Returns an empty list if no entries fall in the requested range."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "student_id": {
                    "type": "string",
                    "description": "The student's unique ID (e.g. 'ST001').",
                },
                "from": {
                    "type": "string",
                    "format": "date",
                    "description": "Optional inclusive start date in YYYY-MM-DD format.",
                },
                "to": {
                    "type": "string",
                    "format": "date",
                    "description": "Optional inclusive end date in YYYY-MM-DD format.",
                },
            },
            "required": ["student_id"],
            "additionalProperties": False,
        },
    },
    {
        "name": "search_faqs",
        "description": (
            "Search Alcovia program FAQs using natural-language keywords or questions. "
            "Returns the most relevant and up-to-date FAQ entries permitted for the caller's role "
            "(internal coach-only FAQs are automatically excluded for teens and parents). "
            "Returns an empty list if no FAQ answers the query."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "query": {
                    "type": "string",
                    "description": "Natural-language search query (e.g. 'how long is a mentor session').",
                }
            },
            "required": ["query"],
            "additionalProperties": False,
        },
    },
    {
        "name": "reschedule_session",
        "description": (
            "Move an upcoming scheduled session to a new date and time for an authorized active student. "
            "Enforces policy rules: requires at least 12 hours' notice before the existing session, "
            "refuses cancelled/past sessions or paused students, refuses times in the past or during winter break (Dec 30 - Jan 3), "
            "and enforces a limit of 3 reschedules per student per month. Logs the action."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "session_id": {
                    "type": "string",
                    "description": "The session ID to reschedule (e.g. 'S005').",
                },
                "new_datetime": {
                    "type": "string",
                    "format": "date-time",
                    "description": "New start time as an ISO-8601 datetime with timezone offset (e.g. '2026-12-28T17:30:00+05:30').",
                },
            },
            "required": ["session_id", "new_datetime"],
            "additionalProperties": False,
        },
    },
    {
        "name": "escalate_to_coach",
        "description": (
            "Create a follow-up task for an authorized student's assigned guidance coach "
            "(e.g., for mentor changes, programme pauses, or sensitive issues). "
            "Logs the escalation and returns the created task with task_id and coach_id."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "student_id": {
                    "type": "string",
                    "description": "The student's unique ID (e.g. 'ST009').",
                },
                "reason": {
                    "type": "string",
                    "description": "Short category or reason code (e.g. 'mentor_change', 'programme_pause', 'support_request').",
                },
                "summary": {
                    "type": "string",
                    "description": "Clear, concise summary of what the coach needs to know and act on.",
                },
            },
            "required": ["student_id", "reason", "summary"],
            "additionalProperties": False,
        },
    },
    {
        "name": "log_feedback",
        "description": (
            "Record feedback or a complaint about the Alcovia program on behalf of an authorized student. "
            "Logs the feedback entry and returns feedback_id and student_id."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "student_id": {
                    "type": "string",
                    "description": "The student's unique ID (e.g. 'ST010').",
                },
                "text": {
                    "type": "string",
                    "description": "The feedback or complaint text to record.",
                },
            },
            "required": ["student_id", "text"],
            "additionalProperties": False,
        },
    },
]
