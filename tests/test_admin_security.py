"""Admin RBAC and destructive-clear regressions (isolated SQLite only)."""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

import admin_server
import core
from conftest import bearer, pair_users, register

OWNER = "testowner"
OWNER_PW = "test-only-password-123456"


@pytest.fixture
def admin_client(clean_database):
    with TestClient(admin_server.app) as c:
        yield c


def login_admin(client: TestClient, username: str, password: str):
    r = client.post("/admin/login", data={"username": username, "password": password},
                    follow_redirects=False)
    assert r.status_code == 303, r.text
    return r


def create_admin(owner: TestClient, username: str, role: str = "viewer",
                 password: str = "viewerpass123") -> int:
    r = owner.post("/admin/admins/new",
                   data={"username": username, "password": password, "role": role},
                   follow_redirects=False)
    assert r.status_code == 303
    with core.db() as conn:
        row = core.one(conn, "SELECT id, role FROM admins WHERE username=?", (username,))
    assert row is not None
    return int(row["id"]), row["role"]


def setting(key: str) -> str:
    with core.db() as conn:
        return core.one(conn, "SELECT value FROM settings WHERE key=?", (key,))["value"]


def test_viewer_is_read_only_and_cannot_escalate(client, admin_client):
    # owner 登录并创建 viewer
    login_admin(admin_client, OWNER, OWNER_PW)
    viewer_id, viewer_role = create_admin(admin_client, "viewer1", "viewer")
    assert viewer_role == "viewer"
    with core.db() as conn:
        owner = core.one(conn, "SELECT id, password_hash FROM admins WHERE role='owner'")
    owner_id = owner["id"]

    # API 侧创建一个普通用户，给 viewer 当写操作靶子
    user_token, user_id = register(client, "target@example.com")
    with core.db() as conn:
        core.set_setting(conn, "register_open", "0")

    viewer = TestClient(admin_server.app)
    login_admin(viewer, "viewer1", "viewerpass123")

    # 只读页面可看；管理页只显示自己的改密表单
    assert viewer.get("/admin").status_code == 200
    r = viewer.get("/admin/admins")
    assert r.status_code == 200
    assert "修改我自己的密码" in r.text
    assert "添加管理员" not in r.text
    assert OWNER not in r.text

    # 写操作全部 403，数据不变
    r = viewer.post(f"/admin/users/{user_id}/status", data={"status": "banned"},
                    follow_redirects=False)
    assert r.status_code == 403
    with core.db() as conn:
        assert core.one(conn, "SELECT status FROM users WHERE id=?", (user_id,))["status"] == "active"

    r = viewer.post("/admin/config/site", data={"app_name": "被篡改", "register_open": "1"},
                    follow_redirects=False)
    assert r.status_code == 403
    assert setting("register_open") == "0"
    assert setting("app_name") == "与安时册"

    r = viewer.post("/admin/admins/new",
                    data={"username": "eviladmin", "password": "evilpass123", "role": "admin"},
                    follow_redirects=False)
    assert r.status_code == 403
    with core.db() as conn:
        assert core.one(conn, "SELECT id FROM admins WHERE username='eviladmin'") is None

    r = viewer.post(f"/admin/admins/{owner_id}/reset",
                    data={"password": "taken-over-123"}, follow_redirects=False)
    assert r.status_code == 403
    with core.db() as conn:
        oh = core.one(conn, "SELECT password_hash FROM admins WHERE id=?", (owner_id,))["password_hash"]
    assert core.verify_password(OWNER_PW, oh)

    # viewer 可以改自己的密码（允许的写操作）
    r = viewer.post("/admin/password",
                    data={"old_password": "viewerpass123", "new_password": "viewerpass456"},
                    follow_redirects=False)
    assert r.status_code == 303
    with core.db() as conn:
        vh = core.one(conn, "SELECT password_hash FROM admins WHERE id=?", (viewer_id,))["password_hash"]
    assert core.verify_password("viewerpass456", vh)
    viewer.close()


def test_admin_cannot_manage_admins_or_reset_owner(client, admin_client):
    login_admin(admin_client, OWNER, OWNER_PW)
    admin_id, role = create_admin(admin_client, "ops1", "admin", "opspass123")
    assert role == "admin"
    with core.db() as conn:
        owner_id = core.one(conn, "SELECT id FROM admins WHERE role='owner'")["id"]

    ops = TestClient(admin_server.app)
    login_admin(ops, "ops1", "opspass123")

    # 普通 admin 可以改业务配置
    r = ops.post("/admin/config/site", data={"app_name": "新的名字", "register_open": "0"},
                 follow_redirects=False)
    assert r.status_code == 303
    assert setting("app_name") == "新的名字"

    # 但不能创建管理员、重置 owner、禁用/删除其他管理员
    for path, data in (
        ("/admin/admins/new", {"username": "ops2", "password": "opspass123", "role": "admin"}),
        (f"/admin/admins/{owner_id}/reset", {"password": "taken-over-123"}),
        (f"/admin/admins/{owner_id}/toggle", {}),
        (f"/admin/admins/{owner_id}/delete", {}),
        (f"/admin/admins/{admin_id}/delete", {}),
    ):
        r = ops.post(path, data=data, follow_redirects=False)
        assert r.status_code == 403, (path, r.status_code)
    with core.db() as conn:
        assert core.one(conn, "SELECT role FROM admins WHERE id=?", (owner_id,))["role"] == "owner"
        assert core.one(conn, "SELECT status FROM admins WHERE id=?", (owner_id,))["status"] == "active"
        oh = core.one(conn, "SELECT password_hash FROM admins WHERE id=?", (owner_id,))["password_hash"]
        assert core.one(conn, "SELECT id FROM admins WHERE username='ops2'") is None
    assert core.verify_password(OWNER_PW, oh)
    ops.close()


