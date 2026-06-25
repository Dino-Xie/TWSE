# TWSE CAPTCHA 收集器 - 子專案

抓取 `bsr.twse.com.tw` 的 CAPTCHA 圖片，供後續 OCR 模型訓練使用。

## 目錄結構

```
captcha_collector/
├── collect.py       # 主收集腳本
├── captchas/        # 圖片輸出目錄（自動建立）
├── progress.json    # 進度紀錄（中斷後可續抓）
└── collector.log    # 執行日誌
```

## 防爬機制

| 機制 | 說明 |
|------|------|
| 隨機延遲 | 每張圖片等待 1.5~6.0 秒（模擬人類操作，可帶參數調整） |
| 長停頓 | 5% 機率插入 15~40s；1% 機率插入 60~120s |
| User-Agent 輪換 | 從 6 個真實瀏覽器 UA 隨機選擇 |
| Session 輪換 | 每 20 張重建 Session（換 Cookie） |
| 每小時上限 | 預設無限制（帶入 `0` 或負數即關閉限制，可帶 `-l` / `--limit` 調整） |
| 指數退避 | 遇到 429/503 自動等更久再重試 |
| MD5 去重 | 跳過已抓過的相同圖片 |
| 中斷續抓 | 進度存 progress.json，隨時可中斷 |
| 自動標記 | 抓取後本機調用 `ddddocr` 辨識，成功（5碼）直接以 `{GT}_*.png` 存檔，否則以 `captcha_*.png` 備用 |

## 使用方式

```bash
# 啟動 conda 環境
conda activate twse

# 抓 500 張（預設）
python captcha_collector/collect.py

# 指定張數
python captcha_collector/collect.py -n 2000

# 查看即時日誌
tail -f captcha_collector/collector.log
```

## 預估時間

| 目標張數 | 預估時間 |
|----------|----------|
| 100 張 | ~15-20 分鐘 |
| 500 張 | ~1.5 小時 |
| 1000 張 | ~3 小時 |
| 2000 張 | ~6 小時 |

> 時間依隨機延遲浮動，屬正常現象。

## 輸出格式

圖片以 `captcha_YYYYMMDD_HHMMSS_μs_<md5前8碼>.png` 命名，例如：

```
captchas/
├── captcha_20240617_143022_123456_a1b2c3d4.png
├── captcha_20240617_143035_789012_e5f6g7h8.png
└── ...
```
