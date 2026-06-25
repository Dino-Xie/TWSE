"""
TWSE CAPTCHA 本地自動標記工具
==============================
用途：使用本機安裝的 ddddocr 深度學習模型，自動辨識 captchas/ 目錄下的
     captcha_*.png 圖片，並將其重命名為 {GT}_*.png。

優勢：
  - 完全本機執行，不使用任何外部網路 API。
  - 速度極快（每秒可處理數十張）。
  - 自動篩選 5 碼英數字結果，確保標記品質。
"""

import os
import sys
import re
from pathlib import Path

# ─── 路徑設定 ───────────────────────────────
CAPTCHA_DIR = Path(__file__).parent / "captchas"

def main():
    print("=" * 60)
    print("  TWSE CAPTCHA ddddocr 本地自動標記工具")
    print("=" * 60)

    # 確保 ddddocr 可以匯入
    try:
        import ddddocr
    except ImportError:
        print("❌ 找不到 ddddocr 套件。請確認是否在正確的環境中執行，或安裝：")
        print("   pip install ddddocr")
        sys.exit(1)

    if not CAPTCHA_DIR.exists():
        print(f"❌ 錯誤：找不到圖片目錄 {CAPTCHA_DIR}")
        sys.exit(1)

    # 取得所有未標記的圖片 (檔名開頭為 captcha_)
    images = sorted(CAPTCHA_DIR.glob("captcha_*.png"))
    total_files = len(images)

    if total_files == 0:
        print("🎉 所有圖片皆已完成標記，或找不到未標記的 captcha_*.png 圖片！")
        return

    print(f"📂 找到 {total_files} 張未標記的圖片，載入 ddddocr 模型中...")

    try:
        # 使用 Beta 模型 (一般而言對驗證碼辨識率更好)
        ocr = ddddocr.DdddOcr(beta=True, show_ad=False)
        print("✅ ddddocr Beta 模型載入成功！開始自動標記...\n")
    except Exception as e:
        print(f"❌ 載入模型失敗: {e}")
        sys.exit(1)

    success_count = 0
    skip_count = 0

    for i, img_path in enumerate(images, 1):
        try:
            img_bytes = img_path.read_bytes()
            res = ocr.classification(img_bytes)
            # 清理非英數字並轉大寫
            cleaned = re.sub(r"[^A-Za-z0-9]", "", res).strip().upper()

            # TWSE CAPTCHA 固定為 5 碼
            if len(cleaned) == 5:
                new_name = f"{cleaned}_{img_path.name.replace('captcha_', '')}"
                new_path = img_path.parent / new_name
                img_path.rename(new_path)
                success_count += 1
            else:
                skip_count += 1
                # 偶爾印出失敗原因，不洗板
                if skip_count <= 10 or skip_count % 100 == 0:
                    print(f"⚠️  辨識結果非 5 碼（結果為 {cleaned}），跳過：{img_path.name}")

            if i % 100 == 0 or i == total_files:
                print(f"⏳ 進度: {i}/{total_files} | 已標記 {success_count} 張 | 跳過 {skip_count} 張")

        except Exception as e:
            print(f"❌ 處理 {img_path.name} 失敗: {e}")

    print("\n" + "=" * 60)
    print("🎉 自動標記作業完成！")
    print(f"   總共辨識並重命名：{success_count} 張")
    print(f"   因長度非 5 碼跳過 ：{skip_count} 張")
    print("=" * 60)

if __name__ == "__main__":
    main()
