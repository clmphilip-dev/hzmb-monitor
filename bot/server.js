"use strict";

const http = require("http");
const crypto = require("crypto");

const PORT = Number(process.env.PORT) || 8080;
const SITE_URL = "https://clmphilip-dev.github.io/hzmb-monitor/";
const RETURN_URL = "https://clmphilip-dev.github.io/hzmb-monitor/return.html";
const DATA_JSON_URL = "https://clmphilip-dev.github.io/hzmb-monitor/data.json";
const SB_JSON_URL = "https://www.sb.gov.hk/bwt/json/hzm_tc.json";
const ZHUHAI_BASE = "https://traffic-info.gzazhka.com:5015";
const ZHUHAI_AES_KEY = Buffer.from("16180339887498948482094371658865", "utf8");
const ZHUHAI_AES_IV = Buffer.from("1618033988749894", "utf8");
const USER_AGENT =
  "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36";

const SB_STATUS_MAP = {
  1: { label: "正常", severity: "normal" },
  2: { label: "繁忙", severity: "busy" },
  3: { label: "非常繁忙", severity: "heavy" },
  9: { label: "非服務時間", severity: "closed" },
  0: { label: "暫無數據", severity: "unknown" },
};

const REPLY_KEYBOARD = {
  keyboard: [
    [{ text: "🚦 雙向現況" }, { text: "🚗 去程清遠" }],
    [{ text: "🏠 回程返港" }, { text: "📷 口岸鏡頭" }],
    [{ text: "⬆️ 北上過關" }, { text: "⬇️ 南下回港" }],
  ],
  resize_keyboard: true,
  is_persistent: true,
};

function nowHktString() {
  const dt = new Date(Date.now() + 8 * 3600 * 1000);
  const pad = (n) => String(n).padStart(2, "0");
  return `${dt.getUTCFullYear()}-${pad(dt.getUTCMonth() + 1)}-${pad(dt.getUTCDate())} ${pad(
    dt.getUTCHours()
  )}:${pad(dt.getUTCMinutes())}:${pad(dt.getUTCSeconds())}`;
}

function addMinutesHktClock(mins) {
  const dt = new Date(Date.now() + (8 * 60 + mins) * 60 * 1000);
  const pad = (n) => String(n).padStart(2, "0");
  return `${pad(dt.getUTCHours())}:${pad(dt.getUTCMinutes())}`;
}

function fmtMins(mins) {
  if (mins == null || Number.isNaN(Number(mins))) return "--";
  const m = Math.round(Number(mins));
  const h = Math.floor(m / 60);
  const r = m % 60;
  return h > 0 ? `${h} 小時 ${r} 分` : `${r} 分鐘`;
}

function sevIcon(sev) {
  switch (sev) {
    case "normal":
      return "🟢";
    case "moderate":
      return "🟡";
    case "busy":
      return "🟠";
    case "heavy":
      return "🔴";
    case "closed":
      return "⚫";
    default:
      return "⚪";
  }
}

function decryptZhuhaiAes(b64Text) {
  const decipher = crypto.createDecipheriv("aes-256-cbc", ZHUHAI_AES_KEY, ZHUHAI_AES_IV);
  const decrypted = Buffer.concat([
    decipher.update(Buffer.from(b64Text, "base64")),
    decipher.final(),
  ]);
  return decrypted.toString("utf8");
}

function computeZhuhaiState(direction, cameras) {
  const congestedLevels = (cameras || []).filter((c) => c && c.isCongestion).map((c) => c.level);
  if (!congestedLevels.length) {
    return {
      state: 3,
      level: "順暢",
      severity: "normal",
      summary: "目前暢通，無明顯排隊",
    };
  }
  if (congestedLevels.includes("red")) {
    return {
      state: 6,
      level: "非常擁堵",
      severity: "heavy",
      summary: "排隊超 500 米，候檢超 40 分鐘",
    };
  }
  if (congestedLevels.includes("orange")) {
    const dist = direction === "入境" ? "300" : "350";
    return {
      state: 5,
      level: "繁忙",
      severity: "busy",
      summary: `排隊約 ${dist} 米，候檢約 25 分鐘`,
    };
  }
  return {
    state: 4,
    level: "輕微繁忙",
    severity: "moderate",
    summary: "排隊約 150 米，候檢約 10 分鐘",
  };
}

