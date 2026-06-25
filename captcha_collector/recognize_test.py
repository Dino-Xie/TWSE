"""
TWSE CAPTCHA 辨識方法比較測試
==============================
比較三種方法在已收集圖片上的辨識效果：

  方法 A：OpenCV 預處理 + Tesseract OCR  （傳統方法）
  方法 B：ddddocr 標準模型               （深度學習，開箱即用）
  方法 C：ddddocr beta 模型              （深度學習，強化版）

用法：
    python captcha_collector/recognize_test.py
"""

import os
import sys
import time
from pathlib import Path

# ─── 路徑設定 ───────────────────────────────
CAPTCHA_DIR = Path(__file__).parent / "captchas"


# ═══════════════════════════════════════════
#  方法 A：OpenCV + Tesseract
# ═══════════════════════════════════════════
def method_tesseract(img_path: Path) -> str:
    try:
        import cv2
        import numpy as np
        import pytesseract
        from PIL import Image

        img = cv2.imdecode(
            np.frombuffer(img_path.read_bytes(), dtype=np.uint8),
            cv2.IMREAD_COLOR
        )
        # 灰度化
        gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
        # 中值濾波去雜訊
        denoised = cv2.medianBlur(gray, 3)
        # OTSU 二值化
        _, binary = cv2.threshold(denoised, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
        # 深色背景→反轉
        binary = cv2.bitwise_not(binary)
        # 形態學去小雜點
        kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (2, 2))
        cleaned = cv2.morphologyEx(binary, cv2.MORPH_OPEN, kernel)
        # 放大 2x
        scaled = cv2.resize(cleaned, None, fx=2, fy=2, interpolation=cv2.INTER_CUBIC)

        pil_img = Image.fromarray(scaled)
        config = (
            "--psm 8 --oem 3 "
            "-c tessedit_char_whitelist=ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789"
        )
        text = pytesseract.image_to_string(pil_img, config=config)
        # 清理非英數字元
        import re
        return re.sub(r"[^A-Z0-9]", "", text.upper()).strip()
    except Exception as e:
        return f"[ERROR: {e}]"


# ═══════════════════════════════════════════
#  方法 B/C：ddddocr
# ═══════════════════════════════════════════
def method_ddddocr(img_path: Path, ocr_instance) -> str:
    try:
        img_bytes = img_path.read_bytes()
        result = ocr_instance.classification(img_bytes)
        return result.strip().upper()
    except Exception as e:
        return f"[ERROR: {e}]"


# ═══════════════════════════════════════════
#  主程式
# ═══════════════════════════════════════════
def main():
    print("\n" + "=" * 60)
    print("  TWSE CAPTCHA 辨識方法比較")
    print("=" * 60)

    # 取得所有圖片
    images = sorted(CAPTCHA_DIR.glob("*.png"))
    if not images:
        print(f"⚠️  找不到圖片，請先執行 collect.py")
        print(f"   目錄：{CAPTCHA_DIR}")
        sys.exit(1)

    print(f"📂 找到 {len(images)} 張圖片\n")

    # ── 初始化 ddddocr（只做一次）──────────────
    ddddocr_std = None
    ddddocr_beta = None
    try:
        import ddddocr
        print("✅ ddddocr 已安裝，載入模型...")
        ddddocr_std  = ddddocr.DdddOcr(show_ad=False)
        ddddocr_beta = ddddocr.DdddOcr(beta=True, show_ad=False)
        print("   標準模型：OK")
        print("   Beta 模型：OK\n")
    except ImportError:
        print("⚠️  ddddocr 未安裝，跳過方法 B/C")
        print("   安裝：pip install ddddocr\n")

    # ── 表格標題 ────────────────────────────
    print(f"{'檔名':<44} {'Tesseract':^12} {'ddddocr':^12} {'ddddocr-β':^12}")
    print("-" * 84)

    # ── 逐張測試 ────────────────────────────
    results = []
    for img_path in images:
        name = img_path.name

        # 方法 A
        t0 = time.time()
        res_a = method_tesseract(img_path)
        t_a = time.time() - t0

        # 方法 B
        res_b = "N/A"
        if ddddocr_std:
            t0 = time.time()
            res_b = method_ddddocr(img_path, ddddocr_std)
            t_b = time.time() - t0

        # 方法 C
        res_c = "N/A"
        if ddddocr_beta:
            t0 = time.time()
            res_c = method_ddddocr(img_path, ddddocr_beta)
            t_c = time.time() - t0

        print(f"{name:<44} {res_a:^12} {res_b:^12} {res_c:^12}")
        results.append((name, res_a, res_b, res_c))

    print("-" * 84)
    print(f"\n{'圖片':^10} → 人眼讀取後，請比對上方結果判斷哪種方法最準確\n")

    # ── 使用者互動標記 ────────────────────────
    print("=" * 60)
    print("  [可選] 手動標記正確答案，計算各方法準確率")
    print("  直接按 Enter 跳過標記")
    print("=" * 60)

    correct_a = correct_b = correct_c = 0
    labeled = 0

    for name, res_a, res_b, res_c in results:
        img_path = CAPTCHA_DIR / name
        # 顯示圖片路徑（可在終端機用 `open` 開啟）
        print(f"\n📷 {name}")
        print(f"   Tesseract={res_a}  ddddocr={res_b}  ddddocr-β={res_c}")
        if not sys.stdin.isatty():
            continue
        try:
            answer = input("   請輸入正確答案（跳過按 Enter）：").strip().upper()
        except EOFError:
            break
        if not answer:
            continue
        labeled += 1
        if res_a == answer:  correct_a += 1
        if res_b == answer:  correct_b += 1
        if res_c == answer:  correct_c += 1

    if labeled > 0:
        print("\n" + "=" * 60)
        print(f"  準確率（共標記 {labeled} 張）")
        print(f"  Tesseract  ：{correct_a}/{labeled} = {correct_a/labeled*100:.1f}%")
        if ddddocr_std:
            print(f"  ddddocr    ：{correct_b}/{labeled} = {correct_b/labeled*100:.1f}%")
            print(f"  ddddocr-β  ：{correct_c}/{labeled} = {correct_c/labeled*100:.1f}%")
        print("=" * 60)
    else:
        print("\n（未標記，跳過準確率計算）")


if __name__ == "__main__":
    main()