def test_owner_cannot_be_toggled_deleted_or_create_second_owner(admin_client):
    login_admin(admin_client, OWNER, OWNER_PW)
    with core.db() as conn:
        owner_id = core.one(conn, "SELECT id FROM admins WHERE role='owner'")["id"]

    _, role = create_admin(admin_client, "wouldbeowner", "owner", "ownerpass123")
    assert role == "admin"  # 非法角色被降为 admin，绝不产生第二个 owner

    for path in (f"/admin/admins/{owner_id}/toggle", f"/admin/admins/{owner_id}/delete"):
        r = admin_client.post(path, follow_redirects=False)
        assert r.status_code == 303
    with core.db() as conn:
        owners = core.rows(conn, "SELECT id,status FROM admins WHERE role='owner'")
        assert len(owners) == 1 and owners[0]["status"] == "active"


def test_clear_user_deletes_real_pair_space_and_keeps_account(client, admin_client):
    ta, ua = register(client, "clear-a@example.com", "甲")
    tb, ub = register(client, "clear-b@example.com", "乙")
    pair_users(client, ta, tb)
    assert client.get("/api/ui/bootstrap", headers=bearer(ta)).json()["ok"]

    assert client.post("/api/ui/message", headers=bearer(ta), data={"content": "准备被清"}).json()["ok"]
    assert client.post("/api/ui/anniversaries", headers=bearer(ta),
                       data={"title": "纪念日", "date": "2026-12-26"}).json()["ok"]
    assert client.post("/api/ui/record", headers=bearer(ta),
                       json={"content": "一条记录", "media": []}).json()["ok"]

    tables = ("diaries", "albums", "album_items", "anniversaries", "checks", "wishes",
              "posts", "messages", "watch_items", "tracks", "pair_profile", "locations",
              "listen_stats")
    with core.db() as conn:
        pid = core.pair_id_of(conn, ua)
        assert pid.startswith("p") and len(pid) == 25
        assert core.one(conn, "SELECT COUNT(*) c FROM pairs")["c"] == 1
        for t in ("messages", "anniversaries", "posts", "pair_profile"):
            assert core.one(conn, f"SELECT COUNT(*) c FROM {t} WHERE pair_id=?", (pid,))["c"] > 0

    login_admin(admin_client, OWNER, OWNER_PW)
    r = admin_client.post(f"/admin/users/{ua}/clear", follow_redirects=False)
    assert r.status_code == 303
    assert "msg=" in r.headers["location"]

    with core.db() as conn:
        assert core.one(conn, "SELECT COUNT(*) c FROM pairs")["c"] == 0
        assert core.one(conn, "SELECT id FROM users WHERE id=?", (ua,)) is not None
        assert core.one(conn, "SELECT COUNT(*) c FROM sessions WHERE uid=?", (ua,))["c"] == 0
        for t in tables:
            assert core.one(conn, f"SELECT COUNT(*) c FROM {t} WHERE pair_id=?", (pid,))["c"] == 0, t
        assert core.one(conn, "SELECT COUNT(*) c FROM post_likes")["c"] == 0
        assert core.one(conn, "SELECT COUNT(*) c FROM post_comments")["c"] == 0

    # 对方已回到 U{uid} 单人空间，旧共享留言不再可见
    assert client.get("/api/ui/messages?limit=10", headers=bearer(tb)).json()["data"]["days"] == []


def test_clear_unpaired_user_clears_own_space(client, admin_client):
    t, uid = register(client, "single-clear@example.com", "单人")
    assert client.post("/api/ui/record", headers=bearer(t),
                       json={"content": "单人记录", "media": []}).json()["ok"]
    pid = f"u{uid}"
    with core.db() as conn:
        assert core.one(conn, "SELECT COUNT(*) c FROM posts WHERE pair_id=?", (pid,))["c"] == 1

    login_admin(admin_client, OWNER, OWNER_PW)
    r = admin_client.post(f"/admin/users/{uid}/clear", follow_redirects=False)
    assert r.status_code == 303
    with core.db() as conn:
        assert core.one(conn, "SELECT id FROM users WHERE id=?", (uid,)) is not None
        assert core.one(conn, "SELECT COUNT(*) c FROM posts WHERE pair_id=?", (pid,))["c"] == 0
        assert core.one(conn, "SELECT COUNT(*) c FROM sessions WHERE uid=?", (uid,))["c"] == 0
