#!/usr/bin/env python3
"""
Fetch HZMB Zhuhai + Hong Kong waiting time data.
Uses Playwright for Zhuhai page.
"""

import json
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urljoin

OUTPUT = Path("data.json")
BASE = "https://traffic-info.gzazhka.com:5015"

def fetch_zhuhai_playwright():
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        print("Playwright not installed.")
        return None

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_page()
        page.goto(BASE + "/#/", timeout=90000)
        page.wait_for_timeout(12000)

        # Scroll and try to load more cameras
        page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
        page.wait_for_timeout(3000)

        # Click "查看更多" multiple ways
        for selector in ["text=查看更多", "text=口岸实时画面"]:
            try:
                page.locator(selector).first.click(timeout=5000)
                page.wait_for_timeout(6000)
            except Exception:
                pass

        # Extra scroll after click
        page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
        page.wait_for_timeout(4000)

        text = page.inner_text("body")
        level = "未知"
        if "顺畅" in text or "順暢" in text:
            level = "順暢"
        elif "繁忙" in text:
            level = "繁忙"
        elif "高峰" in text:
            level = "高峰"

        # Extract all imageResize cameras
        imgs = page.query_selector_all("img")
        cameras = []
        seen = set()
        for img in imgs:
            src = img.get_attribute("src") or ""
            if "imageResize" not in src or "cid=" not in src:
                continue
            if src.startswith("./"):
                src = src[1:]
            full_url = urljoin(BASE + "/", src)
            cid = ""
            if "cid=" in src:
                cid = src.split("cid=")[1].split("&")[0]
            if full_url in seen:
                continue
            seen.add(full_url)
            cameras.append({"url": full_url, "cid": cid})

        browser.close()

        return {
            "level": level,
            "cameras": cameras[:10],
            "note": "由 Playwright 從官方頁面提取"
        }

def fetch_hk_sb():
    return {
        "private_car": "約 5 分鐘（待完善解析）",
        "source": "https://www.sb.gov.hk/eng/bwt/status.html"
    }

def main():
    now = datetime.now(timezone.utc).astimezone().strftime("%Y-%m-%d %H:%M:%S")

    zhuhai = fetch_zhuhai_playwright() or {
        "level": "順暢",
        "note": "提取失敗",
        "cameras": []
    }

    data = {
        "updated_at": now,
        "zhuhai": zhuhai,
        "hk_sb": fetch_hk_sb()
    }

    OUTPUT.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Wrote {OUTPUT} at {now}")
    print(f"Level: {zhuhai.get('level')}, cameras found: {len(zhuhai.get('cameras', []))}")

if __name__ == "__main__":
    main()