async function fetchLiveZhuhai() {
  const resp = await fetch(`${ZHUHAI_BASE}/web/api/getCongestionInfo`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      "User-Agent": USER_AGENT,
    },
    body: "{}",
    signal: AbortSignal.timeout(4000),
  });
  if (!resp.ok) throw new Error(`Zhuhai HTTP ${resp.status}`);
  const payload = await resp.json();
  if (payload.code !== 0 || !payload?.data?.list) {
    throw new Error(`Zhuhai payload error: ${payload.msg || "empty"}`);
  }
  const routes = JSON.parse(decryptZhuhaiAes(payload.data.list));
  const out = { inbound: null, outbound: null, live: true };
  for (const r of routes) {
    if (r.direction === "入境") out.inbound = computeZhuhaiState("入境", r.camera);
    if (r.direction === "出境") out.outbound = computeZhuhaiState("出境", r.camera);
  }
  return out;
}

function parseSbCategory(cat) {
  const code = cat?.status ?? 0;
  const meta = SB_STATUS_MAP[code] || { label: "暫無數據", severity: "unknown" };
  const locations = (cat?.locations || []).map((loc) => {
    const lMeta = SB_STATUS_MAP[loc?.status ?? 0] || { label: "暫無數據", severity: "unknown" };
    return {
      name: loc.locName || "",
      wait_min: loc.waitingTime,
      status_label: lMeta.label,
      severity: lMeta.severity,
    };
  });
  return {
    status_label: meta.label,
    severity: meta.severity,
    locations,
  };
}

function fmtCarSummary(car) {
  const locs = car?.locations || [];
  if (locs.length >= 2) {
    return `廣場內 ${locs[0].wait_min ?? "--"} 分鐘 / 廣場外 ${locs[1].wait_min ?? "--"} 分鐘`;
  }
  if (locs.length === 1) return `${locs[0].wait_min ?? "--"} 分鐘`;
  return car?.status_label || "暫無數據";
}

function fmtGoldBus(bus) {
  const locs = bus?.locations || [];
  if (!locs.length) return "--";
  return locs
    .map((l) => `${(l.name || "").replace("金巴上客區 - ", "").replace("金巴", "")} ${l.wait_min ?? "--"} 分`)
    .join(" · ");
}

async function fetchLiveHkSb() {
  const resp = await fetch(`${SB_JSON_URL}?ts=${Date.now()}`, {
    headers: { "User-Agent": USER_AGENT },
    signal: AbortSignal.timeout(3500),
  });
  if (!resp.ok) throw new Error(`SB HTTP ${resp.status}`);
  const raw = await resp.json();
  const cp = raw.cpInfo || {};
  const depCar = parseSbCategory(cp.departure?.car);
  const arrCar = parseSbCategory(cp.arrival?.car);
  const depBus = parseSbCategory(cp.departure?.transport);
  const arrBus = parseSbCategory(cp.arrival?.transport);
  return {
    updated_at: raw.updateDate || "",
    departure: { car: depCar, car_summary: fmtCarSummary(depCar), gold_bus: depBus },
    arrival: { car: arrCar, car_summary: fmtCarSummary(arrCar), gold_bus: arrBus },
    live: true,
  };
}

async function fetchCachedDataJson() {
  const resp = await fetch(`${DATA_JSON_URL}?t=${Date.now()}`, {
    headers: { "User-Agent": USER_AGENT },
    signal: AbortSignal.timeout(3500),
  });
  if (!resp.ok) throw new Error(`data.json HTTP ${resp.status}`);
  return resp.json();
}

async function loadSnapshot() {
  const [zhRes, sbRes, cachedRes] = await Promise.allSettled([
    fetchLiveZhuhai(),
    fetchLiveHkSb(),
    fetchCachedDataJson(),
  ]);

  const cached = cachedRes.status === "fulfilled" ? cachedRes.value : {};
  const zhLive = zhRes.status === "fulfilled" ? zhRes.value : null;
  const sbLive = sbRes.status === "fulfilled" ? sbRes.value : null;

  const zhuhai = {
    inbound: zhLive?.inbound || cached?.zhuhai?.inbound || null,
    outbound: zhLive?.outbound || cached?.zhuhai?.outbound || null,
    is_live: Boolean(zhLive),
  };

  const hkSb = sbLive || cached?.hk_sb || {};
  return {
    queried_at: nowHktString(),
    zhuhai,
    hk_sb: hkSb,
    hk_sb_live: Boolean(sbLive),
    trends: cached?.trends || {},
    trip_route: cached?.trip_route || null,
    return_route: cached?.return_route || null,
    cached_updated_at: cached?.updated_at || "--",
  };
}

