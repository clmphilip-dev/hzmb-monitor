#!/usr/bin/env python3
"""
Fetch real-time HZMB border status, camera metadata, and optional Amap trip ETA
using direct official APIs with zero external Python dependencies (pure stdlib + openssl):
1. Zhuhai Port official API (POST /web/api/getCongestionInfo) — both Inbound & Outbound
2. HK Security Bureau Easy Boundary JSON API (/bwt/json/hzm_tc.json) — both Departure & Arrival
3. Downloads fallback Zhuhai camera snapshots in case port :5015 is blocked on a viewer's network
4. Optional Amap v5 Driving Direction API when AMAP_API_KEY env var is configured
"""

import base64
import json
import math
import os
import struct
import subprocess
import time
import urllib.request
import zlib
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import quote, urlencode

HKT = timezone(timedelta(hours=8))
OUTPUT = Path("data.json")
HISTORY_OUTPUT = Path("history.json")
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

# Custom Amap road trip: 灝景灣 -> HZMB -> 佛山東 -> 橫荷 -> 鴻福漁港 -> 清遠長隆度假區 A 停車場
TRIP_SHARE_URL = "https://surl.amap.com/rITlTySsgy5"
TRIP_STOPS = [
    {
        "id": "origin",
        "role": "起點",
        "name": "灝景灣",
        "short": "灝景灣",
        "region": "香港青衣",
        "lat": 22.359372,
        "lon": 114.111701,
    },
    {
        "id": "zhuhai_port",
        "role": "途經 1",
        "name": "港珠澳大橋珠海公路口岸",
        "short": "珠海口岸",
        "region": "珠海",
        "lat": 22.204792,
        "lon": 113.581198,
    },
    {
        "id": "foshan_east",
        "role": "途經 2",
        "name": "佛山東服務區（廣州繞城高速三水方向）",
        "short": "佛山東服務區",
        "region": "佛山",
        "lat": 22.842369,
        "lon": 113.164916,
    },
    {
        "id": "henghe",
        "role": "途經 3",
        "name": "橫荷服務區（許廣高速許昌方向）",
        "short": "橫荷服務區",
        "region": "清遠",
        "lat": 23.619086,
        "lon": 113.042760,
    },
    {
        "id": "hongfu",
        "role": "途經 4",
        "name": "鴻福漁港（荷興廣場總店）",
        "short": "鴻福漁港",
        "region": "清遠",
        "lat": 23.655502,
        "lon": 113.050151,
    },
    {
        "id": "destination",
        "role": "終點",
        "name": "清遠長隆度假區 A 停車場",
        "short": "清遠長隆 A 停車場",
        "region": "清遠",
        "lat": 23.581714,
        "lon": 113.158569,
    },
]

HK_PORT_COORD = {"name": "港珠澳大橋香港口岸", "lat": 22.316300, "lon": 113.951000}


def build_amap_dir_url(fname: str, flat: float, flon: float, dname: str, dlat: float, dlon: float) -> str:
    params = urlencode(
        {
            "fname": fname,
            "flat": f"{flat:.6f}",
            "flon": f"{flon:.6f}",
            "dname": dname,
            "dlat": f"{dlat:.6f}",
            "dlon": f"{dlon:.6f}",
            "type": "0",
            "policy": "1",
        }
    )
    return f"https://www.amap.com/ssr/dir?{params}"


def http_request(
    url: str,
    method: str = "GET",
    body: bytes | None = None,
    content_type: str | None = None,
    timeout: int = 20,
) -> bytes:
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

        def probe_cam(cam):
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


def build_route_hk_cctv() -> list:
    """4 key verified live HK Transport Dept cameras along 灝景灣 (Tsing Yi) -> HZMB."""
    return [
        {
            "id": "TC551F",
            "name": "汲水門橋",
            "road": "青嶼幹線（青衣出發往大嶼山）",
            "url": "https://tdcctv.data.one.gov.hk/TC551F.JPG",
        },
        {
            "id": "NL128F",
            "name": "北大嶼山公路近東涌",
            "road": "北大嶼山公路（西行往機場 / 口岸）",
            "url": "https://tdcctv.data.one.gov.hk/NL128F.JPG",
        },
        {
            "id": "NL206F",
            "name": "順朗路近北大嶼山公路",
            "road": "順朗路往港珠澳大橋香港口岸",
            "url": "https://tdcctv.data.one.gov.hk/NL206F.JPG",
        },
        {
            "id": "NL184F",
            "name": "香港口岸出境客車通關廣場",
            "road": "港珠澳大橋香港口岸（北上出境）",
            "url": "https://tdcctv.data.one.gov.hk/NL184F.JPG",
        },
    ]


def _deg2tile_px(lat: float, lon: float, z: int) -> tuple[int, int, int, int]:
    n = 2 ** z
    xf = (lon + 180.0) / 360.0 * n
    lat_r = math.radians(lat)
    yf = (1.0 - math.asinh(math.tan(lat_r)) / math.pi) / 2.0 * n
    return int(xf), int(yf), int((xf - int(xf)) * 256), int((yf - int(yf)) * 256)


def _decode_png(data: bytes):
    """Minimal pure-stdlib PNG decoder for 8-bit RGB/RGBA/indexed Amap traffic tiles."""
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError("Invalid PNG header")
    pos = 8
    w = h = ct = 0
    idat = bytearray()
    palette = []
    trns = b""
    while pos < len(data):
        length = struct.unpack(">I", data[pos : pos + 4])[0]
        ctype = data[pos + 4 : pos + 8]
        chunk = data[pos + 8 : pos + 8 + length]
        pos += 12 + length
        if ctype == b"IHDR":
            w, h, _bd, ct = struct.unpack(">IIBB", chunk[:10])
        elif ctype == b"PLTE":
            palette = [(chunk[i], chunk[i + 1], chunk[i + 2]) for i in range(0, len(chunk), 3)]
        elif ctype == b"tRNS":
            trns = chunk
        elif ctype == b"IDAT":
            idat.extend(chunk)
        elif ctype == b"IEND":
            break
    raw = zlib.decompress(bytes(idat))
    bpp = {6: 4, 2: 3, 3: 1}[ct]
    stride = w * bpp
    recon = bytearray(h * stride)
    for y in range(h):
        ftype = raw[y * (stride + 1)]
        row = raw[y * (stride + 1) + 1 : (y + 1) * (stride + 1)]
        off = y * stride
        prev = (y - 1) * stride
        for x in range(stride):
            v = row[x]
            a = recon[off + x - bpp] if x >= bpp else 0
            b = recon[prev + x] if y > 0 else 0
            c = recon[prev + x - bpp] if (y > 0 and x >= bpp) else 0
            if ftype == 1:
                v = (v + a) & 255
            elif ftype == 2:
                v = (v + b) & 255
            elif ftype == 3:
                v = (v + ((a + b) >> 1)) & 255
            elif ftype == 4:
                p = a + b - c
                pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
                pr = a if (pa <= pb and pa <= pc) else (b if pb <= pc else c)
                v = (v + pr) & 255
            recon[off + x] = v
    return w, h, ct, palette, trns, recon


