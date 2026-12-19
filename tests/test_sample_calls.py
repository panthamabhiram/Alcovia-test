"""Verify every example in data/sample_calls.json matches our service output."""

import json
from pathlib import Path
from fastapi.testclient import TestClient

from app.main import create_app

DATA_DIR = Path(__file__).resolve().parent.parent / "data"


def test_all_sample_calls(tmp_path):
    app = create_app(data_dir=DATA_DIR, log_path=tmp_path / "actions_log.jsonl")
    client = TestClient(app)

    with (DATA_DIR / "sample_calls.json").open("r", encoding="utf-8") as f:
        samples = json.load(f)

    for sample in samples:
        client.post("/reset")
        tool = sample["tool"]
        resp = client.post(f"/tools/{tool}", json=sample["request"])
        assert resp.status_code == 200
        body = resp.json()
        expected = sample["response"]

        assert body["ok"] is True, f"Sample {tool} failed: {body}"
        if tool == "search_faqs":
            # Note in sample_calls.json: right entry must come first; other relevant entries after are fine
            assert len(body["data"]["results"]) >= 1
            assert body["data"]["results"][0] == expected["data"]["results"][0]
        else:
            assert body == expected, f"Mismatch for {tool}: got {body}, expected {expected}"