function formatTrendLine(trend) {
  if (!trend?.text) return "";
  return `   趨勢：${trend.arrow || "•"} ${trend.text}`;
}

function buildNowReply(snap) {
  const hkDep = snap.hk_sb?.departure;
  const hkArr = snap.hk_sb?.arrival;
  const zhIn = snap.zhuhai?.inbound;
  const zhOut = snap.zhuhai?.outbound;
  const tripTot = snap.trip_route?.amap_live?.total;
  const retTot = snap.return_route?.amap_live?.total;

  const northBad =
    ["busy", "heavy"].includes(hkDep?.car?.severity) ||
    ["busy", "heavy"].includes(zhIn?.severity);
  const southBad =
    ["busy", "heavy"].includes(zhOut?.severity) ||
    ["busy", "heavy"].includes(hkArr?.car?.severity);

  const verdict =
    !northBad && !southBad
      ? "✅ 目前南北雙向口岸大致順暢，適合出發"
      : northBad && southBad
        ? "⚠️ 目前南北雙向口岸均較繁忙，建議預留額外過關時間"
        : northBad
          ? "🟠 北上（入珠海）較繁忙；南下回港暢通"
          : "🟠 南下（出珠海／回港）較繁忙；北上暢通";

  const lines = [
    `🚦 港珠澳大橋即時實況（${snap.queried_at} HKT）`,
    verdict,
    "",
    `⬆️ 北上（香港 → 珠海）`,
    `• 香港出境：${sevIcon(hkDep?.car?.severity)} ${hkDep?.car?.status_label || "--"}（${hkDep?.car_summary || "--"}）`,
    `• 珠海入境：${sevIcon(zhIn?.severity)} ${zhIn?.level || "--"}（${zhIn?.summary || "--"}）`,
  ];
  const inTrend = formatTrendLine(snap.trends?.zh_inbound);
  if (inTrend) lines.push(inTrend);

  lines.push(
    "",
    `⬇️ 南下（珠海 → 香港）`,
    `• 珠海出境：${sevIcon(zhOut?.severity)} ${zhOut?.level || "--"}（${zhOut?.summary || "--"}）`,
    `• 香港入境：${sevIcon(hkArr?.car?.severity)} ${hkArr?.car?.status_label || "--"}（${hkArr?.car_summary || "--"}）`
  );
  const outTrend = formatTrendLine(snap.trends?.zh_outbound);
  if (outTrend) lines.push(outTrend);

  if (tripTot || retTot) {
    lines.push("", "🛣️ 清遠長隆路線（高德實時）");
    if (tripTot) {
      const eta = addMinutesHktClock(tripTot.duration_min);
      lines.push(
        `• 去程：${sevIcon(tripTot.severity)} ${tripTot.status_label} · ${fmtMins(
          tripTot.duration_min
        )}（現出發約 ${eta} 到）`
      );
    }
    if (retTot) {
      const eta = addMinutesHktClock(retTot.duration_min);
      lines.push(
        `• 回程：${sevIcon(retTot.severity)} ${retTot.status_label} · ${fmtMins(
          retTot.duration_min
        )}（現出發約 ${eta} 到）`
      );
    }
  }

  const liveTag = snap.zhuhai.is_live && snap.hk_sb_live ? "口岸數據：秒級直連官方" : `快取基準：${snap.cached_updated_at}`;
  lines.push("", `ℹ️ ${liveTag}`, `🌐 ${SITE_URL}`);
  return lines.join("\n");
}

function buildNorthReply(snap) {
  const hkDep = snap.hk_sb?.departure;
  const zhIn = snap.zhuhai?.inbound;
  const lines = [
    `⬆️ 北上過關實況（${snap.queried_at} HKT）`,
    "",
    `🇭🇰 香港口岸出境（保安局）`,
    `• 私家車：${sevIcon(hkDep?.car?.severity)} ${hkDep?.car?.status_label || "--"}`,
    `• 輪候：${hkDep?.car_summary || "--"}`,
    `• 金巴參考：${fmtGoldBus(hkDep?.gold_bus)}`,
  ];
  const hkT = formatTrendLine(snap.trends?.hk_departure);
  if (hkT) lines.push(hkT);

  lines.push(
    "",
    `🇨🇳 珠海口岸入境（小客車）`,
    `• 狀態：${sevIcon(zhIn?.severity)} ${zhIn?.level || "--"}`,
    `• 排隊：${zhIn?.summary || "--"}`
  );
  const zhT = formatTrendLine(snap.trends?.zh_inbound);
  if (zhT) lines.push(zhT);

  lines.push("", `💡 發送「📷 口岸鏡頭」可直接睇 NL184F 及珠海車道實況相`, `🌐 ${SITE_URL}#northbound`);
  return lines.join("\n");
}

