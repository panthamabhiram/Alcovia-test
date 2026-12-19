"""In-memory data store with normalization, deduplication, action logging, and reset."""

import json
import re
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

IST = ZoneInfo("Asia/Kolkata")


def parse_iso_datetime(value: str) -> datetime:
    """Parse an ISO-8601 datetime string with timezone (supports 'Z' and offsets)."""
    if not isinstance(value, str) or not value.strip():
        raise ValueError("Empty datetime string")
    raw = value.strip()
    if raw.endswith("Z"):
        raw = raw[:-1] + "+00:00"
    dt = datetime.fromisoformat(raw)
    if dt.tzinfo is None:
        raise ValueError("Datetime must include a timezone offset")
    return dt


def normalize_date_str(value: str) -> str:
    """Normalize YYYY-MM-DD or DD/MM/YYYY date strings into YYYY-MM-DD."""
    raw = value.strip()
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", raw):
        datetime.strptime(raw, "%Y-%m-%d")
        return raw
    if re.fullmatch(r"\d{2}/\d{2}/\d{4}", raw):
        dt = datetime.strptime(raw, "%d/%m/%Y")
        return dt.strftime("%Y-%m-%d")
    raise ValueError(f"Unrecognized date format: {value}")


class DataStore:
    """Loads synthetic operations data, normalizes messy records, and tracks state."""

    def __init__(self, data_dir: Path, log_path: Path) -> None:
        self.data_dir = data_dir
        self.log_path = log_path
        self.lock = threading.Lock()
        self.now: datetime = datetime.now(timezone.utc)
        self.students: dict[str, dict[str, Any]] = {}
        self.parents: dict[str, dict[str, Any]] = {}
        self.coaches: dict[str, dict[str, Any]] = {}
        self.roadmaps: dict[str, dict[str, Any]] = {}
        self.sessions: dict[str, dict[str, Any]] = {}
        self.progress_logs: list[dict[str, Any]] = []
        self.faqs: list[dict[str, Any]] = []
        self.reschedule_counts: dict[tuple[str, str], int] = {}
        self._task_counter = 0
        self._feedback_counter = 0
        self._load_baseline()
        self._replay_action_log()

    def _read_json(self, filename: str) -> Any:
        with (self.data_dir / filename).open("r", encoding="utf-8") as f:
            return json.load(f)

    def reset(self) -> None:
        """Restore the original dataset from disk and clear actions_log.jsonl."""
        with self.lock:
            self._load_baseline()
            if self.log_path.exists():
                self.log_path.unlink()

    def _load_baseline(self) -> None:
        """Load and normalize baseline data files from disk."""
        meta = self._read_json("meta.json")
        self.now = parse_iso_datetime(meta["now"])

        # Students: normalize name whitespace
        self.students = {}
        for s in self._read_json("students.json"):
            sid = s["student_id"].strip().upper()
            record = dict(s)
            record["student_id"] = sid
            record["name"] = record["name"].strip()
            self.students[sid] = record

        # Parents
        self.parents = {}
        for p in self._read_json("parents.json"):
            pid = p["parent_id"].strip().upper()
            record = dict(p)
            record["parent_id"] = pid
            self.parents[pid] = record

        # Coaches
        self.coaches = {}
        for c in self._read_json("coaches.json"):
            cid = c["coach_id"].strip().upper()
            record = dict(c)
            record["coach_id"] = cid
            self.coaches[cid] = record

        # Roadmaps
        self.roadmaps = {}
        for r in self._read_json("roadmaps.json"):
            sid = r["student_id"].strip().upper()
            record = dict(r)
            record["student_id"] = sid
            self.roadmaps[sid] = record

        # Sessions: deduplicate by session_id (e.g. S057 appears twice in sessions.json)
        self.sessions = {}
        for sess in self._read_json("sessions.json"):
            sess_id = sess["session_id"].strip().upper()
            if sess_id not in self.sessions:
                record = dict(sess)
                record["session_id"] = sess_id
                record["student_id"] = record["student_id"].strip().upper()
                self.sessions[sess_id] = record

        # Progress logs: normalize student_id case ('st003' -> 'ST003') and date ('DD/MM/YYYY' -> 'YYYY-MM-DD')
        self.progress_logs = []
        for entry in self._read_json("progress_logs.json"):
            record = dict(entry)
            record["student_id"] = record["student_id"].strip().upper()
            record["date"] = normalize_date_str(record["date"])
            self.progress_logs.append(record)

        # FAQs: deduplicate superseded entries with identical normalized questions, keeping newest updated_at
        faq_by_question: dict[str, dict[str, Any]] = {}
        for faq in self._read_json("faqs.json"):
            q_key = re.sub(r"\s+", " ", faq["question"].strip().lower())
            existing = faq_by_question.get(q_key)
            if existing is None or faq["updated_at"] > existing["updated_at"]:
                faq_by_question[q_key] = dict(faq)
        self.faqs = list(faq_by_question.values())

        # Action state reset
        self.reschedule_counts = {}
        self._task_counter = 0
        self._feedback_counter = 0

    def _replay_action_log(self) -> None:
        """Replay persisted actions_log.jsonl on startup so mutations survive restarts."""
        if not self.log_path.exists():
            return
        now_month = self.now.astimezone(IST).strftime("%Y-%m")
        with self.log_path.open("r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                entry = json.loads(line)
                tool = entry.get("tool")
                if tool == "reschedule_session":
                    sid = entry.get("session_id")
                    if sid in self.sessions:
                        self.sessions[sid]["start"] = entry["new_start"]
                    st_id = entry.get("student_id")
                    if st_id:
                        key = (st_id, now_month)
                        self.reschedule_counts[key] = self.reschedule_counts.get(key, 0) + 1
                elif tool == "escalate_to_coach":
                    self._task_counter += 1
                elif tool == "log_feedback":
                    self._feedback_counter += 1

    def next_task_id(self) -> str:
        self._task_counter += 1
        return f"T-{self._task_counter:04d}"

    def next_feedback_id(self) -> str:
        self._feedback_counter += 1
        return f"FB-{self._feedback_counter:04d}"

    def append_action_log(self, entry: dict[str, Any]) -> None:
        """Append a successful action record to actions_log.jsonl."""
        self.log_path.parent.mkdir(parents=True, exist_ok=True)
        payload = {"timestamp": self.now.isoformat(), **entry}
        with self.log_path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(payload, ensure_ascii=False) + "\n")