_AMAP_TILE_MEM_CACHE: dict[tuple[int, int], tuple] = {}


def sample_amap_tile_traffic(leg_sample_points: dict[str, list[tuple[float, float]]]) -> dict[str, dict]:
    """Sample live Amap traffic tiles (tm.amap.com) to compute green/yellow/red traffic ratios per leg."""
    z = 11
    ts = int(time.time() * 1000)
    needed_tiles = set()
    for pts in leg_sample_points.values():
        for lat, lon in pts:
            tx, ty, _, _ = _deg2tile_px(lat, lon, z)
            needed_tiles.add((tx, ty))

    missing_tiles = [coords for coords in needed_tiles if coords not in _AMAP_TILE_MEM_CACHE]

    def fetch_tile(coords):
        tx, ty = coords
        url = f"https://tm.amap.com/trafficengine/mapabc/traffictile?v=1.0&t=1&x={tx}&y={ty}&z={z}&_={ts}"
        last_exc = None
        for attempt in range(3):
            try:
                raw = http_request(url, timeout=15)
                return coords, _decode_png(raw)
            except Exception as exc:
                last_exc = exc
                if attempt < 2:
                    time.sleep(0.8 * (attempt + 1))
        print(f"[amap-tile] failed ({tx},{ty}) after 3 tries: {last_exc}")
        return coords, None

    if missing_tiles:
        with ThreadPoolExecutor(max_workers=3) as pool:
            for coords, decoded in pool.map(fetch_tile, missing_tiles):
                if decoded:
                    _AMAP_TILE_MEM_CACHE[coords] = decoded

    tile_cache = _AMAP_TILE_MEM_CACHE

    results = {}
    for leg_id, pts in leg_sample_points.items():
        g = y_cnt = r_cnt = 0
        for lat, lon in pts:
            tx, ty, px, py = _deg2tile_px(lat, lon, z)
            decoded = tile_cache.get((tx, ty))
            if not decoded:
                continue
            w, h, ct, pal, trns, recon = decoded
            bpp = {6: 4, 2: 3, 3: 1}[ct]
            for yy in range(max(0, py - 24), min(h, py + 24)):
                for xx in range(max(0, px - 24), min(w, px + 24)):
                    i = (yy * w + xx) * bpp
                    if ct == 6:
                        R, G, B, A = recon[i], recon[i + 1], recon[i + 2], recon[i + 3]
                    elif ct == 3:
                        idx = recon[i]
                        R, G, B = pal[idx]
                        A = trns[idx] if idx < len(trns) else 255
                    else:
                        R, G, B, A = recon[i], recon[i + 1], recon[i + 2], 255
                    if A < 128:
                        continue
                    if G > 120 and R < 110 and B < 90:
                        g += 1
                    elif R > 180 and G > 130 and B < 90:
                        y_cnt += 1
                    elif R > 120 and G < 90 and B < 90:
                        r_cnt += 1

        tot = g + y_cnt + r_cnt
        if tot < 30:
            results[leg_id] = None
            continue

        green_pct = round(g * 100.0 / tot, 1)
        yellow_pct = round(y_cnt * 100.0 / tot, 1)
        red_pct = round(r_cnt * 100.0 / tot, 1)
        non_green = yellow_pct + red_pct

        if red_pct >= 10.0 or non_green >= 30.0:
            severity, label = "heavy", "局部擁堵"
        elif red_pct >= 4.0 or non_green >= 16.0:
            severity, label = "busy", "部分緩行"
        elif red_pct >= 1.5 or non_green >= 7.0:
            severity, label = "moderate", "輕微緩行"
        else:
            severity, label = "normal", "暢通"

        results[leg_id] = {
            "severity": severity,
            "status_label": label,
            "green_pct": green_pct,
            "yellow_pct": yellow_pct,
            "red_pct": red_pct,
            "source": "amap_traffic_tile",
        }
    return results


