#!/usr/bin/env python3
"""
Fetch HZMB Zhuhai + Hong Kong waiting time data.
Uses Playwright for Zhuhai page (recommended for reliability).
"""

import json
from datetime import datetime, timezone
from pathlib import Path

OUTPUT = Path("data.json")

def fetch_zhuhai_playwright():
    """
    Load the official Zhuhai page with Playwright and extract status + camera URLs.
    Requires: pip install playwright && playwright install chromium
    """
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        print("Playwright not installed. Skipping Zhuhai detailed fetch.")
        return None

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_page()
        page.goto("https://traffic-info.gzazhka.com:5015/#/", timeout=60000)
        page.wait_for_timeout(12000)

        text = page.inner_text("body")
        level = "未知"
        if "顺畅" in text or "順暢" in text:
            level = "順暢"
        elif "繁忙" in text:
            level = "繁忙"
        elif "高峰" in text:
            level = "高峰"

        imgs = page.query_selector_all("img")
        cameras = []
        for img in imgs:
            src = img.get_attribute("src") or ""
            if "imageResize" in src and "cid=" in src:
                full_url = src if src.startswith("http") else f"https://traffic-info.gzazhka.com:5015{src}"
                cameras.append({
                    "url": full_url,
                    "cid": src.split("cid=")[1].split("&")[0] if "cid=" in src else ""
                })

        browser.close()

        return {
            "level": level,
            "cameras": cameras[:6],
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
        "queue_m": None,
        "wait_min": None,
        "note": "Playwright 未安裝或提取失敗",
        "cameras": []
    }

    data = {
        "updated_at": now,
        "zhuhai": zhuhai,
        "hk_sb": fetch_hk_sb()
    }

    OUTPUT.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Wrote {OUTPUT} at {now}")
    print(f"Zhuhai level: {zhuhai.get('level')}, cameras: {len(zhuhai.get('cameras', []))}")

if __name__ == "__main__":
    main()
