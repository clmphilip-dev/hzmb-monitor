#!/usr/bin/env python3
"""
Fetch real-time HZMB border status and camera metadata using direct official APIs
with zero external Python dependencies (pure stdlib + openssl):
1. Zhuhai Port official API (POST /web/api/getCongestionInfo) — both Inbound & Outbound
2. HK Security Bureau Easy Boundary JSON API (/bwt/json/hzm_tc.json) — both Departure & Arrival
3. Downloads fallback Zhuhai camera snapshots in case port :5015 is blocked on a viewer's network
"""

import base64
import json
import subprocess
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import quote

HKT = timezone(timedelta(hours=8))
OUTPUT = Path("data.json")
IMAGES_DIR = Path("images")
IMAGES_DIR.mkdir(exist_ok=True)

ZHUHAI_BASE = "https://traffic-info.gzazhka.com:5015"
ZHUHAI_AES_KEY = b"16180339887498948482094371658865"
ZHUHAI_AES_IV = b"1618033988749894"

SB_JSON_URL = "https://www.sb.gov.hk/bwt/json/hzm_tc.json"
USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)

# Curated Traditional Chinese camera labels & official checkpoint distances (from Zhuhai web app)
ZHUHAI_CAMERA_META = {
    # Inbound to Zhuhai (入境珠海, routeId=2)
    "ca30a2f7-e5ac-11ed-a2f7-0242ac140004": {
        "name_tc": "入境查驗車道入口 2",
        "distance_m": 150,
        "order": 1,
    },
    "c59c5601-e5ac-11ed-9601-0242ac140004": {
        "name_tc": "入境查驗車道入口（主鏡頭）",
        "distance_m": None,
        "order": 2,
    },
    "1a1d3d35-55ca-11ee-bd35-0242ac140004": {
        "name_tc": "收費廣場前路段",
        "distance_m": 300,
        "order": 3,
    },
    "d1c6d501-5439-11ee-9501-0242ac140004": {
        "name_tc": "收費廣場路段",
        "distance_m": 500,
        "order": 4,
    },
    # Outbound to HK & Macau (出境港澳, routeId=1)
    "1421b89f-55ca-11ee-b89f-0242ac140004": {
        "name_tc": "藍色輻射板路段（主鏡頭）",
        "distance_m": None,
        "order": 1,
    },
    "9eb7c23d-a1f1-11f1-823d-0242ac140004": {
        "name_tc": "查驗區分流入口",
        "distance_m": 150,
        "order": 2,
    },
    "a21dc752-55c9-11ee-8752-0242ac140004": {
        "name_tc": "P1 停車場入口 1",
        "distance_m": 350,
        "order": 3,
    },
    "a5c1086f-55c9-11ee-886f-0242ac140004": {
        "name_tc": "P1 停車場入口路段",
        "distance_m": None,
        "order": 4,
    },
    "ea7c4608-590d-11ee-8608-0242ac140004": {
        "name_tc": "連接線路段 1",
        "distance_m": 500,
        "order": 5,
    },
    "1d221a96-bb61-11ee-9a96-0242ac140004": {
        "name_tc": "連接線路段 2",
        "distance_m": 500,
        "order": 6,
    },
}

SB_STATUS_MAP = {
    1: ("正常", "normal"),
    2: ("繁忙", "busy"),
    3: ("非常繁忙", "heavy"),
    9: ("非服務時間", "closed"),
    0: ("暫無數據", "unknown"),
}


def http_request(url: str, method: str = "GET", body: bytes | None = None, content_type: str | None = None, timeout: int = 20) -> bytes:
    headers = {"User-Agent": USER_AGENT}
    if content_type:
        headers["Content-Type"] = content_type
    req = urllib.request.Request(url, data=body, headers=headers, method=method)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read()