def query_amap_driving(
    api_key: str,
    origin: tuple[float, float],
    destination: tuple[float, float],
    waypoints: list[tuple[float, float]] | None = None,
) -> dict:
    """Call Amap Web Service Driving Direction API v5 with real-time traffic (tmcs & cost)."""
    params = {
        "key": api_key,
        "origin": f"{origin[1]:.6f},{origin[0]:.6f}",
        "destination": f"{destination[1]:.6f},{destination[0]:.6f}",
        "strategy": "32",
        "show_fields": "cost,tmcs",
    }
    if waypoints:
        params["waypoints"] = ";".join(f"{lon:.6f},{lat:.6f}" for lat, lon in waypoints)

    url = f"https://restapi.amap.com/v5/direction/driving?{urlencode(params)}"
    payload = json.loads(http_request(url, timeout=20).decode("utf-8"))
    if payload.get("status") != "1":
        raise RuntimeError(f"Amap API error: {payload.get('info')} ({payload.get('infocode')})")

    paths = (payload.get("route") or {}).get("paths") or []
    if not paths:
        raise RuntimeError("Amap API returned no paths")

    path = paths[0]
    cost = path.get("cost") or {}
    duration_sec = int(float(cost.get("duration") or 0))
    distance_m = int(float(path.get("distance") or 0))
    tolls_cny = int(float(cost.get("tolls") or 0))
    traffic_lights = int(float(cost.get("traffic_lights") or 0))

    slow_m = 0
    jam_m = 0
    severe_m = 0
    jammed_roads = []
    seen_roads = set()

    for step in path.get("steps") or []:
        road_name = (step.get("road_name") or "").strip()
        for tmc in step.get("tmcs") or []:
            st = tmc.get("tmc_status") or ""
            d = int(float(tmc.get("tmc_distance") or 0))
            if st == "缓行":
                slow_m += d
            elif st == "拥堵":
                jam_m += d
                if road_name and road_name not in seen_roads:
                    seen_roads.add(road_name)
                    jammed_roads.append(road_name)
            elif st == "严重拥堵":
                severe_m += d
                if road_name and road_name not in seen_roads:
                    seen_roads.add(road_name)
                    jammed_roads.append(road_name)

    if severe_m >= 500 or jam_m >= 3000:
        severity, status_label = "heavy", "局部擁堵"
    elif jam_m >= 800 or slow_m >= 4000:
        severity, status_label = "busy", "部分緩行"
    elif slow_m >= 1000:
        severity, status_label = "moderate", "輕微緩行"
    else:
        severity, status_label = "normal", "全線暢通"

    return {
        "duration_min": max(1, round(duration_sec / 60)),
        "distance_km": round(distance_m / 1000, 1),
        "tolls_cny": tolls_cny,
        "traffic_lights": traffic_lights,
        "slow_km": round(slow_m / 1000, 1),
        "jam_km": round((jam_m + severe_m) / 1000, 1),
        "jammed_roads": jammed_roads[:5],
        "severity": severity,
        "status_label": status_label,
    }


def _aggregate_amap_total(
    legs: list[dict],
    now_dt: datetime,
    bridge_km: float = 42.0,
    bridge_min: int = 35,
) -> dict:
    """Combine live Mainland Amap leg metrics with HK/HZMB estimates so HK abroad-quota limits never block totals."""
    live_legs = [l for l in legs if l.get("live")]
    if not live_legs:
        return {"enabled": False, "error": None, "total": None}

    sev_rank = {"unknown": 0, "normal": 1, "moderate": 2, "busy": 3, "heavy": 4}
    label_map = {
        "normal": "全線暢通",
        "moderate": "大致暢通（局部輕微緩行）",
        "busy": "部分路段緩行",
        "heavy": "注意局部擁堵",
    }

    total_min = bridge_min
    total_km = bridge_km
    tolls_cny = 0
    traffic_lights = 0
    slow_km = 0.0
    jam_km = 0.0
    jammed_roads = []
    seen_roads = set()
    worst_sev = "normal"

    for leg in legs:
        live = leg.get("live")
        if live:
            total_min += int(live.get("duration_min") or 0)
            total_km += float(live.get("distance_km") or 0)
            tolls_cny += int(live.get("tolls_cny") or 0)
            traffic_lights += int(live.get("traffic_lights") or 0)
            slow_km += float(live.get("slow_km") or 0)
            jam_km += float(live.get("jam_km") or 0)
            for r in live.get("jammed_roads") or []:
                if r not in seen_roads:
                    seen_roads.add(r)
                    jammed_roads.append(r)
            sev = live.get("severity", "normal")
        else:
            total_min += int(leg.get("baseline_min") or 0)
            total_km += float(leg.get("baseline_km") or 0)
            sev = (leg.get("tile_traffic") or {}).get("severity", "normal")

        if sev_rank.get(sev, 0) > sev_rank.get(worst_sev, 0):
            worst_sev = sev

    eta_dt = now_dt + timedelta(minutes=total_min)
    return {
        "enabled": True,
        "error": None,
        "total": {
            "duration_min": total_min,
            "distance_km": round(total_km, 1),
            "tolls_cny": tolls_cny,
            "traffic_lights": traffic_lights,
            "slow_km": round(slow_km, 1),
            "jam_km": round(jam_km, 1),
            "jammed_roads": jammed_roads[:5],
            "severity": worst_sev,
            "status_label": label_map.get(worst_sev, "暢通"),
            "eta_clock_hkt": eta_dt.strftime("%H:%M"),
        },
    }


