# 台股融資餘額監測（電子供應鏈）

資料來源：臺灣證券交易所〈信用交易統計〉。涵蓋整體市場，以及 8 個電子相關產業：
半導體業、電腦及週邊設備業、光電業、通信網路業、電子零組件業、電子通路業、資訊服務業、其他電子業。

```
fetch_margin.py        爬蟲（僅用 Python 標準庫）
data/margin.json       累積的歷史資料
data/margin.js         同一份資料的網頁版（index.html 讀這個）
index.html             儀表板
.github/workflows/     自動排程
```

## 部署步驟（GitHub Actions + GitHub Pages）

1. 在 GitHub 建立一個新 repo，把這個資料夾全部上傳（含隱藏資料夾 `.github`）。
2. **Settings → Actions → General → Workflow permissions** 選「Read and write permissions」。
3. **Actions → Update TWSE margin data → Run workflow**，填：
   - `days` = `730`
   - `budget_minutes` = `330`

   回溯 2 年約需 4～5 小時（每個交易日 9 次請求，刻意放慢避免被封 IP）。
   若單次沒跑完，直接再按一次，會從上次中斷處接續。
4. **Settings → Pages → Deploy from a branch → main / (root)**，幾分鐘後即可用網址開啟。
5. 之後每個週一至週五台灣時間 21:30 與 23:30 會自動更新，不需操作。

頁面右上角「↻ 重新載入資料」會重新讀取最新的 `data/margin.js`。

## 本機使用

```bash
python fetch_margin.py --days 730      # 抓資料
# 然後直接雙擊 index.html 開啟（資料以 data/margin.js 載入，不需架伺服器）
```

## 注意

- 證交所對過於頻繁的請求會封鎖 IP，請勿把 `--delay` 調到 2 秒以下。
- 融資融券資料在收盤後晚間才公布，白天按更新抓不到當天數字。
- 各產業只能由個股明細加總「張數」；證交所沒有提供產業別的融資金額。
- 證交所若調整網頁 API 格式，爬蟲會報錯並保留已抓資料，不會寫入殘缺的日期。
