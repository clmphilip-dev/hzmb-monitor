#!/usr/bin/env python3
"""
Fetch HZMB Zhuhai + Hong Kong waiting time data.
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
        return None

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_page()
        page.set_default_timeout(90000)
        page.goto(BASE + "/#/", wait_until="domcontentloaded")
        page.wait_for_timeout(15000)

        # Multiple attempts to reveal more cameras
        for _ in range(3):
            try:
                page.locator("text=查看更多").click(force=True, timeout=8000)
                page.wait_for_timeout(5000)
            except Exception:
                pass
            try:
                page.locator("text=口岸实时画面").click(force=True, timeout=5000)
                page.wait_for_timeout(4000)
            except Exception:
                pass
            page.evaluate("window.scrollBy(0, 800)")
            page.wait_for_timeout(2000)

        text = page.inner_text("body")
        level = "未知"
        if any(x in text for x in ["顺畅", "順暢"]):
            level = "順暢"
        elif "繁忙" in text:
            level = "繁忙"
        elif "高峰" in text:
            level = "高峰"

        cameras = []
        seen = set()
        for img in page.query_selector_all("img"):
            src = img.get_attribute("src") or ""
            if "imageResize" not in src or "cid=" not in src:
                continue
            if src.startswith("./"):
                src = src[1:]
            full = urljoin(BASE + "/", src)
            if full in seen:
                continue
            seen.add(full)
            cid = src.split("cid=")[1].split("&")[0] if "cid=" in src else ""
            cameras.append({"url": full, "cid": cid})

        browser.close()
        return {
            "level": level,
            "cameras": cameras[:10],
            "note": "由 Playwright 提取"
        }

def main():
    now = datetime.now(timezone.utc).astimezone().strftime("%Y-%m-%d %H:%M:%S")
    zhuhai = fetch_zhuhai_playwright() or {"level": "順暢", "cameras": [], "note": "提取失敗"}
    data = {
        "updated_at": now,
        "zhuhai": zhuhai,
        "hk_sb": {"private_car": "約 5 分鐘（待完善）", "source": "https://www.sb.gov.hk/eng/bwt/status.html"}
    }
    OUTPUT.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Cameras found: {len(zhuhai.get('cameras', []))}")

if __name__ == "__main__":
    main()
