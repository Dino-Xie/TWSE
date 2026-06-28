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
logger = logging.getLogger("unified_analyzer")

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

def preprocess_image(image_bytes: bytes) -> bytes:
    """
    色彩反轉 (將黑底白字轉為白底黑字)
    """
    try:
        img = Image.open(io.BytesIO(image_bytes))
        if img.mode == 'RGBA':
            r, g, b, a = img.split()
            bg = Image.new('RGB', img.size, (255, 255, 255))
            bg.paste(img, mask=a)
            img = bg
        elif img.mode != 'RGB':
            img = img.convert('RGB')
        inverted_img = ImageOps.invert(img)
        buf = io.BytesIO()
        inverted_img.save(buf, format="PNG")
        return buf.getvalue()
    except Exception as e:
        logger.error(f"色彩反轉前處理失敗: {e}，使用原圖")
        return image_bytes

def run_analysis(args):
    # 定義動態檔名與目錄
    model_name = "beta" if args.beta else "standard"
    preprocess_name = "inverted" if args.invert else "original"
    run_id = f"{model_name}_{preprocess_name}"
    
    success_dir = f"dataset/{run_id}/success"
    failure_dir = f"dataset/{run_id}/failure"
    checkpoint_file = f"checkpoint_{run_id}.json"
    report_file = f"report_{run_id}.md"

    os.makedirs(success_dir, exist_ok=True)
    os.makedirs(failure_dir, exist_ok=True)

    # 讀取 Checkpoint
    state = {"total": 0, "success": 0, "failure": 0, "results": [], "latencies": []}
    if os.path.exists(checkpoint_file):
        try:
            with open(checkpoint_file, "r", encoding="utf-8") as f:
                state = json.load(f)
                logger.info(f"【{run_id}】載入進度存檔：已完成 {state['total']} 次測試，成功: {state['success']}, 失敗: {state['failure']}")
        except Exception as e:
            logger.warning(f"讀取進度存檔失敗: {e}，從頭開始")

    start_num = state["total"]
    if start_num >= args.samples:
        logger.info(f"【{run_id}】已達目標測試數量 {args.samples} 張，正在生成報告...")
        generate_report(state, args.samples, run_id, report_file)
        return

    logger.info(f"【{run_id}】開始測試。目標樣本數: {args.samples}，已完成: {start_num}")
    
    # 初始化 ddddocr
    logger.info(f"正在初始化 ddddocr (beta={args.beta})...")
    try:
        ocr = ddddocr.DdddOcr(beta=args.beta, show_ad=False)
        logger.info("ddddocr 初始化成功！")
    except Exception as e:
        logger.error(f"初始化 ddddocr 失敗: {e}")
        return

    session = requests.Session()
    session.headers.update(HEADERS)

    for i in range(start_num, args.samples):
        logger.info("-" * 50)
        logger.info(f"【{run_id}】進度: {i + 1} / {args.samples}")
        
        retry_delay = 5.0
        success_fetch = False
        original_bytes = b""
        hidden = {}
        
        while not success_fetch:
            try:
                resp = session.get(MENU_URL, timeout=15)
                if resp.status_code != 200:
                    logger.warning(f"取得 BSR 頁面失敗 (HTTP {resp.status_code})。等待 {retry_delay} 秒後重試...")
                    time.sleep(retry_delay)
                    retry_delay = min(retry_delay * 2, 60.0)
                    continue

                soup = BeautifulSoup(resp.text, "lxml")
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
                    logger.warning("找不到驗證碼 GUID，可能遭到限制。等待 10 秒後重試...")
                    time.sleep(10)
                    continue

                img_resp = session.get(f"{CAPTCHA_URL}?guid={guid}", timeout=15)
                if img_resp.status_code != 200:
                    logger.warning("下載驗證碼圖片失敗，重試...")
                    time.sleep(5)
                    continue
                
                original_bytes = img_resp.content
                success_fetch = True
                
            except Exception as e:
                logger.error(f"網路連線異常: {e}。等待 {retry_delay} 秒後重試...")
                time.sleep(retry_delay)
                retry_delay = min(retry_delay * 2, 60.0)

        # 前處理
        if args.invert:
            processed_bytes = preprocess_image(original_bytes)
        else:
            processed_bytes = original_bytes

        # 辨識
        t0 = time.time()
        pred_res = ocr.classification(processed_bytes)
        t_ocr = time.time() - t0
        prediction = re.sub(r"[^A-Za-z0-9]", "", pred_res).strip().upper()
        
        logger.info(f"辨識結果: '{prediction}' (耗時: {t_ocr:.3f} 秒)")

        # 驗證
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
                    time.sleep(5)
                    verify_attempts += 1
                    continue
                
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
            logger.error("無法完成驗證，跳過本張圖片")
            continue

        # 存檔與記錄 (存入測試所使用的圖片：若有反轉則存反轉後的，若無則存原圖)
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
        if is_correct:
            logger.info("驗證結果: [成功]")
            state["success"] += 1
            filename = f"{prediction}_{timestamp}.png"
            filepath = os.path.join(success_dir, filename)
            with open(filepath, "wb") as f:
                f.write(processed_bytes)
        else:
            logger.info("驗證結果: [失敗]")
            state["failure"] += 1
            filename = f"pred_{prediction}_{timestamp}.png"
            filepath = os.path.join(failure_dir, filename)
            with open(filepath, "wb") as f:
                f.write(processed_bytes)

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

        curr_acc = (state["success"] / state["total"]) * 100
        logger.info(f"當前準確度: {curr_acc:.2f}% (成功: {state['success']}, 失敗: {state['failure']})")
        
        # 存入 Checkpoint
        try:
            with open(checkpoint_file, "w", encoding="utf-8") as f:
                json.dump(state, f, ensure_ascii=False, indent=2)
        except Exception as e:
            logger.error(f"寫入進度存檔失敗: {e}")

        # 隨機延遲 (1.5 ~ 2.5 秒)
        delay = random.uniform(1.5, 2.5)
        logger.info(f"等待 {delay:.2f} 秒以防被 TWSE 封鎖...")
        time.sleep(delay)

    # 測試完畢移除 Checkpoint
    if os.path.exists(checkpoint_file):
        os.remove(checkpoint_file)
    
    logger.info("=" * 50)
    logger.info(f"【{run_id}】測試完成！正在產出分析報告...")
    generate_report(state, args.samples, run_id, report_file)

