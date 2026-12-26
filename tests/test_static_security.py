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