def build_trip_route(now_dt: datetime, prev_route: dict | None = None) -> dict:
    """Build the Qingyuan Chimelong route monitor payload with live Amap traffic status."""
    stops = TRIP_STOPS
    s_origin, s_zh, s_fs, s_hh, s_hf, s_dest = stops
    prev_legs_by_id = {
        leg["id"]: leg for leg in (prev_route or {}).get("legs") or [] if isinstance(leg, dict) and leg.get("id")
    }

    leg_defs = [
        {
            "id": "hk_to_port",
            "badge": "第 1 段 · 香港段",
            "title": "灝景灣 → 港珠澳大橋香港口岸",
            "highway": "青嶼幹線 · 北大嶼山公路 · 順朗路",
            "baseline_km": 23.8,
            "baseline_min": 27,
            "skip_amap_api": True,
            "from": {"name": s_origin["name"], "lat": s_origin["lat"], "lon": s_origin["lon"]},
            "to": HK_PORT_COORD,
            "samples": [(22.359, 114.112), (22.345, 114.060), (22.320, 114.000), (22.316, 113.951)],
        },
        {
            "id": "zh_to_foshan",
            "badge": "第 2 段 · 珠佛高速段",
            "title": "珠海口岸 → 佛山東服務區",
            "highway": "廣澳高速 · 廣州繞城高速（三水方向）",
            "baseline_km": 104.8,
            "baseline_min": 82,
            "from": {"name": s_zh["name"], "lat": s_zh["lat"], "lon": s_zh["lon"]},
            "to": {"name": s_fs["name"], "lat": s_fs["lat"], "lon": s_fs["lon"]},
            "samples": [(22.205, 113.581), (22.350, 113.530), (22.520, 113.430), (22.680, 113.300), (22.842, 113.165)],
        },
        {
            "id": "foshan_to_henghe",
            "badge": "第 3 段 · 廣清高速段",
            "title": "佛山東服務區 → 橫荷服務區",
            "highway": "許廣高速（許昌方向 / 廣清段）",
            "baseline_km": 109.1,
            "baseline_min": 84,
            "from": {"name": s_fs["name"], "lat": s_fs["lat"], "lon": s_fs["lon"]},
            "to": {"name": s_hh["name"], "lat": s_hh["lat"], "lon": s_hh["lon"]},
            "samples": [(22.842, 113.165), (23.020, 113.160), (23.220, 113.150), (23.420, 113.100), (23.619, 113.043)],
        },
        {
            "id": "henghe_to_hongfu",
            "badge": "第 4 段 · 餐飲段",
            "title": "橫荷服務區 → 鴻福漁港（荷興廣場總店）",
            "highway": "清遠市區路段",
            "baseline_km": 7.3,
            "baseline_min": 10,
            "from": {"name": s_hh["name"], "lat": s_hh["lat"], "lon": s_hh["lon"]},
            "to": {"name": s_hf["name"], "lat": s_hf["lat"], "lon": s_hf["lon"]},
            "samples": [(23.619, 113.043), (23.638, 113.046), (23.656, 113.050)],
        },
        {
            "id": "hongfu_to_chimelong",
            "badge": "第 5 段 · 終點段",
            "title": "鴻福漁港 → 清遠長隆度假區 A 停車場",
            "highway": "清遠長隆大道 / 磁浮周邊路段",
            "baseline_km": 21.4,
            "baseline_min": 31,
            "from": {"name": s_hf["name"], "lat": s_hf["lat"], "lon": s_hf["lon"]},
            "to": {"name": s_dest["name"], "lat": s_dest["lat"], "lon": s_dest["lon"]},
            "samples": [(23.656, 113.050), (23.620, 113.105), (23.582, 113.159)],
        },
    ]

    api_key = os.environ.get("AMAP_API_KEY", "").strip()
    tile_traffic_map = sample_amap_tile_traffic({leg["id"]: leg["samples"] for leg in leg_defs})

    sev_rank = {"unknown": 0, "normal": 1, "moderate": 2, "busy": 3, "heavy": 4}
    worst_sev = "normal"

    legs = []
    for leg in leg_defs:
        prev_leg = prev_legs_by_id.get(leg["id"]) or {}
        tile_tr = tile_traffic_map.get(leg["id"]) or prev_leg.get("tile_traffic")
        leg_out = {
            "id": leg["id"],
            "badge": leg["badge"],
            "title": leg["title"],
            "highway": leg["highway"],
            "baseline_km": leg["baseline_km"],
            "baseline_min": leg["baseline_min"],
            "amap_url": build_amap_dir_url(
                leg["from"]["name"],
                leg["from"]["lat"],
                leg["from"]["lon"],
                leg["to"]["name"],
                leg["to"]["lat"],
                leg["to"]["lon"],
            ),
            "tile_traffic": tile_tr,
            "live": None,
        }
        if api_key and not leg.get("skip_amap_api"):
            try:
                leg_out["live"] = query_amap_driving(
                    api_key,
                    (leg["from"]["lat"], leg["from"]["lon"]),
                    (leg["to"]["lat"], leg["to"]["lon"]),
                )
            except Exception as exc:
                print(f"[amap] leg {leg['id']} failed: {exc}")
                leg_out["live"] = prev_leg.get("live")

        eff_sev = (leg_out["live"] or tile_tr or {}).get("severity", "unknown")
        if sev_rank.get(eff_sev, 0) > sev_rank.get(worst_sev, 0):
            worst_sev = eff_sev
        legs.append(leg_out)

    amap_live = _aggregate_amap_total(legs, now_dt)

    overall_label_map = {
        "normal": "全線暢通",
        "moderate": "大致暢通（局部輕微緩行）",
        "busy": "部分路段緩行",
        "heavy": "注意局部擁堵",
    }

    return {
        "name": "灝景灣 → 港珠澳大橋 → 清遠長隆",
        "subtitle": "途經珠海口岸 · 佛山東服務區 · 橫荷服務區 · 鴻福漁港",
        "share_url": TRIP_SHARE_URL,
        "overall_severity": worst_sev,
        "overall_label": overall_label_map.get(worst_sev, "暢通"),
        "baseline_total_km": 308,
        "baseline_total_min": 270,
        "stops": stops,
        "legs": legs,
        "hk_cctv": build_route_hk_cctv(),
        "amap_live": amap_live,
    }


def build_return_hk_cctv() -> list:
    """4 key verified live HK Transport Dept cameras along HZMB HK Port -> 灝景灣 (Tsing Yi)."""
    return [
        {
            "id": "NL131F",
            "name": "香港口岸入境客車通關廣場",
            "road": "港珠澳大橋香港口岸（回港入境）",
            "url": "https://tdcctv.data.one.gov.hk/NL131F.JPG",
        },
        {
            "id": "NL206F",
            "name": "順朗路近北大嶼山公路",
            "road": "順朗路接駁北大嶼山公路",
            "url": "https://tdcctv.data.one.gov.hk/NL206F.JPG",
        },
        {
            "id": "NL128F",
            "name": "北大嶼山公路近東涌",
            "road": "北大嶼山公路（東行往市區 / 青衣）",
            "url": "https://tdcctv.data.one.gov.hk/NL128F.JPG",
        },
        {
            "id": "TC551F",
            "name": "汲水門橋",
            "road": "青嶼幹線（回青衣 / 灝景灣）",
            "url": "https://tdcctv.data.one.gov.hk/TC551F.JPG",
        },
    ]


