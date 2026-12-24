(() => {
  const REFRESH_INTERVAL_SEC = 60;
  const STORAGE_KEY = "hzmb_monitor_direction";

  let state = {
    data: null,
    direction: localStorage.getItem(STORAGE_KEY) || "northbound",
    countdown: REFRESH_INTERVAL_SEC,
    imgStamp: Date.now(),
    lightboxCam: null,
    loading: false,
    mapFocus: "all",
  };

  let trafficMap = null;
  let trafficLayer = null;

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

  function renderHkSbCard(sb, dirKey) {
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
        <div class="extra-row">
          <span>金巴參考：${esc(busSummary || "--")}</span>
          <a class="section-link" href="${esc(detailUrl)}" target="_blank" rel="noopener noreferrer">保安局詳情 ↗</a>
        </div>
      </article>
    `;
  }

  function renderZhuhaiCard(zh, dirKey) {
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
          ${renderHkSbCard(data.hk_sb, "departure")}
          ${renderZhuhaiCard(data.zhuhai, "inbound")}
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
          ${renderZhuhaiCard(data.zhuhai, "outbound")}
          ${renderHkSbCard(data.hk_sb, "arrival")}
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

  function renderTrip(data) {
    const trip = data.trip_route;
    if (!trip) {
      return '<div class="card empty-state">暫未載入路線資料，請點擊「立即刷新」。</div>';
    }

    const stops = trip.stops || [];
    const legs = trip.legs || [];
    const amapLive = trip.amap_live || {};
    const total = amapLive.total;

    const stopsHtml = stops
      .map(
        (s) => `
        <div class="stop-chip">
          <span class="stop-role">${esc(s.role)}</span>
          <span class="stop-name">${esc(s.short || s.name)}</span>
          <span class="stop-region">${esc(s.region || "")}</span>
        </div>`
      )
      .join("");

    const kpiHtml =
      amapLive.enabled && total
        ? `
        <div class="trip-kpi-grid">
          <div class="metric-box">
            <div class="metric-label">全程預計車程</div>
            <div class="metric-value" style="font-size:1.18rem;">${esc(formatDuration(total.duration_min))}</div>
            <div class="metric-note">高德實時路況估算</div>
          </div>
          <div class="metric-box">
            <div class="metric-label">預計到達（HKT）</div>
            <div class="metric-value" style="font-size:1.18rem;">${esc(total.eta_clock_hkt || "--")}</div>
            <div class="metric-note">不含口岸查驗時間</div>
          </div>
          <div class="metric-box">
            <div class="metric-label">全程距離 / 路費</div>
            <div class="metric-value" style="font-size:1.18rem;">${esc(total.distance_km)} km</div>
            <div class="metric-note">高速路費約 ¥${esc(total.tolls_cny)} · 紅綠燈 ${esc(total.traffic_lights)} 個</div>
          </div>
          <div class="metric-box">
            <div class="metric-label">沿途擁堵評估</div>
            <div class="metric-value" style="font-size:1.05rem;">
              <span class="badge ${badgeClass(total.severity)}">${esc(total.status_label)}</span>
            </div>
            <div class="metric-note">${
              total.jammed_roads?.length
                ? `擁堵路段：${esc(total.jammed_roads.join("、"))}`
                : `緩行 ${esc(total.slow_km)} km · 擁堵 ${esc(total.jam_km)} km`
            }</div>
          </div>
        </div>`
        : "";

    const legCardsHtml = legs
      .map((leg) => {
        const live = leg.live;
        const badgeHtml = live
          ? `<span class="badge ${badgeClass(live.severity)}">${esc(live.status_label)}</span>`
          : `<span class="badge badge-unknown">常規參考</span>`;
        const statsHtml = live
          ? `
            <span>實時車程 <strong>${esc(formatDuration(live.duration_min))}</strong></span>
            <span>距離 <strong>${esc(live.distance_km)} km</strong></span>
            <span>路費 <strong>¥${esc(live.tolls_cny)}</strong></span>`
          : `
            <span>參考車程 <strong>約 ${esc(formatDuration(leg.baseline_min))}</strong></span>
            <span>距離 <strong>約 ${esc(leg.baseline_km)} km</strong></span>`;
        const footNote = live?.jammed_roads?.length
          ? `擁堵路段：${live.jammed_roads.join("、")}`
          : live
            ? `緩行 ${live.slow_km} km · 擁堵 ${live.jam_km} km`
            : "點擊右側直接開啟高德實時路況";

        return `
          <article class="leg-card">
            <div class="leg-card-top">
              <div>
                <div class="leg-badge">${esc(leg.badge)}</div>
                <h3 class="card-title">${esc(leg.title)}</h3>
                <div class="card-subtitle">${esc(leg.highway)}</div>
              </div>
              ${badgeHtml}
            </div>
            <div class="leg-stats">${statsHtml}</div>
            <div class="leg-card-foot">
              <span>${esc(footNote)}</span>
              <a class="section-link" href="${esc(leg.amap_url)}" target="_blank" rel="noopener noreferrer">查看高德實時路況 ↗</a>
            </div>
          </article>`;
      })
      .join("");

    const tipHtml = amapLive.enabled
      ? ""
      : `<div class="amap-api-tip">
          進階提示：上方地圖已即時顯示高德紅／黃／綠實時路況圖層（免登入、無驗證碼）；如欲同時在下方 5 張卡片自動每 5 分鐘顯示實時車程分鐘、路費與塞車路名，只需於 GitHub Repo 的 Secrets 新增免費個人 <code>AMAP_API_KEY</code> 即可自動啟用。
        </div>`;

    return `
      <section class="section-block">
        <article class="card">
          <div class="trip-hero">
            <div>
              <h2 class="card-title" style="font-size:1.1rem;">${esc(trip.name)}</h2>
              <div class="card-subtitle">${esc(trip.subtitle)}</div>
            </div>
            <a class="primary-link-btn" href="${esc(trip.share_url)}" target="_blank" rel="noopener noreferrer">
              用高德地圖開啟完整路線 ↗
            </a>
          </div>
          <div class="trip-stops">${stopsHtml}</div>
          ${kpiHtml}
        </article>
      </section>

      <section class="section-block">
        <div class="section-header">
          <h2>1. 港珠澳口岸通關速覽（北上必經）</h2>
        </div>
        <div class="status-grid">
          ${renderHkSbCard(data.hk_sb, "departure")}
          ${renderZhuhaiCard(data.zhuhai, "inbound")}
        </div>
      </section>

      <section class="section-block">
        <div class="section-header">
          <h2>2. 高德實時路況地圖（免登入 · 即時顯示高速紅／黃／綠路況）</h2>
          <a class="section-link" href="${esc(trip.share_url)}" target="_blank" rel="noopener noreferrer">完整 6 站高德導航 ↗</a>
        </div>

        <div class="traffic-map-card">
          <div class="traffic-map-bar">
            <div class="map-focus-group" id="map-focus-group">
              <button type="button" class="map-focus-btn ${state.mapFocus === "all" ? "active" : ""}" data-focus="all">全程總覽</button>
              <button type="button" class="map-focus-btn ${state.mapFocus === "hzmb" ? "active" : ""}" data-focus="hzmb">香港 &amp; 港珠澳大橋</button>
              <button type="button" class="map-focus-btn ${state.mapFocus === "zh_fs" ? "active" : ""}" data-focus="zh_fs">珠佛高速段</button>
              <button type="button" class="map-focus-btn ${state.mapFocus === "fs_hh" ? "active" : ""}" data-focus="fs_hh">廣清高速段</button>
              <button type="button" class="map-focus-btn ${state.mapFocus === "qy" ? "active" : ""}" data-focus="qy">清遠 &amp; 長隆段</button>
            </div>
            <button type="button" id="refresh-traffic-layer-btn" class="refresh-btn">刷新路況圖層</button>
          </div>
          <div id="amap-traffic-map" class="traffic-map-canvas" aria-label="高德實時路況地圖"></div>
          <div class="traffic-map-foot">
            <div class="traffic-legend">
              <span class="legend-item"><i class="legend-swatch swatch-green"></i>暢通</span>
              <span class="legend-item"><i class="legend-swatch swatch-yellow"></i>緩行</span>
              <span class="legend-item"><i class="legend-swatch swatch-red"></i>擁堵</span>
              <span class="legend-item"><i class="legend-swatch swatch-darkred"></i>嚴重擁堵</span>
            </div>
            <span id="traffic-layer-updated">高德實時路況圖層已載入</span>
          </div>
        </div>

        <div class="leg-grid">${legCardsHtml}</div>
        ${tipHtml}
      </section>

      ${renderHkCctvSection(
        trip.hk_cctv || [],
        null,
        "3. 香港出發沿途實時 CCTV（灝景灣 → 青嶼幹線 → 北大嶼山公路 → 港珠澳香港口岸）"
      )}
    `;
  }

  function destroyTrafficMap() {
    if (trafficMap) {
      trafficMap.remove();
      trafficMap = null;
      trafficLayer = null;
    }
  }

  function buildTrafficTileUrl(ts) {
    return `https://tm.amap.com/trafficengine/mapabc/traffictile?v=1.0&t=1&x={x}&y={y}&z={z}&_=${ts}`;
  }

  function mountAmapTrafficMap(trip) {
    destroyTrafficMap();
    const el = document.getElementById("amap-traffic-map");
    if (!el || typeof window.L === "undefined") return;

    const L = window.L;
    const stops = trip?.stops || [];
    trafficMap = L.map(el, {
      zoomControl: true,
      attributionControl: true,
      minZoom: 8,
      maxZoom: 16,
    });

    // Amap GCJ-02 HiDPI road base layer
    L.tileLayer(
      "https://webrd0{s}.is.autonavi.com/appmaptile?lang=zh_cn&size=1&scale=2&style=8&x={x}&y={y}&z={z}",
      {
        subdomains: ["1", "2", "3", "4"],
        maxZoom: 16,
        attribution: "地圖及實時路況 © 高德地圖",
      }
    ).addTo(trafficMap);

    // Amap live traffic overlay (green/yellow/red/dark-red)
    trafficLayer = L.tileLayer(buildTrafficTileUrl(state.imgStamp), {
      maxZoom: 16,
      opacity: 0.92,
      zIndex: 10,
    }).addTo(trafficMap);

    // Subtle route guide polyline (dashed so it never hides traffic colors)
    const latlngs = stops.map((s) => [s.lat, s.lon]);
    if (latlngs.length >= 2) {
      L.polyline(latlngs, {
        color: "#0284c7",
        weight: 2.5,
        opacity: 0.55,
        dashArray: "6 8",
        interactive: false,
      }).addTo(trafficMap);
    }

    // Numbered markers for all 6 stops
    const pinLabels = ["起", "1", "2", "3", "4", "終"];
    stops.forEach((s, idx) => {
      const cls = idx === 0 ? "is-origin" : idx === stops.length - 1 ? "is-dest" : "";
      const icon = L.divIcon({
        className: "",
        html: `<div class="amap-stop-pin ${cls}">${pinLabels[idx] || idx}</div>`,
        iconSize: [26, 26],
        iconAnchor: [13, 13],
      });
      L.marker([s.lat, s.lon], { icon })
        .bindPopup(`<strong>${esc(s.role)}：${esc(s.name)}</strong><br>${esc(s.region || "")}`)
        .addTo(trafficMap);
    });

    const focusBoundsMap = {
      all: latlngs,
      hzmb: stops.slice(0, 2).map((s) => [s.lat, s.lon]),
      zh_fs: stops.slice(1, 3).map((s) => [s.lat, s.lon]),
      fs_hh: stops.slice(2, 4).map((s) => [s.lat, s.lon]),
      qy: stops.slice(3, 6).map((s) => [s.lat, s.lon]),
    };

    function applyFocus(focusKey) {
      const pts = focusBoundsMap[focusKey] || latlngs;
      if (pts.length >= 2) {
        trafficMap.fitBounds(L.latLngBounds(pts), { padding: [36, 36], maxZoom: 13 });
      }
    }

    applyFocus(state.mapFocus);

    const focusBtns = document.querySelectorAll(".map-focus-btn");
    focusBtns.forEach((btn) => {
      btn.addEventListener("click", () => {
        state.mapFocus = btn.dataset.focus;
        focusBtns.forEach((b) => b.classList.toggle("active", b.dataset.focus === state.mapFocus));
        applyFocus(state.mapFocus);
      });
    });

    const refreshLayerBtn = document.getElementById("refresh-traffic-layer-btn");
    const updatedLabel = document.getElementById("traffic-layer-updated");
    if (refreshLayerBtn) {
      refreshLayerBtn.addEventListener("click", () => {
        const now = Date.now();
        if (trafficLayer) {
          trafficLayer.setUrl(buildTrafficTileUrl(now));
        }
        if (updatedLabel) {
          const t = new Date().toLocaleTimeString("zh-HK", { hour12: false, timeZone: "Asia/Hong_Kong" });
          updatedLabel.textContent = `路況圖層已刷新（${t} HKT）`;
        }
      });
    }
  }

  function refreshLiveAssetsInPlace() {
    const imgs = els.content.querySelectorAll("img[data-live-url]");
    imgs.forEach((img) => {
      img.dataset.usedFallback = "0";
      img.dataset.retries = "0";
      img.src = withCacheBust(img.dataset.liveUrl, state.imgStamp);
    });
    if (trafficLayer) {
      trafficLayer.setUrl(buildTrafficTileUrl(state.imgStamp));
      const updatedLabel = document.getElementById("traffic-layer-updated");
      if (updatedLabel) {
        const t = new Date().toLocaleTimeString("zh-HK", { hour12: false, timeZone: "Asia/Hong_Kong" });
        updatedLabel.textContent = `路況圖層已自動刷新（${t} HKT）`;
      }
    }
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

  function render() {
    const data = state.data;
    if (!data) return;

    destroyTrafficMap();

    els.updatedAt.textContent = data.updated_at ? `${data.updated_at} HKT` : "--";
    els.updatedAgo.textContent = formatAgo(data.updated_ts);
    els.sbUpdatedAt.textContent = data.hk_sb?.updated_at ? data.hk_sb.updated_at : "--";

    els.tabs.forEach((btn) => {
      btn.setAttribute("aria-selected", btn.dataset.dir === state.direction ? "true" : "false");
    });

    if (state.direction === "southbound") {
      els.content.innerHTML = renderSouthbound(data);
    } else if (state.direction === "trip") {
      els.content.innerHTML = renderTrip(data);
      mountAmapTrafficMap(data.trip_route);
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
    state.countdown = REFRESH_INTERVAL_SEC;

    const prevUpdatedTs = state.data?.updated_ts;

    try {
      const res = await fetch(`data.json?t=${state.imgStamp}`, { cache: "no-store" });
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const nextData = await res.json();
      const hadData = Boolean(state.data);
      state.data = nextData;

      // Preserve user's map zoom/pan on background ticks if data.json hasn't changed
      if (hadData && !manual && state.direction === "trip" && nextData.updated_ts === prevUpdatedTs && trafficMap) {
        els.updatedAgo.textContent = formatAgo(nextData.updated_ts);
        refreshLiveAssetsInPlace();
      } else {
        render();
      }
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
    if (!document.hidden && state.countdown <= 10) {
      refreshAll(false);
    }
  });

  // 1-second ticker for countdown & relative freshness text
  setInterval(() => {
    if (document.hidden) return;
    if (state.data?.updated_ts) {
      els.updatedAgo.textContent = formatAgo(state.data.updated_ts);
    }
    state.countdown -= 1;
    if (state.countdown <= 0) {
      refreshAll(false);
    } else {
      els.countdown.textContent = `${state.countdown} 秒後刷新`;
    }
  }, 1000);

  refreshAll(false);
})();
