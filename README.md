# 港珠澳口岸即時監察

一個用 GitHub Pages + GitHub Actions 自動更新的港珠澳口岸狀態儀表板。

## 功能
- 顯示珠海口岸擁堵等級、排隊長度、候檢時間
- 顯示香港保安局私家車輪候時間
- 嵌入香港運輸署 CCTV（NL184F / NL131F / NL206F）
- 顯示珠海口岸車道快拍（需後端刷新圖片 URL）

## 部署步驟

1. 到 **Settings → Pages**，選擇 `main` branch / root 作為來源
2. 到 **Actions** 分頁，確認 workflow 已啟用
3. 可以手動執行一次 workflow，或等待定時觸發

## 注意事項
- 珠海口岸的資料介面與圖片 token 可能需要進一步調整 `scripts/fetch_data.py`
- 圖片 URL 有時效性，Actions 每次跑時會嘗試更新
- 香港保安局頁面目前為簡易解析，可再加強

## 手動觸發更新
到 GitHub Actions 頁面，選擇 "Update HZMB Data" → Run workflow
