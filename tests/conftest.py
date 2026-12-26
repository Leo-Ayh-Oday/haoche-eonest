"""Test bootstrap: force every test to use a throw-away SQLite DB and data dirs."""
from __future__ import annotations

import atexit
import os
import shutil
import sys
import tempfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

_TMP = Path(tempfile.mkdtemp(prefix="eonest-test-"))
os.environ["EONEST_DB"] = str(_TMP / "eonest.db")
os.environ["EONEST_STATIC"] = str(_TMP / "static")
os.environ["EONEST_LOG_DIR"] = str(_TMP / "logs")
os.environ["EONEST_APKDIR"] = str(_TMP / "apk")
os.environ["EONEST_ADMIN_USER"] = "testowner"
os.environ["EONEST_ADMIN_PASSWORD"] = "test-only-password-123456"
os.environ["EONEST_ENDPOINT"] = ""
os.environ.pop("EONEST_BACKUP", None)
os.environ.pop("EONEST_FALLBACK", None)

import core  # noqa: E402
import api_server  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402


@atexit.register
def _cleanup() -> None:
    shutil.rmtree(_TMP, ignore_errors=True)


@pytest.fixture(autouse=True)
def clean_database():
    for p in _TMP.glob("eonest.db*"):
        try:
            p.unlink()
        except OSError:
            pass
    core.init_db()
    with core.db() as conn:
        core.set_setting(conn, "register_open", "1")
        core.set_setting(conn, "mail_verify", "0")
    yield


@pytest.fixture
def client(clean_database):
    with TestClient(api_server.app) as c:
        yield c


def bearer(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


def register(client: TestClient, email: str, nickname: str = "测试", password: str = "password123") -> tuple[str, int]:
    r = client.post("/api/auth/register",
                    data={"email": email, "code": "", "password": password, "nickname": nickname})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body.get("ok") is True, body
    data = body["data"]
    return data["token"], int(data["user"]["id"])


def pair_users(client: TestClient, token_a: str, token_b: str) -> None:
    inbox = client.get("/api/ui/pair/inbox", headers=bearer(token_a)).json()
    assert inbox["ok"] is True
    code = inbox["data"]["pair_code"]
    r = client.post("/api/pair/request", headers=bearer(token_b), data={"code": code})
    assert r.status_code == 200 and r.json()["ok"] is True, r.text
    assert r.json()["data"]["paired"] is False
    incoming = client.get("/api/ui/pair/inbox", headers=bearer(token_a)).json()["data"]["incoming"]
    assert incoming
    rid = incoming[0]["id"]
    r = client.post("/api/pair/confirm", headers=bearer(token_a), data={"id": str(rid)})
    assert r.status_code == 200 and r.json()["ok"] is True, r.text