function buildSouthReply(snap) {
  const zhOut = snap.zhuhai?.outbound;
  const hkArr = snap.hk_sb?.arrival;
  const lines = [
    `⬇️ 南下回港實況（${snap.queried_at} HKT）`,
    "",
    `🇨🇳 珠海口岸出境（小客車）`,
    `• 狀態：${sevIcon(zhOut?.severity)} ${zhOut?.level || "--"}`,
    `• 排隊：${zhOut?.summary || "--"}`,
  ];
  const zhT = formatTrendLine(snap.trends?.zh_outbound);
  if (zhT) lines.push(zhT);

  lines.push(
    "",
    `🇭🇰 香港口岸入境（保安局）`,
    `• 私家車：${sevIcon(hkArr?.car?.severity)} ${hkArr?.car?.status_label || "--"}`,
    `• 輪候：${hkArr?.car_summary || "--"}`,
    `• 金巴參考：${fmtGoldBus(hkArr?.gold_bus)}`
  );
  const hkT = formatTrendLine(snap.trends?.hk_arrival);
  if (hkT) lines.push(hkT);

  lines.push("", `🌐 ${SITE_URL}#southbound`);
  return lines.join("\n");
}

function formatLegLine(num, leg) {
  const eff = leg.live || leg.tile_traffic;
  const icon = sevIcon(eff?.severity);
  const label = eff?.status_label || "參考";
  const dur = leg.live ? fmtMins(leg.live.duration_min) : `約 ${fmtMins(leg.baseline_min)}`;
  const jam = leg.live?.jammed_roads?.length ? `（擠塞：${leg.live.jammed_roads.join("、")}）` : "";
  return `${num}. ${leg.title}\n   ${icon} ${label} · ${dur}${jam}`;
}

function buildGoReply(snap) {
  const trip = snap.trip_route;
  const hkDep = snap.hk_sb?.departure;
  const zhIn = snap.zhuhai?.inbound;
  const tot = trip?.amap_live?.total;
  const legs = trip?.legs || [];

  const lines = [`🚗 去程實況：灝景灣 → 清遠長隆（${snap.queried_at} HKT）`];
  if (tot) {
    const eta = addMinutesHktClock(tot.duration_min);
    lines.push(
      `${sevIcon(tot.severity)} 總車程 ${fmtMins(tot.duration_min)}（${tot.distance_km} km · 路費約 ¥${tot.tolls_cny}）`,
      `🕒 依家出發預計 ${eta} HKT 到達（不含通關排隊）`
    );
    if (tot.jammed_roads?.length) {
      lines.push(`⚠️ 注意擁堵路段：${tot.jammed_roads.join("、")}`);
    }
  }
  lines.push("");

  if (legs[0]) lines.push(formatLegLine("1", legs[0]));
  lines.push(
    `關. 港珠澳大橋過關（約 35 分 · 42 km）\n   港出境：${sevIcon(hkDep?.car?.severity)} ${
      hkDep?.car_summary || "--"
    }｜珠入境：${sevIcon(zhIn?.severity)} ${zhIn?.level || "--"}`
  );
  for (let i = 1; i < legs.length; i += 1) {
    lines.push(formatLegLine(String(i + 1), legs[i]));
  }

  lines.push(
    "",
    `ℹ️ 高德數據基準：${snap.cached_updated_at} HKT（口岸為即時直連）`,
    `🌐 ${SITE_URL}#trip`
  );
  return lines.join("\n");
}

