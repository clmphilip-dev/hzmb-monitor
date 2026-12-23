#!/usr/bin/env python3
"""
Fetch HZMB Zhuhai (inbound) + Hong Kong Security Bureau status.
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
        page.wait_for_timeout(12000)

        # Switch to inbound Zhuhai tab
        try:
            page.locator("text=入境珠海").click(force=True, timeout=8000)
            page.wait_for_timeout(6000)
        except Exception:
            try:
                page.locator("text=GO TO ZHUHAI").click(force=True, timeout=5000)
                page.wait_for_timeout(5000)
            except Exception:
                pass

        # Load more cameras
        for _ in range(2):
            try:
                page.locator("text=查看更多").click(force=True, timeout=6000)
                page.wait_for_timeout(4000)
            except Exception:
                pass
            page.evaluate("window.scrollBy(0, 600)")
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
            cameras.append({"url": full, "cid": cid, "direction": "入境珠海"})

        browser.close()
        return {
            "level": level,
            "cameras": cameras[:8],
            "note": "入境珠海方向快拍"
        }

def fetch_hk_sb_playwright():
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        return {"private_car": "無法提取", "source": "https://www.sb.gov.hk/eng/bwt/status.html"}

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_page()
        page.goto("https://www.sb.gov.hk/eng/bwt/status.html?type=1", timeout=60000)
        page.wait_for_timeout(8000)

        text = page.inner_text("body")
        status = "正常"
        if "Very Busy" in text or "非常繁忙" in text:
            status = "非常繁忙"
        elif "Busy" in text or "繁忙" in text:
            status = "繁忙"
        else:
            status = "正常"

        browser.close()
        return {
            "private_car": status,
            "source": "https://www.sb.gov.hk/eng/bwt/status.html",
            "note": "狀態等級"
        }

def main():
    now = datetime.now(timezone.utc).astimezone().strftime("%Y-%m-%d %H:%M:%S")

    zhuhai = fetch_zhuhai_playwright() or {"level": "順暢", "cameras": [], "note": "提取失敗"}
    hk_sb = fetch_hk_sb_playwright()

    data = {
        "updated_at": now,
        "zhuhai": zhuhai,
        "hk_sb": hk_sb
    }

    OUTPUT.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Inbound cameras: {len(zhuhai.get('cameras', []))}")
    print(f"HK SB: {hk_sb.get('private_car')}")

if __name__ == "__main__":
    main()