def generate_report(state, total_samples, run_id, report_file):
    total = state["total"]
    success = state["success"]
    failure = state["failure"]
    accuracy = (success / total) * 100 if total > 0 else 0.0
    
    ocr_times = state["latencies"]
    avg_ocr_time = sum(ocr_times) / len(ocr_times) if ocr_times else 0.0
    max_ocr_time = max(ocr_times) if ocr_times else 0.0
    min_ocr_time = min(ocr_times) if ocr_times else 0.0

    report_content = f"""# ddddocr 驗證碼辨識準確度分析報告 ({run_id})

本報告為測試驗證碼在設定模式 `【{run_id}】` 下的準確度分析結果。

## 📊 統計摘要

| 項目 | 數據 | 備註 |
| --- | --- | --- |
| **測試日期** | {datetime.now().strftime("%Y-%m-%d %H:%M:%S")} | - |
| **辨識引擎** | `ddddocr` ({'Beta 版模型' if 'beta' in run_id else '標準版模型'}) | - |
| **前處理類型** | {'色彩反轉 (ImageOps.invert)' if 'inverted' in run_id else '無前處理 (原始圖片)'} | - |
| **測試樣本總數** | {total} 張 | - |
| **辨識成功件數** | {success} 件 | 存入 `dataset/{run_id}/success/` |
| **辨識失敗件數** | {failure} 件 | 存入 `dataset/{run_id}/failure/` |
| **辨識準確度** | **{accuracy:.2f}%** | (成功件數 / 總數) * 100% |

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

    report_content += f"\n*(完整數據請參見本機 `dataset/{run_id}/` 目錄)*\n"

    with open(report_file, "w", encoding="utf-8") as f:
        f.write(report_content)
        
    logger.info("=" * 50)
    logger.info(f"分析報告已儲存至: {os.path.abspath(report_file)}")
    logger.info(f"【{run_id} 測試結果統計】")
    logger.info(f"總測試張數: {total}")
    logger.info(f"辨識成功: {success}")
    logger.info(f"辨識失敗: {failure}")
    logger.info(f"準確度: {accuracy:.2f}%")
    logger.info(f"平均辨識耗時: {avg_ocr_time:.3f} 秒")
    logger.info("=" * 50)

if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description="TWSE BSR Captcha ddddocr Beta/Standard Accuracy Analyzer")
    parser.add_argument("--samples", type=int, default=100, help="測試樣本數量 (預設: 100)")
    
    # 決定是否使用 Beta 模式的參數
    parser.add_argument("--beta", action="store_true", dest="beta", help="使用 Beta 版模型 (預設)")
    parser.add_argument("--no-beta", action="store_false", dest="beta", help="使用標準版模型 (非 Beta)")
    parser.set_defaults(beta=True)

    # 決定是否反轉圖片的參數
    parser.add_argument("--invert", action="store_true", dest="invert", help="啟用色彩反轉前處理")
    parser.add_argument("--no-invert", action="store_false", dest="invert", help="停用色彩反轉前處理 (預設)")
    parser.set_defaults(invert=False)
    
    args = parser.parse_args()
    run_analysis(args)
