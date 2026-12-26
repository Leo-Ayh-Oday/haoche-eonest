"""Regression tests for情侣留言 routes, pairing isolation and grouping."""
from __future__ import annotations

import time

import core
from conftest import bearer, pair_users, register


def _message_count() -> int:
    with core.db() as conn:
        return core.one(conn, "SELECT COUNT(*) c FROM messages")["c"]


def _feedback_count() -> int:
    with core.db() as conn:
        return core.one(conn, "SELECT COUNT(*) c FROM feedback")["c"]


def test_message_route_writes_messages_not_feedback(client):
    ta, ua = register(client, "a@example.com", "阿甲")
    tb, ub = register(client, "b@example.com", "阿乙")
    pair_users(client, ta, tb)

    # 2 个字：旧代码会落到 feedback 并报“至少 5 个字”；修复后应作为合法留言写入 messages
    r = client.post("/api/ui/message", headers=bearer(ta), data={"content": "想你"})
    assert r.status_code == 200 and r.json() == {"ok": True}
    assert _message_count() == 1
    assert _feedback_count() == 0

    with core.db() as conn:
        row = core.one(conn, "SELECT pair_id, from_uid, content FROM messages")
        pid = core.pair_id_of(conn, ua)
    assert row["pair_id"] == pid
    assert pid.startswith("p") and len(pid) == 25
    assert pid != f"p{min(ua, ub)}"  # 不再是可预测的 p{min(uid)}
    assert row["from_uid"] == ua
    assert row["content"] == "想你"

    # 双方分别读到同一留言，mine 标记按各自视角计算
    da = client.get("/api/ui/messages?limit=6", headers=bearer(ta)).json()["data"]
    db = client.get("/api/ui/messages?limit=6", headers=bearer(tb)).json()["data"]
    assert da["days"][0]["items"][0]["content"] == "想你"
    assert da["days"][0]["items"][0]["mine"] is True
    assert db["days"][0]["items"][0]["content"] == "想你"
    assert db["days"][0]["items"][0]["mine"] is False
    assert "items" not in da  # 接口只返回 days 分组，前端轮询必须读 days


def test_feedback_route_still_writes_feedback_only(client):
    ta, _ = register(client, "feedback@example.com")
    r = client.post("/api/ui/feedback", headers=bearer(ta),
                    data={"kind": "bug", "content": "这里是一条正常的反馈内容", "contact": ""})
    assert r.status_code == 200 and r.json()["data"]["received"] is True
    assert _feedback_count() == 1
    assert _message_count() == 0


def test_empty_message_rejected_without_insert(client):
    ta, _ = register(client, "empty@example.com")
    r = client.post("/api/ui/message", headers=bearer(ta), data={"content": "   "})
    assert r.status_code == 400
    assert r.json()["ok"] is False
    assert "留言不能为空" in r.json()["error"]
    assert _message_count() == 0


def test_message_requires_login(client):
    r = client.post("/api/ui/message", data={"content": "hi"})
    assert r.status_code == 401
    assert _message_count() == 0


def test_messages_grouped_by_day_newest_first(client):
    ta, _ = register(client, "group@example.com")
    tb, _ = register(client, "group2@example.com")
    pair_users(client, ta, tb)

    assert client.post("/api/ui/message", headers=bearer(ta), data={"content": "今天"}).json()["ok"]
    with core.db() as conn:
        conn.execute("UPDATE messages SET created_at=?, content=? WHERE content=?",
                     (int(time.time()) - 86400, "昨天", "今天"))
    assert client.post("/api/ui/message", headers=bearer(ta), data={"content": "今天新"}).json()["ok"]

    data = client.get("/api/ui/messages?limit=6", headers=bearer(tb)).json()["data"]
    days = data["days"]
    assert len(days) == 2
    assert [d["count"] for d in days] == [1, 1]
    assert days[0]["items"][0]["content"] == "今天新"
    assert days[1]["items"][0]["content"] == "昨天"
    assert days[0]["date"] > days[1]["date"]
    assert data["dates"][0]["date"] == days[0]["date"]


def test_unpaired_user_has_own_space(client):
    ta, _ = register(client, "single@example.com")
    tb, _ = register(client, "single2@example.com")
    pair_users(client, ta, tb)
    assert client.post("/api/pair/unbind", headers=bearer(tb)).json()["ok"]

    # 解绑后双方都应回到单人空间，看不到原配对空间的消息
    assert client.get("/api/ui/messages?limit=6", headers=bearer(ta)).json()["data"]["days"] == []
    assert client.get("/api/ui/messages?limit=6", headers=bearer(tb)).json()["data"]["days"] == []
