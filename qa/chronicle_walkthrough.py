"""Chronicle 前台集成走查：登录 -> 多宽度 x 双主题截图 + 基础体检。

产出 qa/shots/*.png 与 qa/shots/report.json
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(r"D:\AI-Credits-Hub")
OUT = ROOT / "qa" / "shots"
OUT.mkdir(parents=True, exist_ok=True)

BASE = "http://127.0.0.1:8080"
ROUTES = [
    ("overview", "/"),
    ("providers", "/providers"),
    ("provider-detail", "/providers/workbuddy_cn"),
    ("accounts", "/accounts"),
    ("records", "/runs"),
    ("schedule", "/schedule"),
    ("gateway", "/gateway"),
    ("users", "/users"),
    ("settings", "/settings"),
]
VIEWPORTS = [(1440, 900), (1024, 768), (768, 1024)]
THEMES = ["light", "dark"]

findings = []


def main():
    with sync_playwright() as p:
        browser = p.chromium.launch()
        for width, height in VIEWPORTS:
            for theme in THEMES:
                ctx = browser.new_context(viewport={"width": width, "height": height})
                page = ctx.new_page()
                console = []
                page.on("console", lambda m: console.append(m.type + ": " + m.text[:200]) if m.type == "error" else None)
                page.on("pageerror", lambda e: console.append("pageerror: " + str(e)[:200]))

                page.goto(BASE + "/login", wait_until="networkidle")
                page.fill("input[type='text'], input[name='username']", "admin")
                page.fill("input[type='password']", "password123")
                page.click("button[type='submit']")
                page.wait_for_url(BASE + "/", timeout=15000)
                page.wait_for_timeout(600)

                page.evaluate(
                    "(t) => { localStorage.setItem('theme', t); localStorage.setItem('hub-theme', t);"
                    " document.documentElement.classList.toggle('dark', t === 'dark');"
                    " document.documentElement.dataset.theme = t; }",
                    theme,
                )

                for name, route in ROUTES:
                    before = len(console)
                    page.goto(BASE + route, wait_until="networkidle")
                    page.wait_for_timeout(500)
                    size = page.evaluate(
                        "() => ({ sw: document.documentElement.scrollWidth, iw: window.innerWidth })"
                    )
                    shot = OUT / (name + "-" + str(width) + "-" + theme + ".png")
                    page.screenshot(path=str(shot), full_page=False)
                    findings.append(
                        {
                            "page": name,
                            "route": route,
                            "width": width,
                            "theme": theme,
                            "screenshot": str(shot.relative_to(ROOT)),
                            "overflow_x": size["sw"] - size["iw"] > 1,
                            "scroll_width": size["sw"],
                            "inner_width": size["iw"],
                            "new_console_errors": console[before:],
                        }
                    )
                ctx.close()
        browser.close()

    (OUT / "report.json").write_text(json.dumps(findings, ensure_ascii=False, indent=1), encoding="utf-8")

    bad_overflow = [f for f in findings if f["overflow_x"]]
    bad_console = [f for f in findings if f["new_console_errors"]]
    print("pages=" + str(len(findings)) + " overflow=" + str(len(bad_overflow)) + " console_errors=" + str(len(bad_console)))
    for f in bad_overflow[:12]:
        print("OVERFLOW", f["page"], f["width"], f["theme"], f["scroll_width"], ">", f["inner_width"])
    for f in bad_console[:12]:
        print("CONSOLE", f["page"], f["width"], f["theme"], f["new_console_errors"][:2])
    return 0 if not bad_overflow and not bad_console else 2


if __name__ == "__main__":
    sys.exit(main())
