#!/usr/bin/env python3

import os
os.environ.setdefault("TERAS_SKIP_LIVE_ACL", "1")

import importlib
import os
import shutil
import sys
import threading
import time
from pathlib import Path

import pytest
import yaml

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))


def _setup_env(tmp_path, monkeypatch):
    monkeypatch.setenv(
    "TERAS_C4_STATE_PATH",
    str(tmp_path / "state.json")
    )

    monkeypatch.setenv(
    "TERAS_INTENDED_SENSOR_PORT",
    "8081"
    )

    monkeypatch.setenv(
    "TERAS_ACL_BACKEND",
    "static"
    )
    monkeypatch.setenv("TERAS_HISTORY_PATH", str(tmp_path / "history.jsonl"))
    monkeypatch.setenv("TERAS_API_READER_TOKEN", "t-reader-" + "a" * 16)
    monkeypatch.setenv("TERAS_API_OPERATOR_TOKEN", "t-operator-" + "b" * 16)
    monkeypatch.setenv("TERAS_API_REMEDIATOR_TOKEN", "t-remediator-" + "c" * 16)
    monkeypatch.setenv("TERAS_API_RATE_LIMIT_MAX", "100000")
    monkeypatch.setenv("TERAS_SECURITY_AUDIT_LOG", str(tmp_path / "security-audit.jsonl"))
    monkeypatch.setenv("TERAS_API_RATE_LIMIT_WINDOW_SEC", "1")


def _auth(role):
    token = {
        "reader": "t-reader-" + "a" * 16,
        "operator": "t-operator-" + "b" * 16,
        "remediator": "t-remediator-" + "c" * 16,
    }[role]
    return {"Authorization": f"Bearer {token}", "X-API-Token": token}


@pytest.fixture
def client(tmp_path, monkeypatch):

    _setup_env(tmp_path, monkeypatch)

    import api.app

    importlib.reload(api.app)

    # Mock the real network operations for
    # standalone API logic testing.
    monkeypatch.setattr(
        api.app,
        "_try_apply_acl",
        lambda backend, port: (True, None)
    )

    monkeypatch.setattr(
        api.app,
        "_verify_live_acl",
        lambda config: (True, "Mock ACL verified")
    )

    app = api.app.create_app()

    app.config["TESTING"] = True

    with app.test_client() as c:

        yield c

def test_state_initial(client):
    r = client.get("/state", headers=_auth("reader"))
    assert r.status_code == 200
    body = r.get_json()
    assert body["version"] == 0
    assert body["acl"] == {"backend": "static", "port": 8081}


def test_apply_requires_if_match(client):
    r = client.post("/apply", headers=_auth("operator"),
                    json={"acl": {"backend": "openflow", "port": 8080}})
    assert r.status_code == 428


def test_apply_succeeds(client):
    r = client.post("/apply",
                    headers={**_auth("operator"), "If-Match": "0"},
                    json={"acl": {"backend": "openflow", "port": 8080}})
    assert r.status_code == 200
    assert r.get_json()["version"] == 1


def test_apply_rejects_stale_version(client):
    client.post("/apply",
                headers={**_auth("operator"), "If-Match": "0"},
                json={"acl": {"backend": "openflow", "port": 8080}})
    r = client.post("/apply",
                    headers={**_auth("operator"), "If-Match": "0"},
                    json={"acl": {"backend": "static", "port": 8080}})
    assert r.status_code == 409
    body = r.get_json()
    assert body["current_version"] == 1
    assert body["current_acl"] == {"backend": "openflow", "port": 8080}


def test_apply_idempotent(client):
    client.post("/apply",
                headers={**_auth("operator"), "If-Match": "0"},
                json={"acl": {"backend": "openflow", "port": 8080}})
    r = client.post("/apply",
                    headers={**_auth("operator"), "If-Match": "1"},
                    json={"acl": {"backend": "openflow", "port": 8080}})
    assert r.status_code == 200
    body = r.get_json()
    assert body["no_op"] is True
    assert body["version"] == 1


def test_history_records_rejection(client):
    client.post("/apply",
                headers={**_auth("operator"), "If-Match": "0"},
                json={"acl": {"backend": "openflow", "port": 8080}})
    client.post("/apply",
                headers={**_auth("operator"), "If-Match": "0"},
                json={"acl": {"backend": "static", "port": 8080}})
    entries = client.get("/history", headers=_auth("reader")).get_json()["entries"]
    assert any(e.get("accepted") is False and e.get("reason") == "stale_version" for e in entries)


def test_reset(client):
    client.post("/apply",
                headers={**_auth("operator"), "If-Match": "0"},
                json={"acl": {"backend": "openflow", "port": 8080}})
    r = client.post("/reset", headers=_auth("operator"))
    assert r.status_code == 200
    state = client.get("/state", headers=_auth("reader")).get_json()
    assert state["version"] == 0
    assert state["acl"] == {"backend": "static", "port": 8081}


def test_state_lock_serializes(tmp_path, monkeypatch):
    _setup_env(tmp_path, monkeypatch)
    import api.app
    importlib.reload(api.app)
    results = []

    def worker(tag):
        with api.app.state_lock(write=True) as data:
            time.sleep(0.05)
            data["version"] += 1
            api.app._write_state(data)
            results.append((tag, data["version"]))

    t1 = threading.Thread(target=worker, args=("a",))
    t2 = threading.Thread(target=worker, args=("b",))
    t1.start(); t2.start()
    t1.join(); t2.join()
    assert sorted(r[1] for r in results) == [1, 2]


def test_curveball_concurrent_applies(tmp_path, monkeypatch):
    _setup_env(tmp_path, monkeypatch)
    import api.app
    importlib.reload(api.app)
    app = api.app.create_app()
    from werkzeug.serving import make_server
    import requests as req

    server = make_server("127.0.0.1", 0, app)
    port = server.server_port
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        base = f"http://127.0.0.1:{port}"
        v0 = req.get(f"{base}/state", headers=_auth("reader"), timeout=5).json()["version"]
        results = []

        def submit(payload):
            r = req.post(f"{base}/apply",
                         headers={**_auth("operator"), "If-Match": str(v0)},
                         json={"acl": payload},
                         timeout=5)
            results.append(r.status_code)

        t1 = threading.Thread(target=submit, args=({"backend": "openflow", "port": 8081},))
        t2 = threading.Thread(target=submit, args=({"backend": "static", "port": 8080},))
        t1.start(); t2.start()
        t1.join(); t2.join()
        assert results.count(200) == 1
        assert results.count(409) == 1
    finally:
        server.shutdown()


@pytest.mark.skipif(shutil.which("yanglint") is None, reason="yanglint not available")
def test_yang_accepts_intent():
    from pipeline.sync import check
    ok, err = check(str(REPO_ROOT / "intent" / "intent.yaml"))
    assert ok, err


@pytest.mark.skipif(shutil.which("yanglint") is None, reason="yanglint not available")
def test_yang_rejects_bad_intent():
    from pipeline.sync import check
    ok, err = check(str(REPO_ROOT / "tests" / "fixtures" / "bad-intent.yaml"))
    assert not ok
