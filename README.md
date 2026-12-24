# 港珠澳大橋口岸即時監察（HZMB Live Monitor）

整合三個官方口岸交通資訊來源的單頁監察儀表板，透過 GitHub Pages 部署、GitHub Actions 定時更新，並在瀏覽器端直接刷新實時鏡頭：

1. **珠海口岸車道**（`https://traffic-info.gzazhka.com:5015/#/`）
   - 支援 **入境珠海** 與 **出境港澳** 雙向擁堵指數、預計排隊距離及候檢時間
   - 直接載入官方實時車道快拍（附本地快取圖片作斷線備份）
2. **香港保安局 Easy Boundary**（`https://www.sb.gov.hk/tc/bwt/status.html?type=outbound`）
   - 直接讀取官方 JSON API（`hzm_tc.json`），精準顯示 **出境 / 入境** 私家車廣場內外輪候分鐘、繁忙等級及金巴參考時間
3. **香港運輸署出行易 CCTV**（`https://www.hkemobility.gov.hk/tc/traffic-information/live/cctv`）
   - 實時顯示 `NL184F`（出境客車通關廣場）、`NL206F`（順朗路）及 `NL131F`（入境客車通關廣場）

## 功能特色
- 方向切換：**北上（港 → 珠）**、**南下（珠 → 港）**、**雙向總覽**
- 所有實時 CCTV 鏡頭於瀏覽器每 **60 秒** 自動刷新，亦可一鍵「立即刷新」或點擊放大檢視
- 統一採用香港時間（`HKT / UTC+8`）顯示更新時間及相對新鮮度
- 數據抓取腳本（`scripts/fetch_data.py`）使用純 Python 標準庫直接呼叫官方 API，無需 Playwright / Chromium，每次執行僅約 3–5 秒

## 本機執行
```bash
python3 scripts/fetch_data.py
python3 -m http.server 8000
```
然後在瀏覽器開啟 `http://localhost:8000`。

## 手動觸發雲端更新
前往 GitHub 儲存庫的 **Actions → Update HZMB Data → Run workflow**。
