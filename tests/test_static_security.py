"""Static regression checks for secrets that must never reappear in URLs/source."""
from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_frontend_never_puts_token_in_photo_query():
    js = (ROOT / "ui" / "app" / "app.js").read_text(encoding="utf-8")
    assert not re.search(r"[?&]t=['\"]?\s*\+?\s*\(?\s*TOKEN", js), "Bearer token leaked into a URL"
    assert "data-photo=\"/api/ui/photo/" in js
    assert "loadPhoto(im.dataset.photo, im)" in js


def test_photos_saver_does_not_forward_token_across_origins():
    java = (ROOT / "android" / "src" / "com" / "eonest" / "app" / "PhotoSaver.java").read_text(encoding="utf-8")
    assert "tokenOrigin.equals(originOf(current))" in java
    assert "fetch(next, token, depth + 1, tokenOrigin)" in java
    assert "new URL(current, loc)" in java
    assert 'if (!scheme.equals("http") && !scheme.equals("https")) return null;' in java
    # 旧实现：直接按 Location 递归且原样传 token
    assert "fetch(loc, token, depth + 1)" not in java


def test_android_https_and_webview_isolation_static():
    manifest = (ROOT / "android" / "AndroidManifest.xml").read_text(encoding="utf-8")
    assert 'android:usesCleartextTraffic="false"' in manifest
    assert 'android:networkSecurityConfig="@xml/network_security_config"' in manifest
    nsc = (ROOT / "android" / "res" / "xml" / "network_security_config.xml").read_text(encoding="utf-8")
    assert 'cleartextTrafficPermitted="false"' in nsc

    main = (ROOT / "android" / "src" / "com" / "eonest" / "app" / "MainActivity.java").read_text(encoding="utf-8")
    assert "MIXED_CONTENT_ALWAYS_ALLOW" not in main
    assert "MIXED_CONTENT_NEVER_ALLOW" in main
    assert "s.setAllowFileAccess(false)" in main
    assert "s.setAllowContentAccess(false)" in main
    assert 'lower.startsWith("https://")' in main
    assert "sameSigners(curPi, pi)" in main
    assert "isTrustedAssetUrl(url)" in main
    assert "MAX_APK_BYTES" in main

    html = (ROOT / "ui" / "app" / "index.html").read_text(encoding="utf-8")
    assert "Content-Security-Policy" in html
    assert "frame-src 'none'" in html
    assert "javascript:" not in html

    js = (ROOT / "ui" / "app" / "app.js").read_text(encoding="utf-8")
    assert "<iframe" not in js
    assert "MIXED_CONTENT" not in js
    assert "第三方视频页面不再内嵌" in js
    assert "function isHttps(u) { return /^https:\\/\\//i.test" in js