function buildBackReply(snap) {
  const ret = snap.return_route;
  const zhOut = snap.zhuhai?.outbound;
  const hkArr = snap.hk_sb?.arrival;
  const tot = ret?.amap_live?.total;
  const legs = ret?.legs || [];

  const lines = [`🏠 回程實況：清遠新世界酒店 → 灝景灣（${snap.queried_at} HKT）`];
  if (tot) {
    const eta = addMinutesHktClock(tot.duration_min);
    lines.push(
      `${sevIcon(tot.severity)} 總車程 ${fmtMins(tot.duration_min)}（${tot.distance_km} km · 路費約 ¥${tot.tolls_cny}）`,
      `🕒 依家出發預計 ${eta} HKT 返到灝景灣（不含通關排隊）`
    );
    if (tot.jammed_roads?.length) {
      lines.push(`⚠️ 注意擁堵路段：${tot.jammed_roads.join("、")}`);
    }
  }
  lines.push("");

  if (legs[0]) lines.push(formatLegLine("1", legs[0]));
  if (legs[1]) lines.push(formatLegLine("2", legs[1]));
  lines.push(
    `關. 港珠澳大橋回港過關（約 35 分 · 42 km）\n   珠出境：${sevIcon(zhOut?.severity)} ${
      zhOut?.level || "--"
    }｜港入境：${sevIcon(hkArr?.car?.severity)} ${hkArr?.car_summary || "--"}`
  );
  if (legs[2]) lines.push(formatLegLine("3", legs[2]));

  lines.push(
    "",
    `ℹ️ 高德數據基準：${snap.cached_updated_at} HKT（口岸為即時直連）`,
    `🌐 ${RETURN_URL}`
  );
  return lines.join("\n");
}

function buildCamMediaGroup(chatId, snap) {
  const ts = Date.now();
  const hkDep = snap.hk_sb?.departure;
  const hkArr = snap.hk_sb?.arrival;
  const zhIn = snap.zhuhai?.inbound;
  const zhOut = snap.zhuhai?.outbound;

  const caption = [
    `📷 港珠澳口岸實況快拍（${snap.queried_at} HKT）`,
    `1️⃣ 香港出境 NL184F：${hkDep?.car_summary || "--"}`,
    `2️⃣ 珠海入境車道：${zhIn?.level || "--"}（${zhIn?.summary || "--"}）`,
    `3️⃣ 珠海出境車道：${zhOut?.level || "--"}（${zhOut?.summary || "--"}）`,
    `4️⃣ 香港入境 NL131F：${hkArr?.car_summary || "--"}`,
    `🌐 更多鏡頭：${SITE_URL}`,
  ].join("\n");

  return {
    method: "sendMediaGroup",
    chat_id: chatId,
    media: [
      {
        type: "photo",
        media: `https://tdcctv.data.one.gov.hk/NL184F.JPG?t=${ts}`,
        caption,
      },
      {
        type: "photo",
        media: `${SITE_URL}images/zhuhai_in_1.jpg?t=${ts}`,
      },
      {
        type: "photo",
        media: `${SITE_URL}images/zhuhai_out_1.jpg?t=${ts}`,
      },
      {
        type: "photo",
        media: `https://tdcctv.data.one.gov.hk/NL131F.JPG?t=${ts}`,
      },
    ],
  };
}

function buildHelpReply() {
  return [
    "👋 歡迎使用港珠澳大橋及清遠路線即時查詢 Bot！",
    "",
    "直接撳下面按鈕，或者輸入指令即刻秒回：",
    "• 🚦 雙向現況（/now 或「塞唔塞」）",
    "• ⬆️ 北上過關（/north 或「北上」）",
    "• ⬇️ 南下回港（/south 或「南下」）",
    "• 🚗 去程清遠（/go 或「去程／清遠」）",
    "• 🏠 回程返港（/back 或「回程」）",
    "• 📷 口岸鏡頭（/cam 或「鏡頭」）",
    "",
    `🌐 網頁版即時監察：${SITE_URL}`,
  ].join("\n");
}

function detectIntent(rawText) {
  const t = String(rawText || "").trim().toLowerCase();
  if (!t || t === "/start" || t === "/help" || t.includes("幫手") || t.includes("說明") || t === "menu") {
    return "help";
  }
  if (t.startsWith("/cam") || t.includes("鏡頭") || t.includes("cctv") || t.includes("睇相") || t === "相") {
    return "cam";
  }
  if (
    t.startsWith("/go") ||
    t.includes("去程") ||
    t.includes("長隆") ||
    t.includes("清遠長隆") ||
    t.includes("鴻福") ||
    (t.includes("清遠") && !t.includes("回") && !t.includes("新世界"))
  ) {
    return "go";
  }
  if (
    t.startsWith("/back") ||
    t.includes("回程") ||
    t.includes("返港") ||
    t.includes("返屋企") ||
    t.includes("新世界") ||
    t.includes("灝景灣")
  ) {
    return "back";
  }
  if (t.startsWith("/north") || t.includes("北上") || t.includes("去珠海") || t.includes("入珠海")) {
    return "north";
  }
  if (t.startsWith("/south") || t.includes("南下") || t.includes("回港") || t.includes("返香港")) {
    return "south";
  }
  return "now";
}