def build_return_route(now_dt: datetime, prev_route: dict | None = None) -> dict:
    """Build the return route monitor payload: 清遠新世界酒店 -> 佛山東服務區(南沙方向) -> 珠海口岸 -> 灝景灣."""
    return_share_url = "https://surl.amap.com/Jh3877s23Si"
    prev_legs_by_id = {
        leg["id"]: leg for leg in (prev_route or {}).get("legs") or [] if isinstance(leg, dict) and leg.get("id")
    }
    stops = [
        {
            "id": "origin",
            "role": "起點",
            "name": "清遠新世界酒店",
            "short": "清遠新世界酒店",
            "region": "清遠清新",
            "lat": 23.616551,
            "lon": 112.792145,
        },
        {
            "id": "foshan_east_ns",
            "role": "途經 1",
            "name": "佛山東服務區（廣州繞城高速南沙方向）",
            "short": "佛山東服務區（南沙方向）",
            "region": "佛山",
            "lat": 22.840974,
            "lon": 113.164969,
        },
        {
            "id": "zhuhai_port",
            "role": "途經 2",
            "name": "港珠澳大橋珠海公路口岸",
            "short": "珠海口岸",
            "region": "珠海",
            "lat": 22.204792,
            "lon": 113.581198,
        },
        {
            "id": "destination",
            "role": "終點",
            "name": "灝景灣",
            "short": "灝景灣",
            "region": "香港青衣",
            "lat": 22.359372,
            "lon": 114.111700,
        },
    ]

    s_hotel, s_fs, s_zh, s_home = stops

    leg_defs = [
        {
            "id": "hotel_to_foshan",
            "badge": "第 1 段 · 清遠 → 佛山高速段",
            "title": "清遠新世界酒店 → 佛山東服務區（南沙方向）",
            "highway": "許廣高速 / 汕湛高速 · 廣州繞城高速（南沙方向）",
            "baseline_km": 122.6,
            "baseline_min": 105,
            "from": {"name": s_hotel["name"], "lat": s_hotel["lat"], "lon": s_hotel["lon"]},
            "to": {"name": s_fs["name"], "lat": s_fs["lat"], "lon": s_fs["lon"]},
            "samples": [
                (23.617, 112.792),
                (23.420, 112.920),
                (23.220, 113.020),
                (23.020, 113.120),
                (22.841, 113.165),
            ],
        },
        {
            "id": "foshan_to_zhuhai",
            "badge": "第 2 段 · 佛山 → 珠海高速段",
            "title": "佛山東服務區（南沙方向）→ 港珠澳大橋珠海口岸",
            "highway": "廣州繞城高速 · 廣澳高速往珠海口岸",
            "baseline_km": 103.7,
            "baseline_min": 81,
            "from": {"name": s_fs["name"], "lat": s_fs["lat"], "lon": s_fs["lon"]},
            "to": {"name": s_zh["name"], "lat": s_zh["lat"], "lon": s_zh["lon"]},
            "samples": [
                (22.841, 113.165),
                (22.680, 113.300),
                (22.520, 113.430),
                (22.350, 113.530),
                (22.205, 113.581),
            ],
        },
        {
            "id": "hkport_to_home",
            "badge": "第 3 段 · 香港回程段",
            "title": "港珠澳大橋香港口岸 → 灝景灣",
            "highway": "順朗路 · 北大嶼山公路 · 青嶼幹線（東行）",
            "baseline_km": 22.4,
            "baseline_min": 24,
            "skip_amap_api": True,
            "from": HK_PORT_COORD,
            "to": {"name": s_home["name"], "lat": s_home["lat"], "lon": s_home["lon"]},
            "samples": [(22.316, 113.951), (22.320, 114.000), (22.345, 114.060), (22.359, 114.112)],
        },
    ]

    api_key = os.environ.get("AMAP_API_KEY", "").strip()
    tile_traffic_map = sample_amap_tile_traffic({leg["id"]: leg["samples"] for leg in leg_defs})

    sev_rank = {"unknown": 0, "normal": 1, "moderate": 2, "busy": 3, "heavy": 4}
    worst_sev = "normal"

    legs = []
    for leg in leg_defs:
        prev_leg = prev_legs_by_id.get(leg["id"]) or {}
        tile_tr = tile_traffic_map.get(leg["id"]) or prev_leg.get("tile_traffic")
        leg_out = {
            "id": leg["id"],
            "badge": leg["badge"],
            "title": leg["title"],
            "highway": leg["highway"],
            "baseline_km": leg["baseline_km"],
            "baseline_min": leg["baseline_min"],
            "amap_url": build_amap_dir_url(
                leg["from"]["name"],
                leg["from"]["lat"],
                leg["from"]["lon"],
                leg["to"]["name"],
                leg["to"]["lat"],
                leg["to"]["lon"],
            ),
            "tile_traffic": tile_tr,
            "live": None,
        }
        if api_key and not leg.get("skip_amap_api"):
            try:
                leg_out["live"] = query_amap_driving(
                    api_key,
                    (leg["from"]["lat"], leg["from"]["lon"]),
                    (leg["to"]["lat"], leg["to"]["lon"]),
                )
            except Exception as exc:
                print(f"[amap] return leg {leg['id']} failed: {exc}")
                leg_out["live"] = prev_leg.get("live")

        eff_sev = (leg_out["live"] or tile_tr or {}).get("severity", "unknown")
        if sev_rank.get(eff_sev, 0) > sev_rank.get(worst_sev, 0):
            worst_sev = eff_sev
        legs.append(leg_out)

    amap_live = _aggregate_amap_total(legs, now_dt)

    overall_label_map = {
        "normal": "全線暢通",
        "moderate": "大致暢通（局部輕微緩行）",
        "busy": "部分路段緩行",
        "heavy": "注意局部擁堵",
    }

    return {
        "name": "清遠新世界酒店 → 港珠澳大橋 → 灝景灣",
        "subtitle": "回程途經佛山東服務區（南沙方向）· 港珠澳大橋珠海口岸",
        "share_url": return_share_url,
        "overall_severity": worst_sev,
        "overall_label": overall_label_map.get(worst_sev, "暢通"),
        "baseline_total_km": 291,
        "baseline_total_min": 245,
        "stops": stops,
        "legs": legs,
        "hk_cctv": build_return_hk_cctv(),
        "amap_live": amap_live,
    }


ZH_STATE_META = {
    3: ("順暢", "normal"),
    4: ("輕微繁忙", "moderate"),
    5: ("繁忙", "busy"),
    6: ("非常擁堵", "heavy"),
}


def load_existing_history() -> list:
    """Load rolling 6-hour queue history from live GitHub Pages or local disk."""
    live_url = os.environ.get("LIVE_HISTORY_SEED_URL", "https://clmphilip-dev.github.io/hzmb-monitor/history.json")
    if live_url:
        try:
            raw = http_request(f"{live_url}?t={int(time.time())}", timeout=10)
            parsed = json.loads(raw.decode("utf-8"))
            if isinstance(parsed, list):
                return parsed
        except Exception:
            pass
    if HISTORY_OUTPUT.exists():
        try:
            parsed = json.loads(HISTORY_OUTPUT.read_text(encoding="utf-8"))
            if isinstance(parsed, list):
                return parsed
        except Exception:
            pass
    return []


