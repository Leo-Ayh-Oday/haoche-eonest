"""Pair-space isolation: random per-pair keys, same-pair restore, no cross-partner reuse."""
from __future__ import annotations

import core
from conftest import bearer, pair_users, register


def _pid(uid: int) -> str:
    with core.db() as conn:
        return core.pair_id_of(conn, uid)


def _texts(client, token: str) -> list[str]:
    data = client.get("/api/ui/messages?limit=50", headers=bearer(token)).json()["data"]
    return [it["content"] for day in data["days"] for it in day["items"]]


def _send(client, token: str, text: str) -> None:
    r = client.post("/api/ui/message", headers=bearer(token), data={"content": text})
    assert r.status_code == 200 and r.json()["ok"], r.text


def _unbind(client, token: str) -> None:
    r = client.post("/api/pair/unbind", headers=bearer(token))
    assert r.status_code == 200 and r.json()["ok"], r.text


def test_pair_space_is_random_and_never_leaks_to_another_partner(client):
    ta, ua = register(client, "iso-a@example.com", "甲")
    tb, ub = register(client, "iso-b@example.com", "乙")
    tc, uc = register(client, "iso-c@example.com", "丙")

    pair_users(client, ta, tb)
    pid_ab = _pid(ua)
    assert pid_ab == _pid(ub)
    assert pid_ab.startswith("p") and len(pid_ab) == 25
    assert pid_ab != f"p{min(ua, ub)}"  # 不允许再从 UID 推导
    _send(client, ta, "甲乙之间的秘密")

    _unbind(client, tb)
    assert _texts(client, ta) == []
    assert _texts(client, tb) == []

    # 甲和丙配对：必须得到全新空间，看不到甲乙历史
    pair_users(client, ta, tc)
    pid_ac = _pid(ua)
    assert pid_ac != pid_ab
    assert pid_ac == _pid(uc)
    assert _texts(client, ta) == []
    assert _texts(client, tc) == []
    _send(client, tc, "甲丙之间的新消息")

    with core.db() as conn:
        assert core.one(conn, "SELECT COUNT(*) c FROM messages WHERE pair_id=?", (pid_ab,))["c"] == 1
        assert core.one(conn, "SELECT COUNT(*) c FROM messages WHERE pair_id=?", (pid_ac,))["c"] == 1
        assert core.one(conn, "SELECT COUNT(*) c FROM pair_spaces")["c"] == 2

    # 同两人（甲丙）重配：恢复同一个空间与旧消息，不会串到甲乙空间
    _unbind(client, ta)
    pair_users(client, ta, tc)
    assert _pid(ua) == pid_ac
    assert _texts(client, tc) == ["甲丙之间的新消息"]

    # 甲再和乙重配：恢复的是原来的甲乙空间，看不到丙的消息
    _unbind(client, ta)
    pair_users(client, ta, tb)
    assert _pid(ua) == pid_ab
    assert _texts(client, tb) == ["甲乙之间的秘密"]


def test_second_confirmation_cannot_create_second_pair(client):
    ta, ua = register(client, "race-a@example.com")
    tb, ub = register(client, "race-b@example.com")
    tc, uc = register(client, "race-c@example.com")

    code_b = client.get("/api/ui/pair/inbox", headers=bearer(tb)).json()["data"]["pair_code"]
    code_c = client.get("/api/ui/pair/inbox", headers=bearer(tc)).json()["data"]["pair_code"]
    assert client.post("/api/pair/request", headers=bearer(ta), data={"code": code_b}).json()["ok"]
    assert client.post("/api/pair/request", headers=bearer(ta), data={"code": code_c}).json()["ok"]

    inc_b = client.get("/api/ui/pair/inbox", headers=bearer(tb)).json()["data"]["incoming"]
    inc_c = client.get("/api/ui/pair/inbox", headers=bearer(tc)).json()["data"]["incoming"]
    rid_b, rid_c = inc_b[0]["id"], inc_c[0]["id"]

    r = client.post("/api/pair/confirm", headers=bearer(tb), data={"id": str(rid_b)})
    assert r.status_code == 200 and r.json()["ok"], r.text
    r = client.post("/api/pair/confirm", headers=bearer(tc), data={"id": str(rid_c)})
    assert r.status_code in (400, 404) and r.json()["ok"] is False, r.text

    with core.db() as conn:
        pats = core.rows(conn, "SELECT uid_a,uid_b FROM pairs")
        assert len(pats) == 1
        assert {pats[0]["uid_a"], pats[0]["uid_b"]} == {ua, ub}


def test_legacy_pair_space_is_migrated_once(client):
    ta, ua = register(client, "mig-a@example.com")
    tb, ub = register(client, "mig-b@example.com")
    pair_users(client, ta, tb)
    _send(client, ta, "旧版遗留留言")
    new_pid = _pid(ua)
    legacy = f"p{min(ua, ub)}"

    # 人为还原成旧版数据库状态：pairs.space_key 为空、无 pair_spaces、数据在 p{min(uid)}
    with core.db() as conn:
        for t in core._pair_space_tables():
            conn.execute(f"UPDATE {t} SET pair_id=? WHERE pair_id=?", (legacy, new_pid))
        conn.execute("UPDATE pairs SET space_key=''")
        conn.execute("DELETE FROM pair_spaces")

    core.init_db()
    migrated = _pid(ua)
    assert migrated.startswith("p") and migrated != legacy and len(migrated) == 25
    with core.db() as conn:
        assert core.one(conn, "SELECT space_key FROM pairs")["space_key"] == migrated
        assert core.one(conn, "SELECT COUNT(*) c FROM messages WHERE pair_id=?", (migrated,))["c"] == 1
        assert core.one(conn, "SELECT COUNT(*) c FROM messages WHERE pair_id=?", (legacy,))["c"] == 0
        sp = core.one(conn, "SELECT * FROM pair_spaces")
        assert sp["space_key"] == migrated
        assert (sp["uid_low"], sp["uid_high"]) == (min(ua, ub), max(ua, ub))

    # 再启动一次：幂等，不重复搬迁/不丢消息
    core.init_db()
    assert _pid(ua) == migrated
    assert _texts(client, tb) == ["旧版遗留留言"]
