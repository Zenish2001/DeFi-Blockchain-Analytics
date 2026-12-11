#!/usr/bin/env python3
"""
screenshots.py - Capture the README screenshots from a running copy of the app.

Start the app on the real database first (with GEMINI_API_KEY set), then:

  pip install playwright && playwright install chromium
  python3 screenshots.py --url http://localhost:5000

Writes into ../docs/:
  bitcoin.png           question box with an answered question (SQL, explanation, chart, table)
  bitcoin-dataset.png   "What's in the database" statistics and charts
  bitcoin-explorer.png  block explorer with a block's details open
  bitcoin-accuracy.png  benchmark results

The question asks Gemini once (one of the example buttons, so a second run is
served from the app's cache).
"""

import argparse
import os

from playwright.sync_api import sync_playwright

HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_OUT = os.path.join(os.path.dirname(HERE), "docs")
QUESTION_CHIP = "Which 5 transactions moved the most BTC?"


def shoot(page, selector, path, from_top=False, pad=0):
    """Full-width crop of a section (sections carry their own spacing). The
    sticky header is made static so it doesn't cover the section."""
    page.evaluate("window.scrollTo(0, 0)")
    box = page.locator(selector).bounding_box()
    y = 0 if from_top else max(0, box["y"] - pad)
    width = page.viewport_size["width"]
    page.screenshot(path=path, full_page=True,
                    clip={"x": 0, "y": y, "width": width, "height": box["y"] + box["height"] + pad - y})


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default="http://localhost:5000")
    ap.add_argument("--out", default=DEFAULT_OUT)
    ap.add_argument("--width", type=int, default=1440)
    args = ap.parse_args()
    os.makedirs(args.out, exist_ok=True)
    out = lambda name: os.path.join(args.out, name)  # noqa: E731

    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page(viewport={"width": args.width, "height": 900}, device_scale_factor=2)
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto(args.url)
        page.add_style_tag(content=".top { position: static !important; }")

        # Dataset statistics are computed in the background at startup.
        page.wait_for_selector("#stats > *", timeout=120_000)
        page.wait_for_selector("#chart-tx svg", timeout=30_000)

        # 1. An answered question.
        page.get_by_role("button", name=QUESTION_CHIP).click()
        page.wait_for_selector(".answer .answer-meta, .answer .err, .answer .notice", timeout=90_000)
        if page.locator(".answer .err").count():
            print("warning: the question returned an error:", page.locator(".answer .err").first.inner_text())
        page.wait_for_timeout(500)
        shoot(page, "#ask", out("bitcoin.png"), from_top=True)

        # 2. Dataset overview.
        shoot(page, "#dataset", out("bitcoin-dataset.png"))

        # 3. Explorer: open the newest block.
        page.locator("#blocks").scroll_into_view_if_needed()
        page.locator("[data-block]").first.click()
        page.wait_for_selector("#drawer:not([hidden]) #drawer-body table", timeout=30_000)
        page.wait_for_timeout(300)
        page.screenshot(path=out("bitcoin-explorer.png"))
        page.keyboard.press("Escape")
        page.evaluate("document.getElementById('drawer').hidden = true")

        # 4. Accuracy benchmark.
        page.wait_for_selector("#bench-rows tr", timeout=10_000)
        shoot(page, "#accuracy", out("bitcoin-accuracy.png"))

        browser.close()
    if errors:
        print("page errors:", errors)
    print("wrote", ", ".join(n for n in sorted(os.listdir(args.out)) if n.startswith("bitcoin")), "to", args.out)


if __name__ == "__main__":
    main()