def decrypt_aes_cbc(b64_ciphertext: str) -> str:
    """Decrypt Zhuhai API AES-256-CBC/PKCS7 base64 payload."""
    ct = base64.b64decode(b64_ciphertext)
    try:
        from cryptography.hazmat.primitives import padding
        from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

        cipher = Cipher(algorithms.AES(ZHUHAI_AES_KEY), modes.CBC(ZHUHAI_AES_IV))
        dec = cipher.decryptor()
        padded = dec.update(ct) + dec.finalize()
        unpadder = padding.PKCS7(128).unpadder()
        return (unpadder.update(padded) + unpadder.finalize()).decode("utf-8")
    except ImportError:
        proc = subprocess.run(
            [
                "openssl",
                "enc",
                "-aes-256-cbc",
                "-d",
                "-K",
                ZHUHAI_AES_KEY.hex(),
                "-iv",
                ZHUHAI_AES_IV.hex(),
            ],
            input=ct,
            capture_output=True,
            check=True,
        )
        return proc.stdout.decode("utf-8")


def download_snapshot(cid: str, img_path: str, filename: str) -> bool:
    """Download a Zhuhai camera snapshot as a valid JPEG fallback."""
    urls = [
        f"{ZHUHAI_BASE}/action/imageResize?cid={cid}&imgurl={quote(img_path, safe='')}",
        f"{ZHUHAI_BASE}/action/imageResize?cid={cid}",
    ]
    for url in urls:
        try:
            content = http_request(url, timeout=20)
            if len(content) > 2000 and content[:2] == b"\xff\xd8":
                (IMAGES_DIR / filename).write_bytes(content)
                return True
        except Exception as exc:
            print(f"[zhuhai] snapshot failed {filename}: {exc}")
    return False


def compute_zhuhai_state(direction: str, cameras: list) -> dict:
    """Replicate official Zhuhai congestion index logic from pages-index-index."""
    congested_levels = [c.get("level") for c in cameras if c.get("isCongestion")]
    if not congested_levels:
        return {
            "state": 3,
            "level": "順暢",
            "severity": "normal",
            "queue_m": None,
            "wait_min": None,
            "summary": "目前暢通，無明顯排隊",
        }
    if "red" in congested_levels:
        return {
            "state": 6,
            "level": "非常擁堵",
            "severity": "heavy",
            "queue_m": ">500",
            "wait_min": ">40",
            "summary": "排隊超 500 米，候檢超 40 分鐘",
        }
    if "orange" in congested_levels:
        dist = "300" if direction == "入境" else "350"
        return {
            "state": 5,
            "level": "繁忙",
            "severity": "busy",
            "queue_m": f"約{dist}",
            "wait_min": "約25",
            "summary": f"排隊約 {dist} 米，候檢約 25 分鐘",
        }
    return {
        "state": 4,
        "level": "輕微繁忙",
        "severity": "moderate",
        "queue_m": "約150",
        "wait_min": "約10",
        "summary": "排隊約 150 米，候檢約 10 分鐘",
    }