def _sb_max_wait(car_obj: dict | None) -> int | None:
    if not car_obj:
        return None
    waits = [
        int(loc["wait_min"])
        for loc in (car_obj.get("locations") or [])
        if loc.get("wait_min") is not None and str(loc.get("wait_min")).isdigit()
    ]
    return max(waits) if waits else None


def update_history(history: list, now_dt: datetime, zhuhai: dict, hk_sb: dict, trip_route: dict, return_route: dict) -> list:
    """Append current snapshot to rolling 6-hour history (deduplicating within 3-minute buckets)."""
    now_ts = int(now_dt.timestamp())
    cutoff = now_ts - 6 * 3600
    pruned = [pt for pt in history if isinstance(pt, dict) and (pt.get("ts") or 0) >= cutoff]

    point = {
        "ts": now_ts,
        "t": now_dt.strftime("%H:%M"),
        "zh_in": (zhuhai.get("inbound") or {}).get("state"),
        "zh_out": (zhuhai.get("outbound") or {}).get("state"),
        "hk_dep": _sb_max_wait((hk_sb.get("departure") or {}).get("car")),
        "hk_dep_sev": ((hk_sb.get("departure") or {}).get("car") or {}).get("severity", "unknown"),
        "hk_arr": _sb_max_wait((hk_sb.get("arrival") or {}).get("car")),
        "hk_arr_sev": ((hk_sb.get("arrival") or {}).get("car") or {}).get("severity", "unknown"),
        "trip_sev": ((trip_route.get("amap_live") or {}).get("total") or {}).get("severity")
        or trip_route.get("overall_severity", "unknown"),
        "ret_sev": ((return_route.get("amap_live") or {}).get("total") or {}).get("severity")
        or return_route.get("overall_severity", "unknown"),
    }

    if pruned and now_ts - int(pruned[-1].get("ts") or 0) < 180:
        pruned[-1] = point
    else:
        pruned.append(point)

    return pruned[-72:]


def _fmt_span_label(span_min: int) -> str:
    if span_min >= 90:
        hrs = round(span_min / 60)
        return f"近 {hrs} 小時"
    if span_min >= 50:
        return "近 1 小時"
    return f"近 {max(5, span_min)} 分鐘"


def _build_zh_trend(history: list, key: str) -> dict:
    pts = [p for p in history if p.get(key) in ZH_STATE_META]
    if not pts:
        return {"direction": "init", "arrow": "•", "tone": "steady", "text": "暫無趨勢資料", "bars": []}

    bars = [
        {
            "t": p["t"],
            "sev": ZH_STATE_META[p[key]][1],
            "tip": f"{p['t']} {ZH_STATE_META[p[key]][0]}",
        }
        for p in pts[-24:]
    ]

    cur_pt = pts[-1]
    cur_state = cur_pt[key]
    cur_label, cur_sev = ZH_STATE_META[cur_state]

    if len(pts) < 2:
        return {
            "direction": "init",
            "arrow": "•",
            "tone": "steady",
            "text": f"剛開始追蹤趨勢（目前「{cur_label}」，每 5 分鐘記錄）",
            "bars": bars,
        }

    # Compare against ~60 minutes ago (or earliest available within 60 min)
    target_ts = cur_pt["ts"] - 3600
    recent = [p for p in pts if p["ts"] >= target_ts]
    if len(recent) < 2:
        recent = pts[-min(len(pts), 12) :]

    first_pt = recent[0]
    span_min = max(5, round((cur_pt["ts"] - first_pt["ts"]) / 60))
    span_txt = _fmt_span_label(span_min)

    states = [p[key] for p in recent]
    peak = max(states)
    low = min(states)

    if cur_state > first_pt[key]:
        prev_label = ZH_STATE_META[first_pt[key]][0]
        return {
            "direction": "up",
            "arrow": "↑",
            "tone": "worse",
            "text": f"{span_txt}由「{prev_label}」升至「{cur_label}」（車流增加）",
            "bars": bars,
        }
    if cur_state < first_pt[key]:
        prev_label = ZH_STATE_META[first_pt[key]][0]
        return {
            "direction": "down",
            "arrow": "↓",
            "tone": "better",
            "text": f"{span_txt}由「{prev_label}」回落至「{cur_label}」（正在消散）",
            "bars": bars,
        }
    if cur_state < peak:
        peak_label = ZH_STATE_META[peak][0]
        return {
            "direction": "down",
            "arrow": "↓",
            "tone": "better",
            "text": f"已從早前「{peak_label}」回落至「{cur_label}」",
            "bars": bars,
        }
    if cur_state > low:
        return {
            "direction": "up",
            "arrow": "↑",
            "tone": "worse",
            "text": f"{span_txt}曾短暫回落，現維持「{cur_label}」",
            "bars": bars,
        }

    # Steady over the whole window
    full_span = max(5, round((cur_pt["ts"] - pts[0]["ts"]) / 60))
    all_same = all(p[key] == cur_state for p in pts)
    steady_span = _fmt_span_label(full_span if all_same else span_min)
    tone = "warn" if cur_sev in ("busy", "heavy") else "steady"
    return {
        "direction": "flat",
        "arrow": "→",
        "tone": tone,
        "text": f"{steady_span}持續「{cur_label}」",
        "bars": bars,
    }


