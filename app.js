(() => {
  const REFRESH_INTERVAL_SEC = 60;
  const STORAGE_KEY = "hzmb_monitor_direction";
  const PAGE_MODE = document.body?.dataset?.pageMode || "";
  const HASH_DIR = (window.location.hash || "").replace(/^#/, "");
  const VALID_DIRS = new Set(["northbound", "southbound", "trip", "return", "all"]);

  let state = {
    data: null,
    direction:
      PAGE_MODE === "return"
        ? "return"
        : VALID_DIRS.has(HASH_DIR)
          ? HASH_DIR
          : localStorage.getItem(STORAGE_KEY) || "northbound",
    countdown: REFRESH_INTERVAL_SEC,
    imgStamp: Date.now(),
    lastFetchMs: 0,
    lightboxCam: null,
    loading: false,
  };

  const els = {
    content: document.getElementById("content"),
    updatedAt: document.getElementById("updated-at"),
    updatedAgo: document.getElementById("updated-ago"),
    sbUpdatedAt: document.getElementById("sb-updated-at"),
    countdown: document.getElementById("refresh-countdown"),
    refreshBtn: document.getElementById("refresh-btn"),
    tabs: Array.from(document.querySelectorAll(".tab-btn")),
    lightbox: document.getElementById("lightbox"),
    lightboxTitle: document.getElementById("lightbox-title"),
    lightboxImg: document.getElementById("lightbox-img"),
    lightboxMeta: document.getElementById("lightbox-meta"),
    lightboxRefresh: document.getElementById("lightbox-refresh"),
    lightboxClose: document.getElementById("lightbox-close"),
  };

  function esc(val) {
    return String(val ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function withCacheBust(url, stamp) {
    if (!url) return "";
    const sep = url.includes("?") ? "&" : "?";
    return `${url}${sep}t=${stamp}`;
  }

  function formatAgo(updatedTs) {
    if (!updatedTs) return "";
    const diffSec = Math.max(0, Math.floor(Date.now() / 1000 - updatedTs));
    if (diffSec < 60) return "剛剛";
    const mins = Math.floor(diffSec / 60);
    if (mins < 60) return `${mins} 分鐘前`;
    const hrs = Math.floor(mins / 60);
    const rem = mins % 60;
    return rem ? `${hrs} 小時 ${rem} 分鐘前` : `${hrs} 小時前`;
  }

  function badgeClass(severity) {
    switch (severity) {
      case "normal":
        return "badge-normal";
      case "moderate":
        return "badge-moderate";
      case "busy":
        return "badge-busy";
      case "heavy":
        return "badge-heavy";
      case "closed":
        return "badge-closed";
      default:
        return "badge-unknown";
    }
  }

  function renderTrendStrip(trend) {
    if (!trend || !trend.text) return "";
    const bars = trend.bars || [];
    const barsHtml = bars.length
      ? `
        <div class="trend-bars" aria-label="近期排隊趨勢">
          ${bars
            .map(
              (b) =>
                `<span class="trend-bar sev-${esc(b.sev || "normal")}" title="${esc(b.tip || b.t)}"></span>`
            )
            .join("")}
        </div>
        ${
          bars.length >= 2
            ? `<div class="trend-bar-meta"><span>${esc(bars[0].t)}</span><span>${esc(bars[bars.length - 1].t)}</span></div>`
            : ""
        }`
      : "";

    return `
      <div class="trend-box">
        <div class="trend-line tone-${esc(trend.tone || "steady")}">
          <span class="trend-arrow">${esc(trend.arrow || "•")}</span>
          <span>${esc(trend.text)}</span>
        </div>
        ${barsHtml}
      </div>`;
  }

  function renderHkSbCard(sb, dirKey, trend) {
    const isDep = dirKey === "departure";
    const block = sb?.[dirKey];
    const car = block?.car;
    const bus = block?.gold_bus;
    const title = isDep ? "香港口岸出境（保安局）" : "香港口岸入境（保安局）";
    const subtitle = isDep
      ? "私家車離港往珠海 / 澳門 · Easy Boundary"
      : "私家車由珠海 / 澳門回港 · Easy Boundary";
    const detailUrl = isDep
      ? sb?.source_departure || "https://www.sb.gov.hk/tc/bwt/detail.html?cp=hzm&type=outbound"
      : sb?.source_arrival || "https://www.sb.gov.hk/tc/bwt/detail.html?cp=hzm&type=inbound";

    const locs = car?.locations || [];
    const loc1 = locs[0];
    const loc2 = locs[1];

    const busSummary = (bus?.locations || [])
      .map((l) => {
        const shortName = (l.name || "").replace("金巴上客區 - ", "").replace("金巴", "");
        return `${shortName} ${l.wait_min ?? "--"} 分鐘`;
      })
      .join(" · ");

    return `
      <article class="card">
        <div class="card-head">
          <div>
            <h3 class="card-title">${esc(title)}</h3>
            <div class="card-subtitle">${esc(subtitle)}</div>
          </div>
          <span class="badge ${badgeClass(car?.severity)}">${esc(car?.status_label || "暫無數據")}</span>
        </div>
        <div class="metrics-row">
          <div class="metric-box">
            <div class="metric-label">${esc(loc1?.name || (isDep ? "出境車輛通關廣場內" : "入境車輛通關廣場內"))}</div>
            <div class="metric-value">${esc(loc1?.wait_min ?? "--")}<span class="metric-unit">分鐘</span></div>
            <div class="metric-note">狀態：${esc(loc1?.status_label || "--")}</div>
          </div>
          <div class="metric-box">
            <div class="metric-label">${esc(loc2?.name || (isDep ? "出境車輛通關廣場外" : "入境車輛通關廣場外"))}</div>
            <div class="metric-value">${esc(loc2?.wait_min ?? "--")}<span class="metric-unit">分鐘</span></div>
            <div class="metric-note">${esc(loc2?.desc || `狀態：${loc2?.status_label || "--"}`)}</div>
          </div>
        </div>
        ${renderTrendStrip(trend)}
        <div class="extra-row">
          <span>金巴參考：${esc(busSummary || "--")}</span>
          <a class="section-link" href="${esc(detailUrl)}" target="_blank" rel="noopener noreferrer">保安局詳情 ↗</a>
        </div>
      </article>
    `;
  }

  function renderZhuhaiCard(zh, dirKey, trend) {
    const isIn = dirKey === "inbound";
    const block = zh?.[dirKey];
    const title = isIn ? "珠海口岸入境（小客車）" : "珠海口岸出境（小客車）";
    const subtitle = isIn
      ? "由香港 / 澳門駛入珠海口岸"
      : "由珠海口岸離境往香港 / 澳門";
    const activeCount = block?.state ? Math.max(1, Math.min(4, block.state - 2)) : 0;
    const sev = block?.severity || "unknown";
    const segClass = `active-${sev}`;

    const segments = [1, 2, 3, 4]
      .map((i) => `<div class="meter-seg ${i <= activeCount ? segClass : ""}"></div>`)
      .join("");

    const midDist = isIn ? "約300米" : "約350米";
    const camCount = block?.cameras?.length || 0;

    return `
      <article class="card">
        <div class="card-head">
          <div>
            <h3 class="card-title">${esc(title)}</h3>
            <div class="card-subtitle">${esc(subtitle)}</div>
          </div>
          <span class="badge ${badgeClass(sev)}">${esc(block?.level || "暫無數據")}</span>
        </div>
        <div class="zh-summary">${esc(block?.summary || "暫未能取得最新順暢指數")}</div>
        <div class="meter" aria-label="珠海口岸擁堵級別">${segments}</div>
        <div class="meter-labels">
          <span>暢通</span>
          <span>約150米</span>
          <span>${midDist}</span>
          <span>超500米</span>
        </div>
        ${renderTrendStrip(trend)}
        <div class="extra-row">
          <span>可用實時車道鏡頭：${camCount} 個</span>
          <a class="section-link" href="${esc(zh?.source || "https://traffic-info.gzazhka.com:5015/#/")}" target="_blank" rel="noopener noreferrer">珠海口岸官網 ↗</a>
        </div>
      </article>
    `;
  }

  function renderHkCctvSection(cams, filterDir, sectionTitle) {
    const list = cams.filter((c) => !filterDir || c.direction === filterDir);
    if (!list.length) return "";
    const gridClass = list.length >= 3 ? "cam-grid cols-3" : "cam-grid";
    const cards = list
      .map((cam) => {
        const liveUrl = withCacheBust(cam.url, state.imgStamp);
        return `
          <article class="cam-card">
            <div class="cam-media ratio-4-3" data-zoom-src="${esc(cam.url)}" data-zoom-title="${esc(`${cam.id} ${cam.name}`)}" data-zoom-sub="${esc(cam.road)}" data-zoom-fallback="">
              <img
                src="${esc(liveUrl)}"
                alt="${esc(`${cam.id} ${cam.name}`)}"
                loading="lazy"
                referrerpolicy="no-referrer"
                data-live-url="${esc(cam.url)}"
                data-fallback-url=""
                data-cam-kind="hk"
              >
              <div class="cam-tag-group">
                <span class="cam-pill live">LIVE · 運輸署</span>
                <span class="cam-pill">點擊放大</span>
              </div>
              <div class="cam-error-overlay">
                <span>暫時無法載入 ${esc(cam.id)} 快拍</span>
                <button type="button" class="refresh-btn retry-img-btn">重試載入</button>
              </div>
            </div>
            <div class="cam-body">
              <div>
                <div class="cam-name">${esc(cam.name)}</div>
                <div class="cam-sub">${esc(cam.road)}</div>
              </div>
              <span class="cam-code">${esc(cam.id)}</span>
            </div>
          </article>
        `;
      })
      .join("");

    return `
      <section class="section-block">
        <div class="section-header">
          <h2>${esc(sectionTitle)}</h2>
          <a class="section-link" href="${esc(state.data?.hkemobility_url || "https://www.hkemobility.gov.hk/tc/traffic-information/live/cctv")}" target="_blank" rel="noopener noreferrer">出行易 CCTV ↗</a>
        </div>
        <div class="${gridClass}">${cards}</div>
      </section>
    `;
  }

  function renderZhuhaiCamsSection(zhBlock, sectionTitle) {
    const cams = zhBlock?.cameras || [];
    if (!cams.length) return "";
    const updatedTs = state.data?.updated_ts || state.imgStamp;
    const gridClass = cams.length >= 5 ? "cam-grid cols-3" : "cam-grid";

    const cards = cams
      .map((cam) => {
        const liveUrl = withCacheBust(cam.live_url, state.imgStamp);
        const fallbackUrl = cam.fallback_url ? withCacheBust(cam.fallback_url, updatedTs) : "";
        const distBadge = cam.distance_label
          ? `<span class="cam-pill">${esc(cam.distance_label)}</span>`
          : "";
        const alertBadge = cam.is_congested
          ? `<span class="cam-pill alert">偵測排隊</span>`
          : "";

        return `
          <article class="cam-card">
            <div class="cam-media" data-zoom-src="${esc(cam.live_url)}" data-zoom-title="${esc(cam.name)}" data-zoom-sub="${esc(cam.distance_label || cam.raw_name || "珠海口岸實時鏡頭")}" data-zoom-fallback="${esc(fallbackUrl)}">
              <img
                src="${esc(liveUrl)}"
                alt="${esc(cam.name)}"
                loading="lazy"
                referrerpolicy="no-referrer"
                data-live-url="${esc(cam.live_url)}"
                data-fallback-url="${esc(fallbackUrl)}"
                data-cam-kind="zhuhai"
              >
              <div class="cam-tag-group">
                <div style="display:flex;gap:5px;flex-wrap:wrap;">
                  <span class="cam-pill live status-pill">LIVE · 珠海</span>
                  ${alertBadge}
                </div>
                ${distBadge}
              </div>
              <div class="cam-error-overlay">
                <span>暫時無法載入此鏡頭</span>
                <button type="button" class="refresh-btn retry-img-btn">重試載入</button>
              </div>
            </div>
            <div class="cam-body">
              <div>
                <div class="cam-name">${esc(cam.name)}</div>
                <div class="cam-sub">${esc(cam.distance_label || "口岸車道實時畫面")}</div>
              </div>
              ${cam.distance_m ? `<span class="cam-code">${esc(cam.distance_m)}m</span>` : ""}
            </div>
          </article>
        `;
      })
      .join("");

    return `
      <section class="section-block">
        <div class="section-header">
          <h2>${esc(sectionTitle)}</h2>
          <a class="section-link" href="${esc(state.data?.zhuhai?.source || "https://traffic-info.gzazhka.com:5015/#/")}" target="_blank" rel="noopener noreferrer">珠海口岸實時畫面 ↗</a>
        </div>
        <div class="${gridClass}">${cards}</div>
      </section>
    `;
  }

  function renderNorthbound(data) {
    return `
      <section class="section-block">
        <div class="section-header">
          <h2>北上通關狀態（香港 → 珠海）</h2>
        </div>
        <div class="status-grid">
          ${renderHkSbCard(data.hk_sb, "departure", data.trends?.hk_departure)}
          ${renderZhuhaiCard(data.zhuhai, "inbound", data.trends?.zh_inbound)}
        </div>
      </section>
      ${renderHkCctvSection(data.hk_cctv || [], "outbound", "1. 香港段實時 CCTV（NL184F 出境廣場 · NL206F 順朗路）")}
      ${renderZhuhaiCamsSection(data.zhuhai?.inbound, "2. 珠海段實時車道（入境珠海小車道）")}
    `;
  }

  function renderSouthbound(data) {
    return `
      <section class="section-block">
        <div class="section-header">
          <h2>南下回港狀態（珠海 → 香港）</h2>
        </div>
        <div class="status-grid">
          ${renderZhuhaiCard(data.zhuhai, "outbound", data.trends?.zh_outbound)}
          ${renderHkSbCard(data.hk_sb, "arrival", data.trends?.hk_arrival)}
        </div>
      </section>
      ${renderZhuhaiCamsSection(data.zhuhai?.outbound, "1. 珠海段實時車道（出境港澳小車道）")}
      ${renderHkCctvSection(data.hk_cctv || [], "inbound", "2. 香港段實時 CCTV（NL131F 入境廣場）")}
    `;
  }

  function renderAll(data) {
    return `
      <div class="direction-banner">
        <span>北上：香港 → 珠海</span>
        <span class="badge ${badgeClass(data.zhuhai?.inbound?.severity)}">珠海入境：${esc(data.zhuhai?.inbound?.level || "--")}</span>
      </div>
      ${renderNorthbound(data)}
      <div class="direction-banner">
        <span>南下：珠海 → 香港</span>
        <span class="badge ${badgeClass(data.zhuhai?.outbound?.severity)}">珠海出境：${esc(data.zhuhai?.outbound?.level || "--")}</span>
      </div>
      ${renderSouthbound(data)}
    `;
  }

  function formatDuration(mins) {
    if (mins == null || Number.isNaN(Number(mins))) return "--";
    const m = Math.round(Number(mins));
    const h = Math.floor(m / 60);
    const rem = m % 60;
    return h > 0 ? `${h} 小時 ${rem} 分` : `${rem} 分鐘`;
  }

  function renderRouteLegRow(leg, stepNum) {
    const live = leg.live;
    const tile = leg.tile_traffic;
    const eff = live || tile;
    const sev = eff?.severity || "unknown";
    const label = eff?.status_label || "參考";

    const durationText = live
      ? formatDuration(live.duration_min)
      : `約 ${formatDuration(leg.baseline_min)}`;
    const distText = live ? `${live.distance_km} km` : `${Math.round(leg.baseline_km)} km`;
    const extraText = live?.jammed_roads?.length
      ? `擁堵：${live.jammed_roads.join("、")}`
      : live
        ? `路費 ¥${live.tolls_cny}`
        : leg.highway;

    let barHtml = "";
    if (tile && tile.green_pct != null) {
      barHtml = `
        <div class="route-traffic-bar" title="暢通 ${esc(tile.green_pct)}% · 緩行 ${esc(tile.yellow_pct)}% · 擁堵 ${esc(tile.red_pct)}%">
          <div class="bar-green" style="width:${esc(tile.green_pct)}%"></div>
          <div class="bar-yellow" style="width:${esc(tile.yellow_pct)}%"></div>
          <div class="bar-red" style="width:${esc(tile.red_pct)}%"></div>
        </div>`;
    }

    return `
      <div class="route-row">
        <div class="route-row-main">
          <div class="route-row-left">
            <span class="route-step-dot">${esc(stepNum)}</span>
            <div>
              <div class="route-row-title">${esc(leg.title)}</div>
              <div class="route-row-sub">${esc(extraText)}</div>
            </div>
          </div>
          <div class="route-row-right">
            <span>${esc(durationText)} · ${esc(distText)}</span>
            <span class="badge ${badgeClass(sev)}">${esc(label)}</span>
            <a class="section-link" href="${esc(leg.amap_url)}" target="_blank" rel="noopener noreferrer">高德 ↗</a>
          </div>
        </div>
        ${barHtml}
      </div>`;
  }

  function renderTripSummaryCard(trip) {
    const amapLive = trip.amap_live || {};
    const total = amapLive.total;
    const overallSeverity = amapLive.enabled && total ? total.severity : trip.overall_severity || "normal";
    const overallLabel = amapLive.enabled && total ? total.status_label : trip.overall_label || "暢通";

    const summaryLine =
      amapLive.enabled && total
        ? `
          <span>總距離 <strong>${esc(total.distance_km)} km</strong></span>
          <span>實時車程 <strong>${esc(formatDuration(total.duration_min))}</strong></span>
          <span>預計到達 <strong>${esc(total.eta_clock_hkt || "--")} HKT</strong></span>
          <span>高速路費約 <strong>¥${esc(total.tolls_cny)}</strong></span>`
        : `
          <span>總路程約 <strong>${esc(trip.baseline_total_km || 300)} km</strong></span>
          <span>常規車程約 <strong>${esc(formatDuration(trip.baseline_total_min || 250))}</strong>（含港珠澳大橋，不含通關排隊）</span>
          <span>路況來源：<strong>高德實時路況</strong></span>`;

    return `
      <section class="section-block">
        <article class="card">
          <div class="trip-hero">
            <div>
              <div class="trip-hero-title">
                <h2 class="card-title" style="font-size:1.08rem;">${esc(trip.name)}</h2>
                <span class="badge ${badgeClass(overallSeverity)}">${esc(overallLabel)}</span>
              </div>
              <div class="card-subtitle">${esc(trip.subtitle)}</div>
            </div>
            <a class="primary-link-btn" href="${esc(trip.share_url)}" target="_blank" rel="noopener noreferrer">
              高德導航 ↗
            </a>
          </div>
          <div class="trip-summary-line">${summaryLine}</div>
        </article>
      </section>`;
  }

  function renderTrip(data) {
    const trip = data.trip_route;
    if (!trip) {
      return '<div class="card empty-state">暫未載入去程路線資料，請點擊「立即刷新」。</div>';
    }

    const legs = trip.legs || [];
    const hkCar = data.hk_sb?.departure?.car;
    const hkSummary = data.hk_sb?.departure?.car_summary || "--";
    const zhIn = data.zhuhai?.inbound;
    const zhSev = zhIn?.severity || "unknown";

    const zhInTrend = data.trends?.zh_inbound;
    const borderRowHtml = `
      <div class="route-row is-border">
        <div class="route-row-main">
          <div class="route-row-left">
            <span class="route-step-dot">關</span>
            <div>
              <div class="route-row-title">港珠澳大橋跨海及兩地通關</div>
              <div class="route-row-sub">香港出境私家車：${esc(hkSummary)} · 珠海入境：${esc(zhIn?.summary || "--")}</div>
              ${
                zhInTrend?.text
                  ? `<div class="route-row-sub">珠海趨勢：${esc(zhInTrend.arrow)} ${esc(zhInTrend.text)}</div>`
                  : ""
              }
            </div>
          </div>
          <div class="route-row-right">
            <span>過橋約 35 分 · 42 km</span>
            <span class="badge ${badgeClass(hkCar?.severity)}">港：${esc(hkCar?.status_label || "--")}</span>
            <span class="badge ${badgeClass(zhSev)}">珠：${esc(zhIn?.level || "--")}</span>
          </div>
        </div>
      </div>`;

    const rowsHtml = [
      legs[0] ? renderRouteLegRow(legs[0], "1") : "",
      borderRowHtml,
      legs[1] ? renderRouteLegRow(legs[1], "2") : "",
      legs[2] ? renderRouteLegRow(legs[2], "3") : "",
      legs[3] ? renderRouteLegRow(legs[3], "4") : "",
      legs[4] ? renderRouteLegRow(legs[4], "5") : "",
    ].join("");

    return `
      ${renderTripSummaryCard(trip)}

      <section class="section-block">
        <div class="section-header">
          <h2>去程分段實時路況</h2>
          <span class="card-subtitle">每 5 分鐘自動偵測高德實時路況</span>
        </div>
        <div class="route-list">${rowsHtml}</div>
      </section>

      ${renderHkCctvSection(
        trip.hk_cctv || [],
        null,
        "1. 香港出發沿途實時 CCTV（青衣 → 港珠澳香港口岸）"
      )}

      ${renderZhuhaiCamsSection(
        zhIn,
        "2. 珠海口岸入境小車道實時快拍（北上過關）"
      )}
    `;
  }

  function renderReturnTrip(data) {
    const trip = data.return_route;
    if (!trip) {
      return '<div class="card empty-state">暫未載入回程路線資料，請點擊「立即刷新」。</div>';
    }

    const legs = trip.legs || [];
    const zhOut = data.zhuhai?.outbound;
    const zhSev = zhOut?.severity || "unknown";
    const hkArrCar = data.hk_sb?.arrival?.car;
    const hkArrSummary = data.hk_sb?.arrival?.car_summary || "--";
    const zhOutTrend = data.trends?.zh_outbound;

    const borderRowHtml = `
      <div class="route-row is-border">
        <div class="route-row-main">
          <div class="route-row-left">
            <span class="route-step-dot">關</span>
            <div>
              <div class="route-row-title">港珠澳大橋出境及回港通關</div>
              <div class="route-row-sub">珠海出境：${esc(zhOut?.summary || "--")} · 香港入境私家車：${esc(hkArrSummary)}</div>
              ${
                zhOutTrend?.text
                  ? `<div class="route-row-sub">珠海趨勢：${esc(zhOutTrend.arrow)} ${esc(zhOutTrend.text)}</div>`
                  : ""
              }
            </div>
          </div>
          <div class="route-row-right">
            <span>過橋約 35 分 · 42 km</span>
            <span class="badge ${badgeClass(zhSev)}">珠：${esc(zhOut?.level || "--")}</span>
            <span class="badge ${badgeClass(hkArrCar?.severity)}">港：${esc(hkArrCar?.status_label || "--")}</span>
          </div>
        </div>
      </div>`;

    const rowsHtml = [
      legs[0] ? renderRouteLegRow(legs[0], "1") : "",
      legs[1] ? renderRouteLegRow(legs[1], "2") : "",
      borderRowHtml,
      legs[2] ? renderRouteLegRow(legs[2], "3") : "",
    ].join("");

    return `
      ${renderTripSummaryCard(trip)}

      <section class="section-block">
        <div class="section-header">
          <h2>回程分段實時路況</h2>
          <span class="card-subtitle">每 5 分鐘自動偵測高德實時路況</span>
        </div>
        <div class="route-list">${rowsHtml}</div>
      </section>

      ${renderZhuhaiCamsSection(
        zhOut,
        "1. 珠海口岸出境小車道實時快拍（離境回港）"
      )}

      ${renderHkCctvSection(
        trip.hk_cctv || [],
        null,
        "2. 香港回程沿途實時 CCTV（港珠澳香港口岸 → 青衣灝景灣）"
      )}
    `;
  }

  function bindImageHandlers() {
    const mediaBoxes = els.content.querySelectorAll(".cam-media");
    mediaBoxes.forEach((box) => {
      const img = box.querySelector("img");
      const statusPill = box.querySelector(".status-pill");
      const retryBtn = box.querySelector(".retry-img-btn");

      if (img) {
        img.addEventListener("error", () => {
          const fallback = img.dataset.fallbackUrl;
          const retries = Number(img.dataset.retries || "0");
          if (fallback && img.dataset.usedFallback !== "1") {
            img.dataset.usedFallback = "1";
            img.src = fallback;
            if (statusPill) {
              statusPill.textContent = "快取備份 · 珠海";
              statusPill.classList.remove("live");
              statusPill.classList.add("fallback");
            }
            return;
          }
          if (retries < 1) {
            img.dataset.retries = String(retries + 1);
            setTimeout(() => {
              img.src = withCacheBust(img.dataset.liveUrl, Date.now());
            }, 1200);
            return;
          }
          box.classList.add("is-error");
        });

        img.addEventListener("load", () => {
          box.classList.remove("is-error");
        });
      }

      if (retryBtn) {
        retryBtn.addEventListener("click", (ev) => {
          ev.stopPropagation();
          box.classList.remove("is-error");
          if (img) {
            img.dataset.usedFallback = "0";
            img.dataset.retries = "0";
            if (statusPill) {
              statusPill.textContent = "LIVE · 珠海";
              statusPill.classList.remove("fallback");
              statusPill.classList.add("live");
            }
            img.src = withCacheBust(img.dataset.liveUrl, Date.now());
          }
        });
      }

      box.addEventListener("click", () => {
        if (box.classList.contains("is-error")) return;
        openLightbox({
          liveUrl: box.dataset.zoomSrc,
          fallbackUrl: box.dataset.zoomFallback,
          title: box.dataset.zoomTitle,
          sub: box.dataset.zoomSub,
          currentSrc: img ? img.src : box.dataset.zoomSrc,
        });
      });
    });
  }

  function updateFreshness(updatedTs) {
    if (!updatedTs) {
      els.updatedAgo.textContent = "";
      els.updatedAgo.classList.remove("meta-stale");
      return;
    }
    const diffSec = Math.max(0, Math.floor(Date.now() / 1000 - updatedTs));
    const ago = formatAgo(updatedTs);
    if (diffSec >= 1200) {
      els.updatedAgo.textContent = `${ago}（排程稍有延遲，鏡頭仍實時）`;
      els.updatedAgo.classList.add("meta-stale");
    } else {
      els.updatedAgo.textContent = ago;
      els.updatedAgo.classList.remove("meta-stale");
    }
  }

  function render() {
    const data = state.data;
    if (!data) return;

    els.updatedAt.textContent = data.updated_at ? `${data.updated_at} HKT` : "--";
    updateFreshness(data.updated_ts);
    els.sbUpdatedAt.textContent = data.hk_sb?.updated_at ? data.hk_sb.updated_at : "--";

    els.tabs.forEach((btn) => {
      btn.setAttribute("aria-selected", btn.dataset.dir === state.direction ? "true" : "false");
    });

    if (state.direction === "southbound") {
      els.content.innerHTML = renderSouthbound(data);
    } else if (state.direction === "trip") {
      els.content.innerHTML = renderTrip(data);
    } else if (state.direction === "return") {
      els.content.innerHTML = renderReturnTrip(data);
    } else if (state.direction === "all") {
      els.content.innerHTML = renderAll(data);
    } else {
      els.content.innerHTML = renderNorthbound(data);
    }

    bindImageHandlers();
  }

  function openLightbox(cam) {
    state.lightboxCam = cam;
    els.lightboxTitle.textContent = cam.title || "實時鏡頭";
    els.lightboxMeta.textContent = cam.sub || "";
    els.lightboxImg.src = cam.currentSrc || withCacheBust(cam.liveUrl, Date.now());
    els.lightbox.classList.add("open");
    els.lightbox.setAttribute("aria-hidden", "false");
  }

  function closeLightbox() {
    els.lightbox.classList.remove("open");
    els.lightbox.setAttribute("aria-hidden", "true");
    state.lightboxCam = null;
  }

  async function refreshAll(manual = false) {
    if (state.loading) return;
    state.loading = true;
    els.refreshBtn.classList.add("loading");
    state.imgStamp = Date.now();
    state.lastFetchMs = state.imgStamp;
    state.countdown = REFRESH_INTERVAL_SEC;

    try {
      const res = await fetch(`data.json?t=${state.imgStamp}`, { cache: "no-store" });
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      state.data = await res.json();
      render();
    } catch (err) {
      if (!state.data) {
        els.content.innerHTML = `
          <div class="card empty-state">
            無法載入監察數據（${esc(err.message)}），請點擊右上角「立即刷新」重試。
          </div>
        `;
      } else if (manual) {
        render();
      }
    } finally {
      state.loading = false;
      els.refreshBtn.classList.remove("loading");
    }
  }

  // Event listeners
  els.tabs.forEach((btn) => {
    btn.addEventListener("click", () => {
      state.direction = btn.dataset.dir;
      localStorage.setItem(STORAGE_KEY, state.direction);
      render();
    });
  });

  els.refreshBtn.addEventListener("click", () => refreshAll(true));

  els.lightboxRefresh.addEventListener("click", () => {
    if (!state.lightboxCam) return;
    els.lightboxImg.src = withCacheBust(state.lightboxCam.liveUrl, Date.now());
  });

  els.lightboxClose.addEventListener("click", closeLightbox);
  els.lightbox.addEventListener("click", (ev) => {
    if (ev.target === els.lightbox) closeLightbox();
  });
  document.addEventListener("keydown", (ev) => {
    if (ev.key === "Escape" && els.lightbox.classList.contains("open")) {
      closeLightbox();
    }
  });

  document.addEventListener("visibilitychange", () => {
    if (!document.hidden && Date.now() - state.lastFetchMs >= 30000) {
      refreshAll(false);
    }
  });

  // 1-second ticker for countdown & relative freshness text
  setInterval(() => {
    if (document.hidden) return;
    if (state.data?.updated_ts) {
      updateFreshness(state.data.updated_ts);
    }
    state.countdown -= 1;
    if (state.countdown <= 0) {
      refreshAll(false);
    } else {
      els.countdown.textContent = `${state.countdown} 秒後刷新`;
    }
  }, 1000);

  if ("serviceWorker" in navigator) {
    window.addEventListener("load", () => {
      navigator.serviceWorker.register("sw.js").catch(() => {});
    });
  }

  refreshAll(false);
})();