def fetch_zhuhai() -> dict:
    """Fetch Zhuhai Port inbound & outbound congestion status and camera lists."""
    try:
        http_request(f"{ZHUHAI_BASE}/web/api/refleshCongestionImg", timeout=10)
    except Exception:
        pass

    raw_resp = http_request(
        f"{ZHUHAI_BASE}/web/api/getCongestionInfo",
        method="POST",
        body=b"{}",
        content_type="application/json",
        timeout=20,
    )
    payload = json.loads(raw_resp.decode("utf-8"))
    if payload.get("code") != 0 or not payload.get("data", {}).get("list"):
        raise RuntimeError(f"Unexpected Zhuhai response: {payload.get('msg')}")

    routes = json.loads(decrypt_aes_cbc(payload["data"]["list"]))

    result = {
        "source": f"{ZHUHAI_BASE}/#/",
        "inbound": None,
        "outbound": None,
    }

    for route in routes:
        direction = route.get("direction")
        if direction not in ("入境", "出境"):
            continue
        key = "inbound" if direction == "入境" else "outbound"
        prefix = "zhuhai_in" if key == "inbound" else "zhuhai_out"
        raw_cams = route.get("camera", [])
        state_info = compute_zhuhai_state(direction, raw_cams)

        raw_cams_sorted = sorted(
            raw_cams,
            key=lambda c: (
                ZHUHAI_CAMERA_META.get(c.get("cid", ""), {}).get("order", 99),
                c.get("sort", 99),
            ),
        )

        # Download camera snapshots concurrently for speed
        def probe_cam(item):
            cam = item
            cid = cam.get("cid", "")
            img_path = cam.get("image", "")
            if not cid:
                return None
            tmp_name = f".tmp_{prefix}_{cid[:8]}.jpg"
            ok = download_snapshot(cid, img_path, tmp_name)
            return (cam, tmp_name) if ok else None

        with ThreadPoolExecutor(max_workers=6) as pool:
            probed = list(pool.map(probe_cam, raw_cams_sorted))

        cameras = []
        idx = 0
        for item in probed:
            if not item:
                continue
            cam, tmp_name = item
            idx += 1
            final_name = f"{prefix}_{idx}.jpg"
            (IMAGES_DIR / tmp_name).replace(IMAGES_DIR / final_name)
            cid = cam.get("cid", "")
            meta = ZHUHAI_CAMERA_META.get(cid, {})
            name_tc = meta.get("name_tc") or cam.get("cname") or f"鏡頭 {idx}"
            dist_m = meta.get("distance_m")
            cameras.append(
                {
                    "cid": cid,
                    "name": name_tc,
                    "raw_name": cam.get("cname", ""),
                    "distance_m": dist_m,
                    "distance_label": f"距查車點約 {dist_m} 米" if dist_m else None,
                    "zone_level": cam.get("level", ""),
                    "is_congested": bool(cam.get("isCongestion")),
                    "live_url": f"{ZHUHAI_BASE}/action/imageResize?cid={cid}",
                    "fallback_url": f"images/{final_name}",
                }
            )

        result[key] = {
            "route_name": "入境珠海小車道" if key == "inbound" else "出境港澳小車道",
            **state_info,
            "cameras": cameras,
        }

    # Remove stale legacy zhuhai_1..4.jpg files if present
    for legacy in ("zhuhai_1.jpg", "zhuhai_2.jpg", "zhuhai_3.jpg", "zhuhai_4.jpg"):
        p = IMAGES_DIR / legacy
        if p.exists():
            p.unlink()

    return result


def parse_sb_category(cat: dict) -> dict:
    status_code = cat.get("status", 0)
    label, severity = SB_STATUS_MAP.get(status_code, ("暫無數據", "unknown"))
    locations = []
    for loc in cat.get("locations", []):
        l_code = loc.get("status", 0)
        l_label, l_sev = SB_STATUS_MAP.get(l_code, ("暫無數據", "unknown"))
        locations.append(
            {
                "name": loc.get("locName", ""),
                "desc": loc.get("locDesc") or "",
                "wait_min": loc.get("waitingTime"),
                "status_code": l_code,
                "status_label": l_label,
                "severity": l_sev,
            }
        )
    return {
        "name": cat.get("name", ""),
        "status_code": status_code,
        "status_label": label,
        "severity": severity,
        "locations": locations,
    }


def fetch_hk_sb() -> dict:
    """Fetch official Hong Kong Security Bureau Easy Boundary JSON for HZMB."""
    raw_bytes = http_request(f"{SB_JSON_URL}?ts={int(time.time() * 1000)}", timeout=20)
    raw = json.loads(raw_bytes.decode("utf-8"))
    cp = raw.get("cpInfo", {})
    dep = cp.get("departure", {})
    arr = cp.get("arrival", {})

    dep_car = parse_sb_category(dep.get("car", {}))
    arr_car = parse_sb_category(arr.get("car", {}))
    dep_bus = parse_sb_category(dep.get("transport", {}))
    arr_bus = parse_sb_category(arr.get("transport", {}))

    def fmt_car_summary(car_obj: dict) -> str:
        locs = car_obj.get("locations", [])
        if len(locs) >= 2:
            i_min = locs[0].get("wait_min")
            o_min = locs[1].get("wait_min")
            return f"廣場內 {i_min} 分鐘 / 廣場外 {o_min} 分鐘"
        if len(locs) == 1:
            return f"{locs[0].get('wait_min')} 分鐘"
        return car_obj.get("status_label", "暫無數據")

    return {
        "updated_at": raw.get("updateDate", ""),
        "open_hours": cp.get("openTimeLabel", "運作時間：24小時"),
        "departure": {
            "car": dep_car,
            "car_summary": fmt_car_summary(dep_car),
            "gold_bus": dep_bus,
        },
        "arrival": {
            "car": arr_car,
            "car_summary": fmt_car_summary(arr_car),
            "gold_bus": arr_bus,
        },
        "source_status": "https://www.sb.gov.hk/tc/bwt/status.html?type=outbound",
        "source_departure": "https://www.sb.gov.hk/tc/bwt/detail.html?cp=hzm&type=outbound",
        "source_arrival": "https://www.sb.gov.hk/tc/bwt/detail.html?cp=hzm&type=inbound",
    }


