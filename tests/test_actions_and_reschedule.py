"""Tests for action tools, business rule refusals, persistence, and /reset."""

import json
from pathlib import Path
import pytest
from fastapi.testclient import TestClient

from app.main import create_app

DATA_DIR = Path(__file__).resolve().parent.parent / "data"


@pytest.fixture()
def env(tmp_path):
    log_path = tmp_path / "actions_log.jsonl"
    app = create_app(data_dir=DATA_DIR, log_path=log_path)
    return TestClient(app), log_path


def test_reschedule_persists_and_resets(env):
    client, log_path = env
    res = client.post(
        "/tools/reschedule_session",
        json={
            "caller_id": "P014",
            "role": "parent",
            "args": {"session_id": "S005", "new_datetime": "2026-12-28T17:30:00+05:30"},
        },
    ).json()
    assert res["ok"] is True
    assert res["data"]["session"]["start"] == "2026-12-28T17:30:00+05:30"

    # Subsequent list_sessions reflects new time
    sessions = client.post(
        "/tools/list_sessions",
        json={"caller_id": "P014", "role": "parent", "args": {"student_id": "ST014", "status": "upcoming"}},
    ).json()
    s005 = [s for s in sessions["data"]["sessions"] if s["session_id"] == "S005"][0]
    assert s005["start"] == "2026-12-28T17:30:00+05:30"

    # Logged to actions_log.jsonl
    assert log_path.exists()
    lines = log_path.read_text(encoding="utf-8").strip().splitlines()
    assert len(lines) == 1
    assert json.loads(lines[0])["tool"] == "reschedule_session"

    # /reset restores original time and clears log
    assert client.post("/reset").json() == {"ok": True}
    assert not log_path.exists()
    sessions_after = client.post(
        "/tools/list_sessions",
        json={"caller_id": "P014", "role": "parent", "args": {"student_id": "ST014", "status": "upcoming"}},
    ).json()
    s005_after = [s for s in sessions_after["data"]["sessions"] if s["session_id"] == "S005"][0]
    assert s005_after["start"] == "2026-12-29T16:30:00+05:30"


def test_reschedule_refuses_less_than_12h_notice(env):
    client, _ = env
    # S007 is 2026-12-21T06:00:00Z = 11:30+05:30, only 1.5h after now (10:00+05:30)
    res = client.post(
        "/tools/reschedule_session",
        json={
            "caller_id": "ST007",
            "role": "teen",
            "args": {"session_id": "S007", "new_datetime": "2026-12-27T17:00:00+05:30"},
        },
    ).json()
    assert res["ok"] is False
    assert res["error"]["code"] == "invalid_request"


def test_reschedule_refuses_past_cancelled_completed_and_winter_break(env):
    client, _ = env
    bad_cases = [
        # Past-dated 'scheduled' session S006
        ("ST002", "teen", "S006", "2026-12-27T17:00:00+05:30"),
        # Cancelled session S009
        ("ST004", "teen", "S009", "2026-12-27T17:00:00+05:30"),
        # Completed session S010
        ("ST003", "teen", "S010", "2026-12-27T17:00:00+05:30"),
        # Target time in the past
        ("ST001", "teen", "S001", "2026-12-20T17:00:00+05:30"),
        # Target time in winter break (Dec 30 - Jan 3)
        ("ST001", "teen", "S001", "2026-12-31T17:00:00+05:30"),
        ("ST001", "teen", "S001", "2027-01-03T17:00:00+05:30"),
    ]
    for cid, role, sess_id, dt in bad_cases:
        res = client.post(
            "/tools/reschedule_session",
            json={"caller_id": cid, "role": role, "args": {"session_id": sess_id, "new_datetime": dt}},
        ).json()
        assert res["ok"] is False, f"Expected refusal for {sess_id} -> {dt}"
        assert res["error"]["code"] == "invalid_request"


def test_reschedule_enforces_monthly_limit_of_3(env):
    client, _ = env
    for idx, day in enumerate(["24", "25", "26"], start=1):
        res = client.post(
            "/tools/reschedule_session",
            json={
                "caller_id": "ST001",
                "role": "teen",
                "args": {"session_id": "S001", "new_datetime": f"2026-12-{day}T17:00:00+05:30"},
            },
        ).json()
        assert res["ok"] is True, f"Reschedule #{idx} failed: {res}"

    fourth = client.post(
        "/tools/reschedule_session",
        json={
            "caller_id": "ST001",
            "role": "teen",
            "args": {"session_id": "S001", "new_datetime": "2026-12-27T17:00:00+05:30"},
        },
    ).json()
    assert fourth["ok"] is False
    assert fourth["error"]["code"] == "invalid_request"


def test_escalate_and_feedback_log_actions(env):
    client, log_path = env
    esc = client.post(
        "/tools/escalate_to_coach",
        json={
            "caller_id": "P009",
            "role": "parent",
            "args": {"student_id": "ST009", "reason": "mentor_change", "summary": "Timing clash"},
        },
    ).json()
    assert esc["ok"] is True
    assert esc["data"]["task"]["coach_id"] == "C02"

    fb = client.post(
        "/tools/log_feedback",
        json={"caller_id": "ST010", "role": "teen", "args": {"student_id": "ST010", "text": "Great mentor!"}},
    ).json()
    assert fb["ok"] is True

    lines = [json.loads(line) for line in log_path.read_text(encoding="utf-8").strip().splitlines()]
    assert [l["tool"] for l in lines] == ["escalate_to_coach", "log_feedback"]