function readJsonBody(req) {
  return new Promise((resolve, reject) => {
    let size = 0;
    const chunks = [];
    req.on("data", (chunk) => {
      size += chunk.length;
      if (size > 1024 * 1024) {
        reject(new Error("Payload too large"));
        req.destroy();
        return;
      }
      chunks.push(chunk);
    });
    req.on("end", () => {
      try {
        const raw = Buffer.concat(chunks).toString("utf8").trim();
        resolve(raw ? JSON.parse(raw) : {});
      } catch (err) {
        reject(err);
      }
    });
    req.on("error", reject);
  });
}

function sendJson(res, status, obj) {
  const body = JSON.stringify(obj);
  res.writeHead(status, {
    "Content-Type": "application/json; charset=utf-8",
    "Content-Length": Buffer.byteLength(body),
  });
  res.end(body);
}

const server = http.createServer(async (req, res) => {
  const url = new URL(req.url || "/", `http://${req.headers.host || "localhost"}`);

  if (req.method === "GET" && url.pathname === "/health") {
    return sendJson(res, 200, { ok: true, service: "hzmb-telegram-bot", hkt: nowHktString() });
  }

  if (req.method === "GET" && url.pathname === "/") {
    const html = `<!doctype html><html lang="zh-HK"><meta charset="utf-8"><title>HZMB Telegram Bot Webhook</title>
<body style="font-family:system-ui,sans-serif;max-width:600px;margin:40px auto;padding:0 16px;color:#1e293b;">
<h2>🚦 港珠澳大橋秒回 Telegram Bot 運作中</h2>
<p>Webhook endpoint: <code>/webhook</code></p>
<p>即時監察網頁：<a href="${SITE_URL}">${SITE_URL}</a></p>
</body></html>`;
    res.writeHead(200, { "Content-Type": "text/html; charset=utf-8" });
    return res.end(html);
  }

  if (req.method === "POST" && (url.pathname === "/webhook" || url.pathname === "/")) {
    let update;
    try {
      update = await readJsonBody(req);
    } catch {
      return sendJson(res, 400, { ok: false, error: "Invalid JSON" });
    }

    const msg = update.message || update.edited_message || update.callback_query?.message;
    const chatId = msg?.chat?.id;
    const text = update.callback_query?.data || update.message?.text || update.edited_message?.text || "";

    if (!chatId) {
      return sendJson(res, 200, { ok: true });
    }

    const intent = detectIntent(text);
    if (intent === "help") {
      return sendJson(res, 200, {
        method: "sendMessage",
        chat_id: chatId,
        text: buildHelpReply(),
        disable_web_page_preview: true,
        reply_markup: REPLY_KEYBOARD,
      });
    }

    try {
      const snap = await loadSnapshot();
      if (intent === "cam") {
        return sendJson(res, 200, buildCamMediaGroup(chatId, snap));
      }

      let replyText;
      if (intent === "north") replyText = buildNorthReply(snap);
      else if (intent === "south") replyText = buildSouthReply(snap);
      else if (intent === "go") replyText = buildGoReply(snap);
      else if (intent === "back") replyText = buildBackReply(snap);
      else replyText = buildNowReply(snap);

      return sendJson(res, 200, {
        method: "sendMessage",
        chat_id: chatId,
        text: replyText,
        disable_web_page_preview: true,
        reply_markup: REPLY_KEYBOARD,
      });
    } catch (err) {
      console.error("[webhook] failed:", err);
      return sendJson(res, 200, {
        method: "sendMessage",
        chat_id: chatId,
        text: `⚠️ 暫時未能讀取實況數據，請幾秒後再試。\n🌐 ${SITE_URL}`,
        disable_web_page_preview: true,
        reply_markup: REPLY_KEYBOARD,
      });
    }
  }

  return sendJson(res, 404, { ok: false, error: "Not Found" });
});

server.listen(PORT, "0.0.0.0", () => {
  console.log(`hzmb-telegram-bot listening on port ${PORT}`);
});
