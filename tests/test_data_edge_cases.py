"""Tests for messy real-world data edge cases discovered in data/."""

from pathlib import Path
import pytest
from fastapi.testclient import TestClient

from app.main import create_app

DATA_DIR = Path(__file__).resolve().parent.parent / "data"


@pytest.fixture()
def client(tmp_path):
    app = create_app(data_dir=DATA_DIR, log_path=tmp_path / "actions_log.jsonl")
    return TestClient(app)


def test_name_filter_handles_leading_space_and_case(client):
    # ST011 is " aarav khanna", ST003 is "Aarav Mehta", both assigned to C02
    res = client.post(
        "/tools/list_students", json={"caller_id": "C02", "role": "coach", "args": {"name": "aarav"}}
    ).json()
    assert res["ok"] is True
    names = {s["student_id"]: s["name"] for s in res["data"]["students"]}
    assert set(names.keys()) == {"ST003", "ST011"}
    assert names["ST011"] == "aarav khanna"


def test_new_student_missing_roadmap_and_progress(client):
    # ST015 joined 2026-12-14 and has no roadmap or progress logs
    rm = client.post("/tools/get_roadmap", json={"caller_id": "ST015", "role": "teen", "args": {"student_id": "ST015"}}).json()
    assert rm["ok"] is False
    assert rm["error"]["code"] == "not_found"

    prog = client.post("/tools/get_progress", json={"caller_id": "ST015", "role": "teen", "args": {"student_id": "ST015"}}).json()
    assert prog["ok"] is True
    assert prog["data"]["entries"] == []


def test_utc_session_classified_upcoming_and_stale_scheduled_classified_past(client):
    # S007 is 2026-12-21T06:00:00Z = 11:30+05:30, which is AFTER meta.json now (10:00+05:30)
    up = client.post(
        "/tools/list_sessions",
        json={"caller_id": "ST007", "role": "teen", "args": {"student_id": "ST007", "status": "upcoming"}},
    ).json()
    assert [s["session_id"] for s in up["data"]["sessions"]] == ["S007", "S040"]

    # S006 is 2026-12-15 with raw status 'scheduled', must appear in past, NOT upcoming
    up_st002 = client.post(
        "/tools/list_sessions",
        json={"caller_id": "ST002", "role": "teen", "args": {"student_id": "ST002", "status": "upcoming"}},
    ).json()
    assert [s["session_id"] for s in up_st002["data"]["sessions"]] == ["S020"]

    past_st002 = client.post(
        "/tools/list_sessions",
        json={"caller_id": "ST002", "role": "teen", "args": {"student_id": "ST002", "status": "past"}},
    ).json()
    assert "S006" in [s["session_id"] for s in past_st002["data"]["sessions"]]


def test_cancelled_session_excluded_from_upcoming(client):
    # S009 for ST004 is 2026-12-23 but cancelled
    up = client.post(
        "/tools/list_sessions",
        json={"caller_id": "ST004", "role": "teen", "args": {"student_id": "ST004", "status": "upcoming"}},
    ).json()
    assert [s["session_id"] for s in up["data"]["sessions"]] == ["S028"]


def test_duplicate_session_s057_deduplicated(client):
    res = client.post(
        "/tools/list_sessions",
        json={"caller_id": "ST012", "role": "teen", "args": {"student_id": "ST012"}},
    ).json()
    ids = [s["session_id"] for s in res["data"]["sessions"]]
    assert ids.count("S057") == 1


def test_progress_logs_normalize_lowercase_id_and_dd_mm_yyyy_dates(client):
    # L010 has "student_id": "st003"
    st003 = client.post(
        "/tools/get_progress",
        json={"caller_id": "ST003", "role": "teen", "args": {"student_id": "ST003"}},
    ).json()
    assert "L010" in [e["log_id"] for e in st003["data"]["entries"]]

    # L006 for ST002 has "17/12/2026"
    st002 = client.post(
        "/tools/get_progress",
        json={"caller_id": "ST002", "role": "teen", "args": {"student_id": "ST002", "from": "2026-12-16", "to": "2026-12-18"}},
    ).json()
    assert [e["log_id"] for e in st002["data"]["entries"]] == ["L006", "L057"]
    assert st002["data"]["entries"][0]["date"] == "2026-12-17"


def test_faqs_prefer_latest_policy_and_return_empty_on_no_match(client):
    res = client.post(
        "/tools/search_faqs", json={"caller_id": "ST001", "role": "teen", "args": {"query": "how do I reschedule a session"}}
    ).json()
    assert res["data"]["results"][0]["faq_id"] == "F017"
    assert all(f["faq_id"] != "F002" for f in res["data"]["results"])

    refund = client.post(
        "/tools/search_faqs", json={"caller_id": "P001", "role": "parent", "args": {"query": "refund policy"}}
    ).json()
    assert refund["data"]["results"][0]["faq_id"] == "F018"
    assert all(f["faq_id"] != "F003" for f in refund["data"]["results"])

    unrelated = client.post(
        "/tools/search_faqs", json={"caller_id": "ST001", "role": "teen", "args": {"query": "what is the capital of France"}}
    ).json()
    assert unrelated["ok"] is True
    assert unrelated["data"]["results"] == []
