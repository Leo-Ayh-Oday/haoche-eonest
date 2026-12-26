"""SSRF protections for user-supplied NAS URLs and configured music/video sources."""
from __future__ import annotations

import socket

import pytest

import core
from conftest import bearer, register


def _dns(ip: str):
    def fake(host, port, type=None, *a, **kw):
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (ip, int(port)))]
    return fake


def test_allowlist_normalization_and_bad_entries():
    assert core.normalize_allow_hosts("NAS.local:5000\n192.168.1.10\nnas.local:5000\n") == \
        "nas.local:5000\n192.168.1.10"
    for bad in ("http://nas.local", "nas.local/path", "user@nas.local", "nas.local:99999"):
        with pytest.raises(ValueError):
            core.normalize_allow_hosts(bad)


@pytest.mark.parametrize("ip", [
    "127.0.0.1", "169.254.169.254", "100.100.100.200", "0.0.0.0", "224.0.0.1",
    "::1", "fe80::1", "::ffff:169.254.169.254",
])
def test_forbidden_destinations_are_blocked_even_if_allowlisted(monkeypatch, ip):
    monkeypatch.setattr(core.socket, "getaddrinfo", _dns(ip))
    entries = core._parse_allow_text("nas.local:5000")
    with pytest.raises(core.FetchError):
        core._check_fetch_target("http://nas.local:5000/music/", entries)


@pytest.mark.parametrize("ip", ["192.168.1.10", "10.0.0.8", "100.64.0.7", "8.8.8.8"])
def test_allowlisted_hosts_can_resolve_to_private_or_public(monkeypatch, ip):
    monkeypatch.setattr(core.socket, "getaddrinfo", _dns(ip))
    entries = core._parse_allow_text("nas.local:5000")
    assert core._check_fetch_target("http://nas.local:5000/music/", entries).port == 5000


def test_non_allowlisted_host_is_rejected_before_fetch():
    with pytest.raises(core.FetchError, match="白名单"):
        core.safe_fetch_text("https://evil.example/music/", "nas.local:5000")


def test_empty_allowlist_rejects_everything():
    with pytest.raises(core.FetchError, match="未配置"):
        core.safe_fetch_text("http://192.168.1.10:5000/music/", "")


def test_credentials_in_url_are_rejected(monkeypatch):
    monkeypatch.setattr(core.socket, "getaddrinfo", _dns("192.168.1.10"))
    with pytest.raises(core.FetchError, match="账号"):
        core._check_fetch_target("http://user:pass@nas.local:5000/", core._parse_allow_text("nas.local:5000"))


def test_redirect_handler_checks_every_hop(monkeypatch):
    import urllib.request
    entries = core._parse_allow_text("nas.local:5000\nother.local:5000")
    h = core._SafeRedirect(entries, 3)
    req = urllib.request.Request("https://nas.local:5000/a")
    with pytest.raises(core.FetchError, match="白名单"):
        h.redirect_request(req, None, 302, "Found", {}, "https://evil.example/b")
    with pytest.raises(core.FetchError, match="降级"):
        h.redirect_request(req, None, 302, "Found", {}, "http://nas.local:5000/b")
    monkeypatch.setattr(core.socket, "getaddrinfo", _dns("192.168.1.10"))
    new_req = h.redirect_request(req, None, 302, "Found", {}, "https://other.local:5000/c")
    assert new_req.full_url == "https://other.local:5000/c"


def test_api_nas_disabled_by_default_and_blocks_metadata(client):
    token, _ = register(client, "nas-user@example.com")

    # 默认白名单为空：保持兼容的“清空地址”，但任何抓取都被拒绝
    r = client.post("/api/ui/nas", headers=bearer(token), data={"url": ""})
    assert r.status_code == 200 and r.json()["data"]["tracks"] == 0
    r = client.post("/api/ui/nas", headers=bearer(token),
                    data={"url": "http://192.168.1.10:5000/music/"})
    assert r.status_code == 403 and "NAS" in r.json()["error"]

    # 即使管理员误把元数据地址放进白名单，链路本地/元数据 IP 仍会被解析校验拦下
    with core.db() as conn:
        core.set_setting(conn, "nas_allow_hosts", "169.254.169.254")
    r = client.post("/api/ui/nas", headers=bearer(token),
                    data={"url": "http://169.254.169.254/latest/meta-data/"})
    assert r.status_code == 400 and r.json()["ok"] is False
    with core.db() as conn:
        prof_rows = core.rows(conn, "SELECT nas_url FROM pair_profile WHERE nas_url<>''")
    assert prof_rows == []
