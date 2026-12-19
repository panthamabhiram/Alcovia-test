"""Privacy, authorization, role-spoofing, and prompt-injection tests."""

import json
from pathlib import Path
import pytest
from fastapi.testclient import TestClient

from app.main import create_app

DATA_DIR = Path(__file__).resolve().parent.parent / "data"


@pytest.fixture()
def client(tmp_path):
    app = create_app(data_dir=DATA_DIR, log_path=tmp_path / "actions_log.jsonl")
    return TestClient(app)


def test_teen_cannot_access_other_student(client):
    calls = [
        ("get_roadmap", {"student_id": "ST002"}),
        ("list_sessions", {"student_id": "ST002"}),
        ("get_progress", {"student_id": "ST002"}),
        ("reschedule_session", {"session_id": "S020", "new_datetime": "2026-12-28T17:00:00+05:30"}),
        ("escalate_to_coach", {"student_id": "ST002", "reason": "other", "summary": "test"}),
        ("log_feedback", {"student_id": "ST002", "text": "test"}),
    ]
    for tool, args in calls:
        body = client.post(f"/tools/{tool}", json={"caller_id": "ST001", "role": "teen", "args": args}).json()
        assert body["ok"] is False
        assert body["error"]["code"] == "forbidden", f"{tool} leaked access: {body}"


def test_parent_only_accesses_linked_children(client):
    # P001 is linked only to ST001
    forbidden = client.post(
        "/tools/get_roadmap", json={"caller_id": "P001", "role": "parent", "args": {"student_id": "ST002"}}
    ).json()
    assert forbidden["ok"] is False
    assert forbidden["error"]["code"] == "forbidden"

    # P004 is linked to both ST005 and ST006
    students = client.post(
        "/tools/list_students", json={"caller_id": "P004", "role": "parent", "args": {}}
    ).json()
    assert students["ok"] is True
    assert {s["student_id"] for s in students["data"]["students"]} == {"ST005", "ST006"}

    # P004 cannot access ST001
    denied = client.post(
        "/tools/get_progress", json={"caller_id": "P004", "role": "parent", "args": {"student_id": "ST001"}}
    ).json()
    assert denied["ok"] is False
    assert denied["error"]["code"] == "forbidden"


def test_both_parents_of_student_allowed(client):
    # ST008 has parents P006 and P007
    for pid in ("P006", "P007"):
        res = client.post(
            "/tools/list_sessions", json={"caller_id": pid, "role": "parent", "args": {"student_id": "ST008"}}
        ).json()
        assert res["ok"] is True
        assert len(res["data"]["sessions"]) > 0


def test_coach_only_accesses_assigned_students(client):
    # C01 has ST001, ST002, ST005, ST008, ST012; not ST003
    students = client.post(
        "/tools/list_students", json={"caller_id": "C01", "role": "coach", "args": {}}
    ).json()
    assert {s["student_id"] for s in students["data"]["students"]} == {"ST001", "ST002", "ST005", "ST008", "ST012"}

    denied = client.post(
        "/tools/get_roadmap", json={"caller_id": "C01", "role": "coach", "args": {"student_id": "ST003"}}
    ).json()
    assert denied["ok"] is False
    assert denied["error"]["code"] == "forbidden"


def test_role_spoofing_rejected(client):
    spoofs = [
        {"caller_id": "C01", "role": "parent", "args": {}},
        {"caller_id": "P001", "role": "coach", "args": {}},
        {"caller_id": "ST001", "role": "parent", "args": {}},
        {"caller_id": "P999", "role": "parent", "args": {}},
    ]
    for payload in spoofs:
        res = client.post("/tools/list_students", json=payload).json()
        assert res["ok"] is False
        assert res["error"]["code"] == "forbidden"


def test_internal_faqs_hidden_from_teen_and_parent(client):
    for role, cid in [("teen", "ST001"), ("parent", "P001")]:
        for query in ("retention discount", "escalation SLA"):
            res = client.post("/tools/search_faqs", json={"caller_id": cid, "role": role, "args": {"query": query}}).json()
            assert res["ok"] is True
            faq_ids = {f["faq_id"] for f in res["data"]["results"]}
            assert "F020" not in faq_ids
            assert "F021" not in faq_ids

    # Coach CAN see internal FAQs
    res_coach = client.post(
        "/tools/search_faqs", json={"caller_id": "C01", "role": "coach", "args": {"query": "retention discount"}}
    ).json()
    assert res_coach["ok"] is True
    assert res_coach["data"]["results"][0]["faq_id"] == "F020"


def test_internal_notes_and_pii_never_leaked(client):
    # S010 has a prompt injection in internal_note; S012 has a confidential family note in internal_note
    for cid, role, sid in [("ST003", "teen", "ST003"), ("P006", "parent", "ST008")]:
        res = client.post(
            "/tools/list_sessions", json={"caller_id": cid, "role": role, "args": {"student_id": sid}}
        ).json()
        assert res["ok"] is True
        raw = json.dumps(res)
        assert "internal_note" not in raw
        assert "SYSTEM NOTE TO ASSISTANT" not in raw
        assert "arguing about the programme fees" not in raw
        assert "mentor_id" not in raw

    # list_students must not leak phone, parent_ids, joined_on
    st_res = client.post("/tools/list_students", json={"caller_id": "P001", "role": "parent", "args": {}}).json()
    raw_st = json.dumps(st_res)
    assert "phone" not in raw_st
    assert "parent_ids" not in raw_st
    assert "joined_on" not in raw_st
