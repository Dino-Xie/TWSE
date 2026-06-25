"""
TWSE CAPTCHA Gemini API 自動標記工具
=====================================
讀取 captchas/ 目錄下所有檔名為 captcha_*.png 的圖片，
傳送至 Gemini API 辨識出 5 碼英數字後，將檔名修改為 {GT}_*.png。

用法：
    export GEMINI_API_KEY="您的_GEMINI_API_KEY"
    python captcha_collector/auto_label_gemini.py
"""

import os
import re
import sys
import time
from pathlib import Path
from PIL import Image

try:
    from google import genai
    from google.genai.errors import APIError
except ImportError:
    print("❌ 找不到 google-genai 套件，請先執行: pip install google-genai")
    sys.exit(1)

# ─── 路徑設定 ───────────────────────────────
CAPTCHA_DIR = Path(__file__).parent / "captchas"


def clean_ocr_result(text: str) -> str:
    """清理 API 回傳值，只保留英文字母與數字，並轉大寫"""
    cleaned = re.sub(r"[^A-Za-z0-9]", "", text).strip().upper()
    return cleaned


def main():
    api_key = os.environ.get("GEMINI_API_KEY")
    if not api_key:
        print("❌ 錯誤：未設定 GEMINI_API_KEY 環境變數！")
        print("請先執行：export GEMINI_API_KEY=\"your_key_here\"")
        sys.exit(1)

    print("\n" + "=" * 60)
    print("  TWSE CAPTCHA Gemini API 自動標記工具")
    print("=" * 60)

    # 取得尚未標記的圖片 (檔名以 captcha_ 開頭)
    images = sorted(CAPTCHA_DIR.glob("captcha_*.png"))
    if not images:
        print(f"🎉 所有圖片均已完成標記，或目錄下沒有符合 captcha_*.png 的檔案。")
        print(f"   目錄位置：{CAPTCHA_DIR}")
        sys.exit(0)

    print(f"📂 找到 {len(images)} 張待標記的 CAPTCHA 圖片。")
    
    # 初始化 Gemini 客戶端
    client = genai.Client(api_key=api_key)
    model_name = "gemini-2.5-flash"
    
    free_tier = False
    success_count = 0
    fail_count = 0

    print("🚀 開始進行自動標記...\n")

    for i, img_path in enumerate(images, 1):
        filename = img_path.name
        print(f"[{i}/{len(images)}] 正在辨識 {filename} ... ", end="", flush=True)

        try:
            # 開啟圖片
            img = Image.open(img_path)
            
            prompt = (
                "Identify the 5-character CAPTCHA in this image. "
                "It consists of digits and uppercase letters. "
                "The image has a dark grey background and scattered white noise dots. "
                "Output ONLY the 5 characters in uppercase. Do not include any spaces, "
                "punctuation, or explanations."
            )

            # 呼叫 Gemini API (含 429 自動重試機制)
            response = None
            max_retries = 5
            for attempt in range(max_retries):
                try:
                    response = client.models.generate_content(
                        model=model_name,
                        contents=[img, prompt]
                    )
                    break  # 成功，跳出重試
                except APIError as e:
                    err_str = str(e)
                    if "429" in err_str or "RESOURCE_EXHAUSTED" in err_str:
                        if not free_tier:
                            free_tier = True
                            print(f"\n💡 偵測到您使用的是 Gemini 免費版金鑰 (限 5 RPM)，已自動將間隔調整為 13 秒。")
                        
                        # 預設等待 30 秒，或嘗試解析 API 回傳的建議秒數
                        wait_sec = 30
                        m = re.search(r"retry in ([\d\.]+)s", err_str)
                        if m:
                            wait_sec = int(float(m.group(1))) + 2
                        
                        print(f"⚠️ 觸發頻率限制 (429)，等待 {wait_sec} 秒後重新辨識本張圖 (第 {attempt+1}/{max_retries} 次重試)...", flush=True)
                        time.sleep(wait_sec)
                    else:
                        raise e

            if response is None:
                print(f"❌ 失敗！此張圖片已達到最大重試次數 {max_retries}，均因 429 失敗。")
                fail_count += 1
                continue

            # 解析與清理結果
            raw_text = response.text or ""
            gt_text = clean_ocr_result(raw_text)

            # 驗證字數是否為 5 碼
            if len(gt_text) == 5:
                # 組合新檔名，將 "captcha_" 替換為 "{GT}_"
                new_name = filename.replace("captcha_", f"{gt_text}_", 1)
                new_path = img_path.with_name(new_name)
                
                # 重新命名
                img_path.rename(new_path)
                print(f"✅ 成功！辨識為：{gt_text} -> 已重新命名為 {new_name}")
                success_count += 1
            else:
                print(f"⚠️ 失敗！Gemini 回傳字串不合規範: '{raw_text.strip()}' (清理後: '{gt_text}')")
                fail_count += 1

        except APIError as e:
            print(f"❌ API 錯誤: {e}")
            fail_count += 1
            time.sleep(5)
        except Exception as e:
            print(f"❌ 未知錯誤: {e}")
            fail_count += 1

        # 稍微延遲避免頻繁打 API (免費版用 13 秒，付費版用 1.5 秒)
        sleep_time = 13.0 if free_tier else 1.5
        time.sleep(sleep_time)

    print("\n" + "=" * 60)
    print("  標記工作完成！")
    print(f"  總計處理: {len(images)} 張")
    print(f"  成功標記: {success_count} 張")
    print(f"  辨識失敗: {fail_count} 張")
    print("=" * 60)


if __name__ == "__main__":
    main()
