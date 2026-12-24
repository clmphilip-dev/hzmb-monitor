# 港珠澳大橋口岸即時監察（HZMB Live Monitor）

整合港珠澳大橋口岸與清遠長隆自駕路線的即時交通監察儀表板，透過 GitHub Pages 部署、GitHub Actions 定時更新，並在瀏覽器端直接刷新實時鏡頭：

1. **珠海口岸車道**（`https://traffic-info.gzazhka.com:5015/#/`）
   - 支援 **入境珠海** 與 **出境港澳** 雙向擁堵指數、預計排隊距離及候檢時間
   - 直接載入官方實時車道快拍（附本地快取圖片作斷線備份）
2. **香港保安局 Easy Boundary**（`https://www.sb.gov.hk/tc/bwt/status.html?type=outbound`）
   - 直接讀取官方 JSON API（`hzm_tc.json`），精準顯示 **出境 / 入境** 私家車廣場內外輪候分鐘、繁忙等級及金巴參考時間
3. **香港運輸署出行易 CCTV**（`https://www.hkemobility.gov.hk/tc/traffic-information/live/cctv`）
   - 實時顯示 `NL184F`（出境客車通關廣場）、`NL206F`（順朗路）、`NL131F`（入境客車通關廣場）及青嶼幹線 / 北大嶼山公路沿途鏡頭
4. **清遠長隆自駕去程／回程路線監察**
   - **去程**（`https://surl.amap.com/rITlTySsgy5`）：灝景灣 → 港珠澳大橋珠海口岸 → 佛山東服務區 → 橫荷服務區 → 鴻福漁港（荷興廣場總店）→ 清遠長隆度假區 A 停車場
   - **回程獨立頁面**（`return.html`，`https://surl.amap.com/Jh3877s23Si`）：清遠新世界酒店 → 佛山東服務區（南沙方向）→ 港珠澳大橋珠海口岸 → 香港口岸 → 灝景灣
   - 簡潔分段實時路況列表（自動分析高德實時路況圖層顯示 `暢通 / 輕微緩行 / 部分緩行 / 局部擁堵` 與綠黃紅比例條）、沿途實時 CCTV 及一鍵跳轉高德導航

## 進階功能：自動計算全程高德實時 ETA（可選）
如需在儀表板自動顯示全程預計車程、預計到達時間（HKT）、高速路費及擁堵路段名稱：
1. 於高德開放平台申請免費個人 **Web 服務（Web Service）API Key**
2. 到本儲存庫 **Settings → Secrets and variables → Actions → New repository secret**
3. 新增 Secret 名稱 `AMAP_API_KEY`，貼上你的 Key 後重新執行一次 workflow 即可自動啟用

## 進階功能：Telegram 自動出發／塞車提醒（可選）
當珠海口岸由擁堵回落至順暢（適合出發）、口岸突然轉塞，或清遠高速出現局部擁堵時，可自動發送 Telegram 通知：
1. 於 Telegram 找 `@BotFather` 建立 Bot 並取得 `TELEGRAM_BOT_TOKEN`
2. 取得你的 `TELEGRAM_CHAT_ID`（例如傳訊息給 `@userinfobot` 或剛建立的 Bot 後查 `/getUpdates`）
3. 到 **Settings → Secrets and variables → Actions** 新增 `TELEGRAM_BOT_TOKEN` 與 `TELEGRAM_CHAT_ID`
4. 到 **Actions → Update HZMB Data & Deploy Pages → Run workflow**，勾選 **Send a test Telegram notification** 即可測試收訊

## 本機執行
```bash
python3 scripts/fetch_data.py
python3 -m http.server 8000
```
然後在瀏覽器開啟 `http://localhost:8000`。
