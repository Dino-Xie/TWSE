# TWSE 驗證碼辨識準確度對比分析報告 (ddddocr 1000張樣本測試)

本報告詳細記錄與對比評估開源驗證碼識別套件 `ddddocr` 在識別「臺灣證券交易所 (TWSE) 買賣日報表查詢系統 (BSR)」驗證碼時，使用不同模型（Beta版與標準版）及不同前處理（色彩反轉）組合下的實際準確度與執行效能。

---

## 🛠 測試方法與流程 (How It Was Tested)

為確保測試結果的真實性與統計學意義，本測試採用以下標準進行：

1. **大樣本測試**：
   針對四種測試組合（模型 × 前處理），每種組合皆獨立拉取並測試了 **1,000 張** 驗證碼圖片，累計測試樣本達 **4,000 張**。
2. **無人工標註的真值判定 (Server Oracle)**：
   本工具直接利用 TWSE 的網頁查詢機制進行結果驗證：
   - 腳本將 `ddddocr` 的辨識答案填入 `CaptchaControl1` 欄位，並送出查詢（以台積電股票代碼 `2330` 為查詢對象）。
   - 若回傳網頁包含「驗證碼錯誤」字樣，即判定為**辨識失敗 (X)**。
   - 若回傳網頁成功跳轉、載入明細表格，或顯示「查無資料」（代表驗證碼正確，只是該股票當日無成交），即判定為**辨識成功 (OK)**。
3. **安全防禦與防封鎖機制**：
   - 每次請求之間設定了 **1.5 秒 ~ 2.5 秒的隨機延遲**，以防被證交所防爬蟲機制封鎖 IP。
   - 腳本在面對網路斷線或證交所暫時性拒絕連線時，會進入等候重試機制，不計入 OCR 的準確度失誤。
4. **進度防中斷 (Checkpoint)**：
   採用獨立的 JSON Checkpoint 檔案，在測試中斷時可隨時接續，保障 1,000 張大樣本的完整運行。

---

## 📈 測試結果對比 (Results)

以下為四種組合在 1,000 張樣本測試下的詳細數據：

| 測試方法組合 | 測試總量 | 成功辨識 | 失敗辨識 | 整體準確度 (Accuracy) | 平均辨識耗時 | 統計報告檔連結 |
| :--- | :---: | :---: | :---: | :---: | :---: | :--- |
| **標準模型 + 色彩反轉 (standard_inverted)** | 1,000 張 | **941 件** | **59 件** | **94.10%** 🏆 | **0.011 秒** ⚡ | [report_standard_inverted.md](file:///Users/dino.xie/project/lab/TWSE/captcha_analyzer_unified/report_standard_inverted.md) |
| **Beta 模型 + 色彩反轉 (beta_inverted)** | 1,000 張 | 886 件 | 114 件 | **88.60%** | 0.018 秒 | [report_beta_inverted.md](file:///Users/dino.xie/project/lab/TWSE/captcha_analyzer_unified/report_beta_inverted.md) |
| **Beta 模型 + 原始圖片 (beta_original)** | 1,000 張 | 693 件 | 307 件 | **69.30%** | 0.019 秒 | [report_beta_original.md](file:///Users/dino.xie/project/lab/TWSE/captcha_analyzer_unified/report_beta_original.md) |
| **標準模型 + 原始圖片 (standard_original)** | 1,000 張 | 643 件 | 357 件 | **64.30%** | 0.012 秒 | [report_standard_original.md](file:///Users/dino.xie/project/lab/TWSE/captcha_analyzer_unified/report_standard_original.md) |

---

## 🔍 分析與討論 (Analysis & Discussion)

### 1. 「色彩反轉前處理」的決定性效果
* TWSE 的驗證碼原始成像為「深色背景、白色文字」，帶有隨機的噪點和干擾線。
* 經過前處理進行**色彩反轉（轉為白底黑字）**後，**標準模型的準確度由 64.30% 暴增至 94.10%（大幅提升了 +29.80%）**；**Beta 模型準確度由 69.30% 提升至 88.60%（提升了 +19.30%）**。
* *原因分析*：`ddddocr` 的模型主要是用「白底黑字」的常見驗證碼集訓練出來的，色彩反轉成功消除了深色背景的噪點干擾，讓字元形體特徵完美對齊模型內部的神經網路權重。

### 2. 標準模型反轉（Standard Inverted）勝過 Beta 模型
* 雖然 Beta 模型在處理原始黑底圖片時表現略優於標準模型（69.30% vs 64.30%），但一旦**啟用色彩反轉**，標準模型的表現反超 Beta 模型（94.10% vs 88.60%）。
* 標準模型具備更佳的泛化性，且運算開銷更低，其平均辨識耗時僅需 **0.011 秒**，是速度最快、準確度最高的最佳組合。

---

## 💡 專案主爬蟲優化建議 (Recommendations)

基於此 4,000 張大樣本的實測數據，我們強烈建議將原本主系統 [scraper.py](file:///Users/dino.xie/project/lab/TWSE/scraper.py) 的驗證碼識別策略進行調整：

```python
# 建議修改方向：停用 beta 模型，並在辨識前加入色彩反轉邏輯
# 1. 載入標準模型 (DdddOcr 預設 beta=False)
DDDD_OCR = ddddocr.DdddOcr(beta=False, show_ad=False)

# 2. 辨識前進行色彩反轉
def solve_captcha_ocr(image_bytes: bytes) -> str:
    # 進行色彩反轉 (黑底白字 ➡️ 白底黑字)
    img = Image.open(io.BytesIO(image_bytes)).convert("L")
    inverted_img = ImageOps.invert(img)
    buf = io.BytesIO()
    inverted_img.convert("RGB").save(buf, format="PNG")
    processed_bytes = buf.getvalue()
    
    # 送交辨識
    res = DDDD_OCR.classification(processed_bytes)
    return normalize_twse_text(res)
```
這將使主系統的自動查詢成功率從原先的 ~69% 直接躍升至 **94.10%**，大幅降低重試等待的時間，帶來極致的效能提升！
