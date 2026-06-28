import os
import re
import sys
import json
import time
import random
import logging
from datetime import datetime
import io
import requests
from bs4 import BeautifulSoup
from PIL import Image, ImageOps
import ddddocr

# 設定日誌
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[
        logging.StreamHandler(sys.stdout)
    ]
)
logger = logging.getLogger("captcha_analyzer_preprocessed")

BASE_URL = "https://bsr.twse.com.tw/bshtm/"
MENU_URL = BASE_URL + "bsMenu.aspx"
CAPTCHA_URL = BASE_URL + "CaptchaImage.aspx"

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                  "AppleWebKit/537.36 (KHTML, like Gecko) "
                  "Chrome/120.0.0.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "zh-TW,zh;q=0.9,en;q=0.8",
    "Referer": MENU_URL,
}

SUCCESS_DIR = "dataset/success"
FAILURE_DIR = "dataset/failure"
CHECKPOINT_FILE = "analyzer_checkpoint.json"
REPORT_FILE = "analysis_report.md"

def init_directories():
    os.makedirs(SUCCESS_DIR, exist_ok=True)
    os.makedirs(FAILURE_DIR, exist_ok=True)

def load_checkpoint():
    if os.path.exists(CHECKPOINT_FILE):
        try:
            with open(CHECKPOINT_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
                logger.info(f"載入進度存檔：已完成 {data.get('total', 0)} 次測試，成功: {data.get('success', 0)}, 失敗: {data.get('failure', 0)}")
                return data
        except Exception as e:
            logger.warning(f"讀取進度存檔失敗: {e}，將從頭開始")
    return {"total": 0, "success": 0, "failure": 0, "results": [], "latencies": []}

def save_checkpoint(state):
    try:
        with open(CHECKPOINT_FILE, "w", encoding="utf-8") as f:
            json.dump(state, f, ensure_ascii=False, indent=2)
    except Exception as e:
        logger.error(f"寫入進度存檔失敗: {e}")

def preprocess_image(image_bytes: bytes) -> bytes:
    """
    對原始驗證碼圖片進行色彩反轉 (將黑底白字轉為白底黑字)
    """
    try:
        img = Image.open(io.BytesIO(image_bytes))
        
        # 處理具有透明度的 RGBA 格式，將其貼到白色背景上
        if img.mode == 'RGBA':
            r, g, b, a = img.split()
            bg = Image.new('RGB', img.size, (255, 255, 255))
            bg.paste(img, mask=a)
            img = bg
        elif img.mode != 'RGB':
            img = img.convert('RGB')
            
        # 色彩反轉
        inverted_img = ImageOps.invert(img)
        
        buf = io.BytesIO()
        inverted_img.save(buf, format="PNG")
        return buf.getvalue()
    except Exception as e:
        logger.error(f"圖片前處理色彩反轉失敗: {e}，將使用原圖")
        return image_bytes

def run_analysis(total_samples=100):
    init_directories()
    state = load_checkpoint()
    
    # 初始化 ddddocr (Beta 版)
    logger.info("正在初始化 ddddocr (Beta)...")
    try:
        ocr = ddddocr.DdddOcr(beta=True, show_ad=False)
        logger.info("ddddocr (Beta) 初始化成功！")
    except Exception as e:
        logger.error(f"初始化 ddddocr 失敗: {e}")
        return

    start_num = state["total"]
    if start_num >= total_samples:
        logger.info(f"已達目標測試數量 {total_samples} 張，正在生成報告...")
        generate_report(state, total_samples)
        return

    logger.info(f"開始執行前處理色彩反轉準確度分析。目標樣本數: {total_samples}，剩餘: {total_samples - start_num}")
    
    session = requests.Session()
    session.headers.update(HEADERS)

    for i in range(start_num, total_samples):
        logger.info("-" * 50)
        logger.info(f"進度: {i + 1} / {total_samples}")
        
        retry_delay = 5.0
        success_fetch = False
        
        # 內層重試機制以應對 TWSE 暫時性斷線或封鎖
        while not success_fetch:
            try:
                # 1. 取得頁面 Hidden Fields & GUID
                resp = session.get(MENU_URL, timeout=15)
                if resp.status_code != 200:
                    logger.warning(f"取得 BSR 頁面失敗 (HTTP {resp.status_code})。等待 {retry_delay} 秒後重試...")
                    time.sleep(retry_delay)
                    retry_delay = min(retry_delay * 2, 60.0)
                    continue

                soup = BeautifulSoup(resp.text, "lxml")
                hidden = {}
                for field in ["__VIEWSTATE", "__VIEWSTATEGENERATOR", "__EVENTVALIDATION",
                              "__EVENTTARGET", "__EVENTARGUMENT", "__LASTFOCUS"]:
                    el = soup.find("input", {"name": field})
                    hidden[field] = el["value"] if el else ""

                img_tag = soup.find("img", src=lambda s: s and "CaptchaImage.aspx" in s)
                guid = ""
                if img_tag:
                    src = img_tag.get("src", "")
                    m = re.search(r"guid=([^&]+)", src)
                    if m:
                        guid = m.group(1)

                if not guid:
                    logger.warning("未能在網頁中找到驗證碼 GUID，可能遭到限制。等待 10 秒後重試...")
                    time.sleep(10)
                    continue

                # 2. 獲取驗證碼圖片
                img_resp = session.get(f"{CAPTCHA_URL}?guid={guid}", timeout=15)
                if img_resp.status_code != 200:
                    logger.warning(f"下載驗證碼圖片失敗 (HTTP {img_resp.status_code})。重試...")
                    time.sleep(5)
                    continue
                
                original_bytes = img_resp.content
                success_fetch = True
                
            except Exception as e:
                logger.error(f"網路連線異常: {e}。等待 {retry_delay} 秒後重試...")
                time.sleep(retry_delay)
                retry_delay = min(retry_delay * 2, 60.0)

        # 3. 進行圖片色彩反轉前處理
        preprocessed_bytes = preprocess_image(original_bytes)

        # 4. 執行 ddddocr 辨識與耗時量測 (使用反轉後的圖片)
        t0 = time.time()
        pred_res = ocr.classification(preprocessed_bytes)
        t_ocr = time.time() - t0
        prediction = re.sub(r"[^A-Za-z0-9]", "", pred_res).strip().upper()
        
        logger.info(f"ddddocr (前處理後) 辨識結果: '{prediction}' (耗時: {t_ocr:.3f} 秒)")

        # 5. 模擬 POST 送出至 TWSE 驗證
        t_start_verify = time.time()
        post_data = {
            "__EVENTTARGET": "",
            "__EVENTARGUMENT": "",
            "__LASTFOCUS": "",
            "__VIEWSTATE": hidden.get("__VIEWSTATE", ""),
            "__VIEWSTATEGENERATOR": hidden.get("__VIEWSTATEGENERATOR", ""),
            "__EVENTVALIDATION": hidden.get("__EVENTVALIDATION", ""),
            "CaptchaControl1": prediction,
            "TextBox_Stkno": "2330",
            "RadioButton_Normal": "RadioButton_Normal",
            "btnOK": "查詢",
        }

        is_correct = False
        is_success_query = False
        verify_attempts = 0
        
        while verify_attempts < 3:
            try:
                verify_resp = session.post(
                    MENU_URL,
                    data=post_data,
                    headers={**HEADERS, "Content-Type": "application/x-www-form-urlencoded", "Origin": "https://bsr.twse.com.tw"},
                    timeout=30,
                    allow_redirects=True
                )
                
                if verify_resp.status_code != 200:
                    logger.warning(f"驗證請求失敗 (HTTP {verify_resp.status_code})，重試中...")
                    time.sleep(5)
                    verify_attempts += 1
                    continue
                
                # 判定驗證碼是否正確
                if "驗證碼錯誤" in verify_resp.text:
                    is_correct = False
                elif "查無" in verify_resp.text or "bsContent.aspx" in verify_resp.text or "TableStyle" in verify_resp.text or "BSBig_Label_Stkno" in verify_resp.text:
                    is_correct = True
                else:
                    if "CaptchaImage" in verify_resp.text:
                        is_correct = False
                    else:
                        is_correct = True
                
                is_success_query = True
                break
            except Exception as e:
                logger.error(f"驗證傳送失敗: {e}，重試中...")
                time.sleep(5)
                verify_attempts += 1

        t_verify = time.time() - t_start_verify

        if not is_success_query:
            logger.error("無法完成此驗證碼驗證，跳過本張圖片")
            continue

        # 6. 存檔分類 (這裡儲存反轉後的圖片以便視覺檢驗)
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
        if is_correct:
            logger.info("驗證結果: [成功] (驗證碼正確)")
            state["success"] += 1
            filename = f"{prediction}_{timestamp}.png"
            filepath = os.path.join(SUCCESS_DIR, filename)
            with open(filepath, "wb") as f:
                f.write(preprocessed_bytes)
        else:
            logger.info("驗證結果: [失敗] (驗證碼錯誤)")
            state["failure"] += 1
            filename = f"pred_{prediction}_{timestamp}.png"
            filepath = os.path.join(FAILURE_DIR, filename)
            with open(filepath, "wb") as f:
                f.write(preprocessed_bytes)

        state["total"] += 1
        state["results"].append({
            "index": i + 1,
            "predicted": prediction,
            "success": is_correct,
            "ocr_time": t_ocr,
            "verify_time": t_verify,
            "filename": filename
        })
        state["latencies"].append(t_ocr)

        # 計算當前準確度
        curr_acc = (state["success"] / state["total"]) * 100
        logger.info(f"目前累計準確度 (色彩反轉後): {curr_acc:.2f}% (成功: {state['success']}, 失敗: {state['failure']})")
        
        # 存入 Checkpoint
        save_checkpoint(state)

        # 7. 隨機延遲 (1.5 ~ 2.5 秒) 以避免被鎖 IP
        delay = random.uniform(1.5, 2.5)
        logger.info(f"等待 {delay:.2f} 秒以防被 TWSE 封鎖...")
        time.sleep(delay)

    # 刪除暫存檔並生成報告
    if os.path.exists(CHECKPOINT_FILE):
        os.remove(CHECKPOINT_FILE)
    
    logger.info("=" * 50)
    logger.info("前處理測試完成！正在產出分析報告...")
    generate_report(state, total_samples)

def generate_report(state, total_samples):
    total = state["total"]
    success = state["success"]
    failure = state["failure"]
    accuracy = (success / total) * 100 if total > 0 else 0.0
    
    ocr_times = state["latencies"]
    avg_ocr_time = sum(ocr_times) / len(ocr_times) if ocr_times else 0.0
    max_ocr_time = max(ocr_times) if ocr_times else 0.0
    min_ocr_time = min(ocr_times) if ocr_times else 0.0

    report_content = f"""# ddddocr Beta 驗證碼前處理（色彩反轉）準確度分析報告

本報告為測試驗證碼在**色彩反轉前處理 (Color Inversion)** 後，對 `ddddocr` Beta 版模型在識別臺灣證券交易所 (TWSE) 買賣日報表查詢頁面 (BSR) 驗證碼的準確度分析結果。

## 📊 統計摘要

| 項目 | 數據 | 備註 |
| --- | --- | --- |
| **測試日期** | {datetime.now().strftime("%Y-%m-%d %H:%M:%S")} | - |
| **前處理類型** | **色彩反轉 (ImageOps.invert)** | 轉為白底黑字 |
| **測試樣本總數** | {total} 張 | - |
| **辨識成功件數** | {success} 件 | 正確分類並存入 `dataset/success/` |
| **辨識失敗件數** | {failure} 件 | 錯誤分類並存入 `dataset/failure/` |
| **前處理後準確度** | **{accuracy:.2f}%** | (成功件數 / 總數) * 100% |

## ⚡ 效能與耗時分析

* **平均辨識耗時**: `{avg_ocr_time:.3f}` 秒
* **最快辨識時間**: `{min_ocr_time:.3f}` 秒
* **最慢辨識時間**: `{max_ocr_time:.3f}` 秒

---

## 🔍 部分測試細節 (前 20 筆)

| 序號 | ddddocr 辨識結果 | 驗證結果 | 辨識耗時 | 驗證耗時 | 圖片檔名 |
| --- | --- | --- | --- | --- | --- |
"""
    
    for r in state["results"][:20]:
        status_str = "✅ 成功" if r["success"] else "❌ 失敗"
        report_content += f"| {r['index']} | `{r['predicted']}` | {status_str} | {r['ocr_time']:.3f}s | {r['verify_time']:.3f}s | `{r['filename']}` |\n"

    report_content += "\n*(完整數據及反轉後之圖片請參見本機 dataset 目錄)*\n"

    with open(REPORT_FILE, "w", encoding="utf-8") as f:
        f.write(report_content)
        
    logger.info("=" * 50)
    logger.info(f"分析報告已儲存至: {os.path.abspath(REPORT_FILE)}")
    logger.info(f"【前處理測試結果統計】")
    logger.info(f"總測試張數: {total}")
    logger.info(f"辨識成功: {success}")
    logger.info(f"辨識失敗: {failure}")
    logger.info(f"前處理後準確度: {accuracy:.2f}%")
    logger.info(f"平均辨識耗時: {avg_ocr_time:.3f} 秒")
    logger.info("=" * 50)

if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description="TWSE BSR Captcha ddddocr Beta Accuracy Analyzer with Inversion")
    parser.add_argument("--samples", type=int, default=100, help="測試樣本數量 (預設: 100)")
    args = parser.parse_args()
    
    run_analysis(args.samples)
