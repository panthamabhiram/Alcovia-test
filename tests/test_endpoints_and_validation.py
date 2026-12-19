"""Tests for GET /tools schema endpoint and request validation."""

from pathlib import Path
import pytest
from fastapi.testclient import TestClient

from app.main import create_app

DATA_DIR = Path(__file__).resolve().parent.parent / "data"


@pytest.fixture()
def client(tmp_path):
    app = create_app(data_dir=DATA_DIR, log_path=tmp_path / "actions_log.jsonl")
    return TestClient(app)


def test_get_tools_lists_all_eight_tools(client):
    resp = client.get("/tools")
    assert resp.status_code == 200
    tools = resp.json()
    assert isinstance(tools, list)
    names = {t["name"] for t in tools}
    assert names == {
        "list_students",
        "get_roadmap",
        "list_sessions",
        "get_progress",
        "search_faqs",
        "reschedule_session",
        "escalate_to_coach",
        "log_feedback",
    }
    for t in tools:
        assert isinstance(t["description"], str) and len(t["description"]) > 20
        assert t["parameters"]["type"] == "object"


def test_unknown_tool_and_invalid_inputs(client):
    unknown = client.post("/tools/delete_student", json={"caller_id": "C01", "role": "coach", "args": {}}).json()
    assert unknown["ok"] is False
    assert unknown["error"]["code"] == "not_found"

    bad_status = client.post(
        "/tools/list_sessions",
        json={"caller_id": "ST001", "role": "teen", "args": {"student_id": "ST001", "status": "cancelled"}},
    ).json()
    assert bad_status["ok"] is False
    assert bad_status["error"]["code"] == "invalid_request"

    bad_dates = client.post(
        "/tools/get_progress",
        json={"caller_id": "ST001", "role": "teen", "args": {"student_id": "ST001", "from": "2026-12-10", "to": "2026-11-01"}},
    ).json()
    assert bad_dates["ok"] is False
    assert bad_dates["error"]["code"] == "invalid_request"

    naive_dt = client.post(
        "/tools/reschedule_session",
        json={"caller_id": "ST001", "role": "teen", "args": {"session_id": "S001", "new_datetime": "2026-12-28T17:00:00"}},
    ).json()
    assert naive_dt["ok"] is False
    assert naive_dt["error"]["code"] == "invalid_request"