def _build_hk_trend(history: list, wait_key: str, sev_key: str) -> dict:
    pts = [p for p in history if p.get(wait_key) is not None]
    if not pts:
        return {"direction": "init", "arrow": "•", "tone": "steady", "text": "暫無趨勢資料", "bars": []}

    bars = [
        {
            "t": p["t"],
            "sev": p.get(sev_key, "normal"),
            "tip": f"{p['t']} 約 {p[wait_key]} 分鐘",
        }
        for p in pts[-24:]
    ]

    cur_pt = pts[-1]
    cur_val = int(cur_pt[wait_key])
    cur_sev = cur_pt.get(sev_key, "normal")

    if len(pts) < 2:
        return {
            "direction": "init",
            "arrow": "•",
            "tone": "steady",
            "text": f"剛開始追蹤趨勢（目前約 {cur_val} 分鐘）",
            "bars": bars,
        }

    target_ts = cur_pt["ts"] - 3600
    recent = [p for p in pts if p["ts"] >= target_ts]
    if len(recent) < 2:
        recent = pts[-min(len(pts), 12) :]

    first_pt = recent[0]
    first_val = int(first_pt[wait_key])
    span_min = max(5, round((cur_pt["ts"] - first_pt["ts"]) / 60))
    span_txt = _fmt_span_label(span_min)

    if cur_val >= first_val + 5:
        return {
            "direction": "up",
            "arrow": "↑",
            "tone": "worse",
            "text": f"{span_txt}由 {first_val} 分鐘升至 {cur_val} 分鐘",
            "bars": bars,
        }
    if cur_val <= first_val - 5:
        return {
            "direction": "down",
            "arrow": "↓",
            "tone": "better",
            "text": f"{span_txt}由 {first_val} 分鐘回落至 {cur_val} 分鐘",
            "bars": bars,
        }

    full_span = max(5, round((cur_pt["ts"] - pts[0]["ts"]) / 60))
    all_steady = all(abs(int(p[wait_key]) - cur_val) < 5 for p in pts)
    steady_span = _fmt_span_label(full_span if all_steady else span_min)
    tone = "warn" if cur_sev in ("busy", "heavy") else "steady"
    return {
        "direction": "flat",
        "arrow": "→",
        "tone": tone,
        "text": f"{steady_span}穩定維持約 {cur_val} 分鐘",
        "bars": bars,
    }


def compute_trends(history: list) -> dict:
    return {
        "samples": len(history),
        "zh_inbound": _build_zh_trend(history, "zh_in"),
        "zh_outbound": _build_zh_trend(history, "zh_out"),
        "hk_departure": _build_hk_trend(history, "hk_dep", "hk_dep_sev"),
        "hk_arrival": _build_hk_trend(history, "hk_arr", "hk_arr_sev"),
    }


def send_telegram_message(token: str, chat_id: str, text: str) -> bool:
    url = f"https://api.telegram.org/bot{token}/sendMessage"
    payload = json.dumps(
        {
            "chat_id": chat_id,
            "text": text,
            "disable_web_page_preview": True,
        }
    ).encode("utf-8")
    try:
        resp = json.loads(http_request(url, method="POST", body=payload, content_type="application/json", timeout=15).decode("utf-8"))
        if resp.get("ok"):
            print("[telegram] notification sent")
            return True
        print(f"[telegram] API rejected: {resp}")
    except Exception as exc:
        print(f"[telegram] send failed: {exc}")
    return False


def _fmt_mins_tc(mins: int | None) -> str:
    if mins is None:
        return "--"
    h, m = divmod(int(mins), 60)
    return f"{h} 小時 {m} 分" if h else f"{m} 分鐘"


