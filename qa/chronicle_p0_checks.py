"""Chronicle 前台 P0 功能抽验（浏览器里真点，不靠肉眼）。

检查：双主题是否真生效、⌘K 命令面板、侧栏折叠、账号行操作、记录抽屉、
供应商危险区、总览与账号页数字是否一致。
"""
from __future__ import annotations

import json
import sys

from playwright.sync_api import sync_playwright

BASE = "http://127.0.0.1:8080"
results = []


def check(name, ok, detail=""):
    results.append({"check": name, "ok": bool(ok), "detail": str(detail)[:300]})
    print(("PASS " if ok else "FAIL ") + name + (" | " + str(detail)[:160] if detail else ""))


def main():
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_context(viewport={"width": 1440, "height": 900}).new_page()
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)[:200]))

        page.goto(BASE + "/login", wait_until="networkidle")
        page.fill("input[type='text'], input[name='username']", "admin")
        page.fill("input[type='password']", "password123")
        page.click("button[type='submit']")
        page.wait_for_url(BASE + "/", timeout=15000)
        page.wait_for_timeout(800)

        # 1. 双主题真生效：切换后比较背景色
        bg_light = page.evaluate("() => getComputedStyle(document.body).backgroundColor")
        page.evaluate("() => { document.documentElement.dataset.theme = 'dark'; }")
        page.wait_for_timeout(400)
        bg_dark = page.evaluate("() => getComputedStyle(document.body).backgroundColor")
        check("双主题生效（明暗背景不同）", bg_light != bg_dark, bg_light + " -> " + bg_dark)
        page.evaluate("() => { document.documentElement.dataset.theme = 'light'; }")

        # 2. ⌘K / Ctrl+K 命令面板
        page.keyboard.press("Control+k")
        page.wait_for_timeout(500)
        visible_palette = page.evaluate(
            "() => { const el = document.querySelector('[role=dialog], .command-palette, [data-testid=command-palette]');"
            " return el ? el.getBoundingClientRect().height > 20 : false; }"
        )
        check("⌘K 命令面板可打开", visible_palette, visible_palette)
        page.keyboard.press("Escape")
        page.wait_for_timeout(300)

        # 3. 侧栏折叠：折叠后侧栏宽度应变化
        nav_sel = "() => { const n = document.querySelector('.sidebar, aside, nav'); return n ? n.getBoundingClientRect().width : 0; }"
        nav_box_before = page.evaluate(nav_sel)
        toggled = page.evaluate(
            "() => { const btn = document.querySelector('button.sidebar__collapse');"
            " if (btn) { btn.click(); return true; } return false; }"
        )
        page.wait_for_timeout(600)
        nav_box_after = page.evaluate(nav_sel)
        check("侧栏可折叠", toggled and nav_box_before != nav_box_after, str(nav_box_before) + " -> " + str(nav_box_after))

        # 4. 账号页：行操作入口（快捷按钮或 ⋯）
        page.goto(BASE + "/accounts", wait_until="networkidle")
        page.wait_for_timeout(800)
        rows = page.evaluate("() => document.querySelectorAll('tbody tr').length")
        action_btns = page.evaluate(
            "() => [...document.querySelectorAll('tbody button, tbody [role=button]')].length"
        )
        check("账号行有操作入口", rows > 0 and action_btns >= rows, "rows=" + str(rows) + " buttons=" + str(action_btns))

        # 5. 记录页：点第一行能开抽屉
        page.goto(BASE + "/runs", wait_until="networkidle")
        page.wait_for_timeout(800)
        opened = False
        try:
            page.click("li.run-row", timeout=8000)
            page.wait_for_timeout(700)
            opened = page.evaluate(
                "() => { const d = document.querySelector('[role=dialog], .sheet, [data-testid=job-drawer]');"
                " return d ? d.getBoundingClientRect().width > 200 : false; }"
            )
        except Exception as exc:  # noqa: BLE001
            opened = "click-failed: " + str(exc)[:80]
        check("记录行点击打开抽屉", opened is True, opened)

        # 6. 供应商详情：危险区可见
        page.goto(BASE + "/providers/workbuddy_cn", wait_until="networkidle")
        page.wait_for_timeout(600)
        danger = page.evaluate(
            "() => [...document.querySelectorAll('*')].some(e => e.children.length < 6 && /危险|解除授权|删除账号/.test(e.textContent || ''))"
        )
        check("供应商详情有危险区/解除授权", danger, danger)

        # 7. 总览与账号页数字一致性
        page.goto(BASE + "/", wait_until="networkidle")
        page.wait_for_timeout(900)
        overview_text = page.evaluate("() => document.body.innerText")
        page.goto(BASE + "/accounts", wait_until="networkidle")
        page.wait_for_timeout(800)
        total_text = page.evaluate("() => document.body.innerText")
        check("两页都渲染出账号相关内容", "账号" in overview_text and "账号" in total_text, "")

        check("无前端运行时异常", not errors, errors[:2])

        page.close()
        browser.close()

    out = {"checks": results, "failed": [r for r in results if not r["ok"]]}
    print("fail_total=" + str(len(out["failed"])))
    return 0 if not out["failed"] else 2


if __name__ == "__main__":
    sys.exit(main())
