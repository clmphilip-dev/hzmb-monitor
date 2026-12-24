#!/usr/bin/env python3
"""
Fetch HZMB Zhuhai inbound cameras (download as static files) + HK SB minutes.
"""

import json
import re
import requests
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urljoin

OUTPUT = Path("data.json")
IMAGES_DIR = Path("images")
IMAGES_DIR.mkdir(exist_ok=True)
BASE = "https://traffic-info.gzazhka.com:5015"

def download_image(url, filename):
    try:
        r = requests.get(url, timeout=30)
        if r.status_code == 200 and len(r.content) > 1000:
            (IMAGES_DIR / filename).write_bytes(r.content)
            return True
    except Exception as e:
        print(f"Download failed {filename}: {e}")
    return False

def fetch_zhuhai_playwright():
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        return None

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_page()
        page.set_default_timeout(120000)
        page.goto(BASE + "/#/", wait_until="domcontentloaded")
        page.wait_for_timeout(15000)

        # Force load inbound cameras
        for _ in range(3):
            page.evaluate("""
                () => {
                    const all = Array.from(document.querySelectorAll('div, span, a, button'));
                    const inbound = all.find(el =>
                        el.innerText && (el.innerText.includes('入境珠海') || el.innerText.includes('GO TO ZHUHAI'))
                        && el.innerText.length < 40
                    );
                    if (inbound) inbound.click();
                    const more = all.find(el => el.innerText && el.innerText.trim() === '查看更多');
                    if (more) more.click();
                }
            """)
            page.wait_for_timeout(6000)
            page.evaluate("window.scrollBy(0, 400)")
            page.wait_for_timeout(1500)

        text = page.inner_text("body")
        level = "未知"
        if any(x in text for x in ["顺畅", "順暢"]):
            level = "順暢"
        elif "繁忙" in text:
            level = "繁忙"
        elif "高峰" in text:
            level = "高峰"

        # Collect image URLs
        raw_urls = []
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
            raw_urls.append(full)

        browser.close()

        # Download images as static files
        cameras = []
        for i, url in enumerate(raw_urls[:6]):
            fname = f"zhuhai_{i+1}.jpg"
            if download_image(url, fname):
                cameras.append({
                    "url": f"images/{fname}",
                    "local": True,
                    "direction": "入境珠海"
                })

        return {
            "level": level,
            "cameras": cameras,
            "note": f"入境珠海方向快拍（已下載 {len(cameras)} 張）"
        }

def fetch_hk_sb_playwright():
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        return {"private_car": "無法提取"}

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_page()
        page.goto("https://www.sb.gov.hk/eng/bwt/detail.html?cp=hzm&type=", timeout=60000)
        page.wait_for_timeout(10000)

        text = page.inner_text("body")
        private_section = text[text.find("Private Car"):text.find("Private Car")+600] if "Private Car" in text else ""
        minutes = re.findall(r"(\d+)\s*minute", private_section, re.I)
        inside = minutes[0] if minutes else "?"
        outside = minutes[1] if len(minutes) > 1 else inside

        browser.close()
        return {
            "private_car": f"廣場內 {inside} 分鐘 / 廣場外 {outside} 分鐘",
            "inside_min": inside,
            "outside_min": outside,
            "source": "https://www.sb.gov.hk/eng/bwt/detail.html?cp=hzm&type=",
            "note": "出境車輛通關廣場"
        }

def main():
    now = datetime.now(timezone.utc).astimezone().strftime("%Y-%m-%d %H:%M:%S")
    zhuhai = fetch_zhuhai_playwright() or {"level": "順暢", "cameras": [], "note": "提取失敗"}
    hk_sb = fetch_hk_sb_playwright()

    data = {"updated_at": now, "zhuhai": zhuhai, "hk_sb": hk_sb}
    OUTPUT.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Downloaded cameras: {len(zhuhai.get('cameras', []))}")
    print(f"HK: {hk_sb.get('private_car')}")

if __name__ == "__main__":
    main()