def maybe_send_telegram(prev_data: dict, cur_data: dict) -> None:
    """Send smart, non-spammy Telegram alerts on meaningful border or highway state changes."""
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    chat_id = os.environ.get("TELEGRAM_CHAT_ID", "").strip()
    if not token or not chat_id:
        return

    site_url = "https://clmphilip-dev.github.io/hzmb-monitor/"
    is_test = os.environ.get("TEST_TELEGRAM", "").strip().lower() == "true"

    cur_zh_in = (cur_data.get("zhuhai") or {}).get("inbound") or {}
    cur_zh_out = (cur_data.get("zhuhai") or {}).get("outbound") or {}
    cur_hk_dep = (cur_data.get("hk_sb") or {}).get("departure") or {}
    cur_hk_arr = (cur_data.get("hk_sb") or {}).get("arrival") or {}
    cur_trip = cur_data.get("trip_route") or {}
    cur_ret = cur_data.get("return_route") or {}

    if is_test:
        trip_total = (cur_trip.get("amap_live") or {}).get("total")
        ret_total = (cur_ret.get("amap_live") or {}).get("total")
        trip_txt = (
            f"{trip_total['status_label']}（{_fmt_mins_tc(trip_total['duration_min'])}，預計 {trip_total['eta_clock_hkt']} 到）"
            if trip_total
            else cur_trip.get("overall_label", "--")
        )
        ret_txt = (
            f"{ret_total['status_label']}（{_fmt_mins_tc(ret_total['duration_min'])}，預計 {ret_total['eta_clock_hkt']} 到）"
            if ret_total
            else cur_ret.get("overall_label", "--")
        )
        msg = (
            f"✅ 港珠澳口岸監察 Telegram 通知測試成功\n"
            f"時間：{cur_data.get('updated_at')} HKT\n\n"
            f"• 香港出境私家車：{cur_hk_dep.get('car_summary', '--')}\n"
            f"• 珠海入境：{cur_zh_in.get('level', '--')}（{cur_zh_in.get('summary', '--')}）\n"
            f"• 珠海出境：{cur_zh_out.get('level', '--')}（{cur_zh_out.get('summary', '--')}）\n"
            f"• 香港入境私家車：{cur_hk_arr.get('car_summary', '--')}\n"
            f"• 去程清遠長隆：{trip_txt}\n"
            f"• 回程返灝景灣：{ret_txt}\n\n"
            f"即時畫面：{site_url}"
        )
        send_telegram_message(token, chat_id, msg)
        return

    if not prev_data:
        return

    alerts = []

    # 1. Zhuhai Inbound transitions
    prev_in = (prev_data.get("zhuhai") or {}).get("inbound") or {}
    p_in_st, c_in_st = prev_in.get("state"), cur_zh_in.get("state")
    if p_in_st and c_in_st and p_in_st != c_in_st:
        if p_in_st >= 5 and c_in_st <= 4:
            alerts.append(
                f"🟢 北上好時機：珠海入境由「{prev_in.get('level')}」回落至「{cur_zh_in.get('level')}」（{cur_zh_in.get('summary')}）"
            )
        elif c_in_st >= 5 and c_in_st > p_in_st:
            alerts.append(
                f"🔴 珠海入境轉塞：由「{prev_in.get('level')}」升至「{cur_zh_in.get('level')}」（{cur_zh_in.get('summary')}）"
            )

    # 2. Zhuhai Outbound transitions
    prev_out = (prev_data.get("zhuhai") or {}).get("outbound") or {}
    p_out_st, c_out_st = prev_out.get("state"), cur_zh_out.get("state")
    if p_out_st and c_out_st and p_out_st != c_out_st:
        if p_out_st >= 5 and c_out_st <= 4:
            alerts.append(
                f"🟢 回港好時機：珠海出境由「{prev_out.get('level')}」回落至「{cur_zh_out.get('level')}」（{cur_zh_out.get('summary')}）"
            )
        elif c_out_st >= 5 and c_out_st > p_out_st:
            alerts.append(
                f"🔴 珠海出境轉塞：由「{prev_out.get('level')}」升至「{cur_zh_out.get('level')}」（{cur_zh_out.get('summary')}）"
            )

    # 3. HK SB Private Car transitions (normal <-> busy/heavy)
    for key, label in (("departure", "香港出境私家車"), ("arrival", "香港入境私家車")):
        p_car = ((prev_data.get("hk_sb") or {}).get(key) or {}).get("car") or {}
        c_block = (cur_data.get("hk_sb") or {}).get(key) or {}
        c_car = c_block.get("car") or {}
        p_sev, c_sev = p_car.get("severity"), c_car.get("severity")
        if p_sev and c_sev and p_sev != c_sev:
            if p_sev in ("busy", "heavy") and c_sev == "normal":
                alerts.append(f"🟢 {label}恢復「正常」（{c_block.get('car_summary', '--')}）")
            elif c_sev in ("busy", "heavy"):
                alerts.append(f"🟠 {label}轉為「{c_car.get('status_label')}」（{c_block.get('car_summary', '--')}）")

    # 4. Qingyuan Outbound / Return highway congestion alerts
    for route_key, route_label in (("trip_route", "去程清遠長隆高速"), ("return_route", "回程返港高速")):
        p_rt = prev_data.get(route_key) or {}
        c_rt = cur_data.get(route_key) or {}
        p_tot = (p_rt.get("amap_live") or {}).get("total") or {}
        c_tot = (c_rt.get("amap_live") or {}).get("total") or {}
        p_sev = p_tot.get("severity") or p_rt.get("overall_severity")
        c_sev = c_tot.get("severity") or c_rt.get("overall_severity")
        if p_sev and c_sev and p_sev != c_sev:
            if c_sev == "heavy":
                roads = "、".join(c_tot.get("jammed_roads") or [])
                detail = f"（擁堵：{roads}）" if roads else ""
                eta = f"，車程 {_fmt_mins_tc(c_tot.get('duration_min'))}" if c_tot.get("duration_min") else ""
                alerts.append(f"🔴 {route_label}出現「局部擁堵」{detail}{eta}")
            elif p_sev == "heavy" and c_sev == "normal":
                alerts.append(f"🟢 {route_label}已恢復「全線暢通」")

    if not alerts:
        return

    body = (
        f"🚗 港珠澳及清遠路況變動提醒（{cur_data.get('updated_at')} HKT）\n\n"
        + "\n".join(f"• {a}" for a in alerts)
        + f"\n\n即時監察：{site_url}"
    )
    send_telegram_message(token, chat_id, body)


def load_existing_seed() -> dict:
    """Load previous data.json from live GitHub Pages (preferred) or local disk for outage fallback."""
    live_url = os.environ.get("LIVE_DATA_SEED_URL", "https://clmphilip-dev.github.io/hzmb-monitor/data.json")
    if live_url:
        try:
            raw = http_request(f"{live_url}?t={int(time.time())}", timeout=10)
            return json.loads(raw.decode("utf-8"))
        except Exception:
            pass
    if OUTPUT.exists():
        try:
            return json.loads(OUTPUT.read_text(encoding="utf-8"))
        except Exception:
            pass
    return {}


def main():
    now_dt = datetime.now(HKT)
    now_str = now_dt.strftime("%Y-%m-%d %H:%M:%S")
    now_iso = now_dt.isoformat(timespec="seconds")
    now_ts = int(now_dt.timestamp())

    existing = load_existing_seed()
    existing_history = load_existing_history()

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

    trip_route = build_trip_route(now_dt, existing.get("trip_route"))
    return_route = build_return_route(now_dt, existing.get("return_route"))

    history = update_history(existing_history, now_dt, zhuhai, hk_sb, trip_route, return_route)
    trends = compute_trends(history)

    data = {
        "updated_at": now_str,
        "updated_iso": now_iso,
        "updated_ts": now_ts,
        "timezone": "Asia/Hong_Kong (UTC+8)",
        "zhuhai": zhuhai,
        "hk_sb": hk_sb,
        "trends": trends,
        "hk_cctv": build_hk_cctv(),
        "trip_route": trip_route,
        "return_route": return_route,
        "hkemobility_url": "https://www.hkemobility.gov.hk/tc/traffic-information/live/cctv",
        "errors": errors,
    }

    OUTPUT.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    HISTORY_OUTPUT.write_text(json.dumps(history, ensure_ascii=False) + "\n", encoding="utf-8")

    maybe_send_telegram(existing, data)

    in_cams = len((zhuhai.get("inbound") or {}).get("cameras", []))
    out_cams = len((zhuhai.get("outbound") or {}).get("cameras", []))
    print(f"Updated at: {now_str} HKT (history points: {len(history)})")
    print(f"Zhuhai Inbound:  {(zhuhai.get('inbound') or {}).get('level')} ({in_cams} cams) | {trends['zh_inbound']['text']}")
    print(f"Zhuhai Outbound: {(zhuhai.get('outbound') or {}).get('level')} ({out_cams} cams) | {trends['zh_outbound']['text']}")
    print(f"HK SB Departure: {(hk_sb.get('departure') or {}).get('car_summary')}")
    print(f"HK SB Arrival:   {(hk_sb.get('arrival') or {}).get('car_summary')}")
    print(f"Outbound Trip:   {trip_route['overall_label']}")
    print(f"Return Trip:     {return_route['overall_label']}")
    if errors:
        print("Warnings:", errors)


if __name__ == "__main__":
    main()
