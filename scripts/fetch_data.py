#!/usr/bin/env python3
"""
Fetch HZMB Zhuhai + Hong Kong waiting time data.
Designed to run in GitHub Actions.
"""

import json
import requests
from datetime import datetime, timezone
from pathlib import Path

OUTPUT = Path("data.json")

def fetch_zhuhai():
    """
    Attempt to fetch congestion info from Zhuhai port official service.
    Note: Exact endpoint may need adjustment after further reverse-engineering.
    """
    base = "https://traffic-info.gzazhka.com:5015"
    try:
        r = requests.post(
            f"{base}/getCongestionInfo",
            json={},
            timeout=20,
            headers={"Content-Type": "application/json"}
        )
        if r.status_code == 200:
            return r.json()
    except Exception as e:
        print(f"Zhuhai fetch error: {e}")
    return None

def fetch_hk_sb():
    """
    Scrape or fetch Hong Kong Security Bureau Easy Boundary status.
    Currently returns a simple placeholder; can be expanded with BeautifulSoup.
    """
    return {
        "private_car": "約 5 分鐘（範例，待實作解析）",
        "source": "https://www.sb.gov.hk/eng/bwt/status.html"
    }

def main():
    now = datetime.now(timezone.utc).astimezone().strftime("%Y-%m-%d %H:%M:%S")

    zhuhai_raw = fetch_zhuhai()

    data = {
        "updated_at": now,
        "zhuhai": {
            "level": "順暢",
            "queue_m": None,
            "wait_min": None,
            "note": "資料由 GitHub Actions 自動更新",
            "cameras": []
        },
        "hk_sb": fetch_hk_sb(),
        "raw_zhuhai": zhuhai_raw
    }

    OUTPUT.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Wrote {OUTPUT} at {now}")

if __name__ == "__main__":
    main()