def build_hk_cctv() -> list:
    return [
        {
            "id": "NL184F",
            "direction": "outbound",
            "name": "香港口岸出境客車通關廣場",
            "road": "港珠澳大橋香港口岸（北上出境）",
            "url": "https://tdcctv.data.one.gov.hk/NL184F.JPG",
        },
        {
            "id": "NL206F",
            "direction": "outbound",
            "name": "順朗路近北大嶼山公路",
            "road": "往港珠澳大橋香港口岸方向",
            "url": "https://tdcctv.data.one.gov.hk/NL206F.JPG",
        },
        {
            "id": "NL131F",
            "direction": "inbound",
            "name": "香港口岸入境客車通關廣場",
            "road": "港珠澳大橋香港口岸（回港入境）",
            "url": "https://tdcctv.data.one.gov.hk/NL131F.JPG",
        },
    ]


def main():
    now_dt = datetime.now(HKT)
    now_str = now_dt.strftime("%Y-%m-%d %H:%M:%S")
    now_iso = now_dt.isoformat(timespec="seconds")
    now_ts = int(now_dt.timestamp())

    existing = {}
    if OUTPUT.exists():
        try:
            existing = json.loads(OUTPUT.read_text(encoding="utf-8"))
        except Exception:
            existing = {}

    errors = []

    try:
        zhuhai = fetch_zhuhai()
    except Exception as exc:
        print(f"[ERROR] Zhuhai fetch failed: {exc}")
        errors.append(f"zhuhai: {exc}")
        zhuhai = existing.get("zhuhai") or {
            "source": f"{ZHUHAI_BASE}/#/",
            "inbound": None,
            "outbound": None,
        }

    try:
        hk_sb = fetch_hk_sb()
    except Exception as exc:
        print(f"[ERROR] HK SB fetch failed: {exc}")
        errors.append(f"hk_sb: {exc}")
        hk_sb = existing.get("hk_sb") or {}

    data = {
        "updated_at": now_str,
        "updated_iso": now_iso,
        "updated_ts": now_ts,
        "timezone": "Asia/Hong_Kong (UTC+8)",
        "zhuhai": zhuhai,
        "hk_sb": hk_sb,
        "hk_cctv": build_hk_cctv(),
        "hkemobility_url": "https://www.hkemobility.gov.hk/tc/traffic-information/live/cctv",
        "errors": errors,
    }

    OUTPUT.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    in_cams = len((zhuhai.get("inbound") or {}).get("cameras", []))
    out_cams = len((zhuhai.get("outbound") or {}).get("cameras", []))
    print(f"Updated at: {now_str} HKT")
    print(f"Zhuhai Inbound:  {(zhuhai.get('inbound') or {}).get('level')} ({in_cams} cams)")
    print(f"Zhuhai Outbound: {(zhuhai.get('outbound') or {}).get('level')} ({out_cams} cams)")
    print(f"HK SB Departure: {(hk_sb.get('departure') or {}).get('car_summary')}")
    print(f"HK SB Arrival:   {(hk_sb.get('arrival') or {}).get('car_summary')}")
    if errors:
        print("Warnings:", errors)


if __name__ == "__main__":
    main()
