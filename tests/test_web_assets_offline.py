"""The GUI page loads nothing from the internet and has nothing inline that its security policy would block."""
from __future__ import annotations

import re
from pathlib import Path

WEB = Path(__file__).resolve().parent.parent / "src" / "autt" / "gui" / "web"


def web_files() -> list[Path]:
    return sorted(path for path in WEB.iterdir() if path.suffix in (".html", ".css", ".js"))


def test_no_web_file_points_at_the_internet():
    offenders = [
        f"{path.name}:{number}"
        for path in web_files()
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1)
        if re.search(r"https?:|//[a-z0-9.-]+\.[a-z]{2,}/|@import", line, re.I)
    ]
    assert not offenders, offenders


def test_the_page_allows_only_its_own_files():
    html = (WEB / "index.html").read_text(encoding="utf-8")
    policy = re.search(r'http-equiv="Content-Security-Policy" content="([^"]+)"', html)
    assert policy, "index.html has no Content-Security-Policy"
    rules = dict(rule.strip().split(" ", 1) for rule in policy.group(1).split(";"))
    assert rules["default-src"] == "'self'" and rules["connect-src"] == "'self'"
    assert rules["script-src"] == "'self' 'unsafe-eval'"  # pywebview's bridge needs eval; nothing else does
    assert rules["object-src"] == "'none'"


def test_the_page_has_no_inline_code_or_styles():
    # Inline scripts, handlers and style attributes would be silently blocked by the policy above.
    html = (WEB / "index.html").read_text(encoding="utf-8")
    assert re.findall(r"<script(?![^>]*\bsrc=)[^>]*>", html) == []
    assert re.findall(r"\son[a-z]+\s*=", html) == []
    assert re.findall(r"\sstyle\s*=", html) == []
    assert re.findall(r"<style\b", html) == []
    for path in web_files():
        if path.suffix == ".js":
            assert not re.search(r"innerHTML|outerHTML|insertAdjacentHTML|document\.write", path.read_text("utf-8"))
