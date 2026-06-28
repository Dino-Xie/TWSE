# TWSE 驗證碼辨識準確度分析工具 (四合一整合版)

本工具用於自動化評估與對比 `ddddocr` 驗證碼識別套件在不同模式及不同前處理配置下，對臺灣證券交易所 (TWSE) 買賣日報表查詢系統 (BSR) 驗證碼的辨識準確度與執行效能。

---

## ⚙️ 支援的四種測試方法 (組合)

本工具支援以下四種核心測試方法的任意組合：

| 方法序號 | 模型版本 | 色彩反轉前處理 | `analyzer.py` 指令 (分流存檔與詳細報告) | `test.py` 指令 (線上通過率檢測) |
| :---: | :--- | :---: | :--- | :--- |
| **方法 1** | `ddddocr` Beta 模型 | ❌ 停用 (原圖) | `python analyzer.py --samples 100 --beta --no-invert` | `python test.py --n 100 --solver beta --delay 1.5` |
| **方法 2** | `ddddocr` Beta 模型 |  啟用 (白底) | `python analyzer.py --samples 100 --beta --invert` | `python test.py --n 100 --solver beta_invert --delay 1.5` |
| **方法 3** | `ddddocr` 標準模型 | ❌ 停用 (原圖) | `python analyzer.py --samples 100 --no-beta --no-invert` | `python test.py --n 100 --solver baseline --delay 1.5` |
| **方法 4** | `ddddocr` 標準模型 |  啟用 (白底) | `python analyzer.py --samples 100 --no-beta --invert` | `python test.py --n 100 --solver invert --delay 1.5` |

---

## 🚀 操作說明步驟

### 1. 開啟終端機並啟用 Conda 環境
請先打開您的終端機，並啟用本專案的 `twse` 虛擬環境：
```bash
# 1. 切換至整合分析專案目錄
cd /Users/dino.xie/project/lab/TWSE/captcha_analyzer_unified

# 2. 啟用 Conda 環境
conda activate TWSE
```

### 2. 安裝環境依賴 (首度執行時)
確保虛擬環境中已安裝所有需要的套件：
```bash
python -m pip install -r requirements.txt
```

### 3. 執行測試與存檔工具 (`analyzer.py`)
您可以根據需要執行上方表格中的 `analyzer.py` 指令。此工具會將圖片存檔分類並輸出單獨的 MD 分析報告。例如，要測試 **「標準模型 + 色彩反轉」** 跑 100 張，執行：
```bash
python analyzer.py --samples 100 --no-beta --invert
```

### 4. 執行線上通過率測試工具 (`test.py`)
如果您不需要將圖片存檔，僅需快速測試並測量線上查詢的通過率（透過確認是否有出現 CSV 下載連結來判定對錯），可以使用 `test.py`。例如，要測試 **「標準模型 + 色彩反轉」** 跑 100 張，執行：
```bash
python test.py --n 100 --solver invert --delay 1.5
```
*(註：`--n` 代表挑戰次數，`--delay` 建議設為 1.5 秒以上以防 IP 被證交所封鎖)*

---

## 📂 測試結果與統計報告輸出位置 (針對 `analyzer.py`)

為避免數據混淆，每次執行 `analyzer.py` 的圖片和報告都會根據配置自動**分流儲存**：

### 1. 驗證碼分類圖片目錄 (`dataset/`)
測試圖片會依據您執行的模式存入對應目錄，並依據驗證真值分類：
* **方法 1 (beta_original)**：
  - `dataset/beta_original/success/` - 辨識成功的原始驗證碼圖片
  - `dataset/beta_original/failure/` - 辨識失敗的原始驗證碼圖片
* **方法 2 (beta_inverted)**：
  - `dataset/beta_inverted/success/` - 辨識成功的白底反轉圖片
  - `dataset/beta_inverted/failure/` - 辨識失敗的白底反轉圖片
* **方法 3 (standard_original)**：
  - `dataset/standard_original/success/` - 辨識成功的原始驗證碼圖片
  - `dataset/standard_original/failure/` - 辨識失敗的原始驗證碼圖片
* **方法 4 (standard_inverted)**：
  - `dataset/standard_inverted/success/` - 辨識成功的白底反轉圖片
  - `dataset/standard_inverted/failure/` - 辨識失敗的白底反轉圖片

### 2. 獨立統計分析報告 (`report_*.md`)
每次運行完成後，會在當前目錄下生成對應的 Markdown 格式報告：
* 方法 1 報告：`report_beta_original.md`
* 方法 2 報告：`report_beta_inverted.md`
* 方法 3 報告：`report_standard_original.md`
* 方法 4 報告：`report_standard_inverted.md`

每份報告會詳列該次運行的**整體準確度 (%)**、辨識件數、以及各張測試圖的耗時與檔名細節，方便您進行橫向對比分析。

