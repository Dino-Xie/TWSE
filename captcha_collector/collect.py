"""
TWSE CAPTCHA 大量收集器
=======================
用途：抓取 bsr.twse.com.tw 的 CAPTCHA 圖片，供後續 OCR 模型訓練

防爬機制設計：
  1. 每次請求隨機延遲 3~12 秒
  2. 隨機 User-Agent 輪換
  3. 每 N 張圖片重建 Session（輪換 Cookie）
  4. 指數退避 (Exponential Backoff)：遭遇錯誤時自動等更久
  5. 記錄進度檔案，中斷後可續抓
  6. 每小時最多抓取上限，避免過載
"""

import os
import re
import time
import random
import logging
import hashlib
import json
from datetime import datetime
from pathlib import Path

import requests

# ─────────── 設定區 ───────────
BASE_URL       = "https://bsr.twse.com.tw/bshtm/"
MENU_URL       = BASE_URL + "bsMenu.aspx"
CAPTCHA_URL    = BASE_URL + "CaptchaImage.aspx"

OUTPUT_DIR     = Path(__file__).parent / "captchas"
PROGRESS_FILE  = Path(__file__).parent / "progress.json"
LOG_FILE       = Path(__file__).parent / "collector.log"

# ── 節流參數 ──
MIN_DELAY      = 1.5    # 最小等待秒數
MAX_DELAY      = 6.0    # 最大等待秒數
SESSION_RESET_EVERY = 20     # 每 N 張重建 Session
HOURLY_LIMIT   = 0           # 每小時最多抓幾張限制（0 代表無限制）
MAX_RETRIES    = 5           # 單次請求最多重試次數
BACKOFF_BASE   = 2.0         # 退避指數底數

# ── User-Agent 池 ──
USER_AGENTS = [
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.4 Safari/605.1.15",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:125.0) Gecko/20100101 Firefox/125.0",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36",
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/123.0.0.0 Safari/537.36",
]
# ────────────────────────────────

# ── ddddocr 本地自動辨識初始化 ──
try:
    import ddddocr
    OCR_INSTANCE = ddddocr.DdddOcr(beta=True, show_ad=False)
except ImportError:
    OCR_INSTANCE = None



def setup_logging():
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(message)s",
        handlers=[
            logging.FileHandler(LOG_FILE, encoding="utf-8"),
            logging.StreamHandler(),
        ],
    )
    return logging.getLogger("captcha_collector")


def load_progress() -> dict:
    """載入進度紀錄"""
    if PROGRESS_FILE.exists():
        with open(PROGRESS_FILE, "r") as f:
            return json.load(f)
    return {"total": 0, "hashes": [], "hour_count": 0, "hour_start": time.time()}


def save_progress(p: dict):
    with open(PROGRESS_FILE, "w") as f:
        json.dump(p, f, indent=2)


def make_session(ua: str = None) -> requests.Session:
    """建立一個新 Session，設定 Headers"""
    ua = ua or random.choice(USER_AGENTS)
    s = requests.Session()
    s.headers.update({
        "User-Agent": ua,
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/webp,*/*;q=0.8",
        "Accept-Language": "zh-TW,zh;q=0.9,en-US;q=0.8",
        "Accept-Encoding": "gzip, deflate, br",
        "DNT": "1",
        "Connection": "keep-alive",
        "Upgrade-Insecure-Requests": "1",
    })
    return s


def warm_up_session(session: requests.Session, logger) -> str:
    """
    預熱：先 GET 主頁取得 Cookie 與 CAPTCHA GUID
    回傳 GUID；失敗回傳空字串
    """
    try:
        resp = session.get(MENU_URL, timeout=20)
        resp.raise_for_status()

        # 從 HTML 找 CaptchaImage.aspx?guid=...
        m = re.search(r"CaptchaImage\.aspx\?guid=([a-zA-Z0-9\-]+)", resp.text)
        if m:
            return m.group(1)
        logger.warning("找不到 CAPTCHA GUID，HTML 前 500 字：\n" + resp.text[:500])
    except Exception as e:
        logger.error(f"預熱 Session 失敗：{e}")
    return ""


def fetch_captcha(session: requests.Session, guid: str, logger) -> bytes:
    """
    下載 CAPTCHA 圖片
    回傳：圖片二進制；失敗回傳 b""
    """
    url = f"{CAPTCHA_URL}?guid={guid}"
    for attempt in range(1, MAX_RETRIES + 1):
        try:
            resp = session.get(url, timeout=20, stream=True)
            if resp.status_code == 200 and resp.headers.get("Content-Type", "").startswith("image"):
                return resp.content
            elif resp.status_code == 429:
                wait = BACKOFF_BASE ** attempt * 10
                logger.warning(f"429 Too Many Requests，等待 {wait:.1f}s 後重試...")
                time.sleep(wait)
            elif resp.status_code in (503, 502, 504):
                wait = BACKOFF_BASE ** attempt * 5
                logger.warning(f"HTTP {resp.status_code}，等待 {wait:.1f}s 後重試...")
                time.sleep(wait)
            else:
                logger.warning(f"HTTP {resp.status_code}，非預期狀態")
                break
        except requests.exceptions.Timeout:
            wait = BACKOFF_BASE ** attempt * 3
            logger.warning(f"請求逾時（第 {attempt} 次），等待 {wait:.1f}s")
            time.sleep(wait)
        except requests.exceptions.ConnectionError as e:
            wait = BACKOFF_BASE ** attempt * 5
            logger.warning(f"連線錯誤：{e}，等待 {wait:.1f}s")
            time.sleep(wait)
    return b""


def save_image(data: bytes, output_dir: Path, existing_hashes: list, logger, ocr=None) -> str:
    """
    儲存圖片，使用 MD5 hash 去重。
    若傳入 ocr 且辨識成功（5碼），則以辨識結果重命名檔名，否則以 captcha_ 前綴儲存。
    回傳：儲存的檔名；重複或失敗回傳空字串
    """
    md5 = hashlib.md5(data).hexdigest()
    if md5 in existing_hashes:
        logger.debug(f"重複圖片跳過：{md5[:8]}")
        return ""

    prefix = "captcha"
    if ocr:
        try:
            res = ocr.classification(data)
            cleaned = re.sub(r"[^A-Za-z0-9]", "", res).strip().upper()
            if len(cleaned) == 5:
                prefix = cleaned
            else:
                logger.warning(f"ddddocr 辨識長度非 5 碼 ({cleaned})，將以未標記格式儲存")
        except Exception as e:
            logger.error(f"ddddocr 辨識失敗: {e}")

    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
    filename = output_dir / f"{prefix}_{timestamp}_{md5[:8]}.png"
    with open(filename, "wb") as f:
        f.write(data)
    existing_hashes.append(md5)
    return filename.name


def human_delay(extra_factor: float = 1.0):
    """
    模擬人類瀏覽行為的隨機延遲
    偶爾插入較長停頓（模擬看頁面、喝咖啡等）
    """
    base = random.uniform(MIN_DELAY, MAX_DELAY) * extra_factor

    # 5% 機率插入長停頓（15~40秒）
    if random.random() < 0.05:
        extra = random.uniform(15, 40)
        base += extra

    # 1% 機率插入超長停頓（60~120秒，模擬使用者離開）
    if random.random() < 0.01:
        extra = random.uniform(60, 120)
        base += extra

    time.sleep(base)
    return base


def check_hourly_limit(progress: dict, logger) -> bool:
    """
    每小時限制檢查
    若超過上限，睡到下一個小時再繼續
    若限制 <= 0 則代表不設上限
    """
    if HOURLY_LIMIT <= 0:
        return True

    now = time.time()
    elapsed = now - progress["hour_start"]

    if elapsed >= 3600:
        # 新的一小時，重置計數
        progress["hour_count"] = 0
        progress["hour_start"] = now
        return True

    if progress["hour_count"] >= HOURLY_LIMIT:
        remaining = 3600 - elapsed
        logger.info(f"⏸ 每小時上限 {HOURLY_LIMIT} 張已達到，等待 {remaining/60:.1f} 分鐘後繼續...")
        time.sleep(remaining + random.uniform(10, 30))
        progress["hour_count"] = 0
        progress["hour_start"] = time.time()
    return True


def collect(target: int = 1000):
    """
    主收集函式
    :param target: 目標收集張數
    """
    logger = setup_logging()
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

    progress = load_progress()
    collected = progress["total"]
    existing_hashes = progress.get("hashes", [])

    logger.info("=" * 55)
    logger.info(f"  TWSE CAPTCHA 收集器啟動")
    logger.info(f"  目標：{target} 張 | 已有：{collected} 張")
    limit_str = "無限制" if HOURLY_LIMIT <= 0 else f"{HOURLY_LIMIT} 張"
    logger.info(f"  延遲：{MIN_DELAY}~{MAX_DELAY}s | 每小時上限：{limit_str}")
    logger.info("=" * 55)

    session = make_session()
    session_count = 0  # 當前 session 已抓幾張

    while collected < target:
        # ── 每小時限制 ──
        check_hourly_limit(progress, logger)

        # ── Session 輪換 ──
        if session_count >= SESSION_RESET_EVERY:
            wait = random.uniform(8, 20)
            logger.info(f"🔄 Session 輪換，等待 {wait:.1f}s...")
            time.sleep(wait)
            session = make_session()  # 新 UA + 新 Cookie
            session_count = 0

        # ── 預熱：取得 GUID ──
        logger.info(f"[{collected+1}/{target}] 取得頁面...")
        guid = warm_up_session(session, logger)

        if not guid:
            wait = random.uniform(10, 25)
            logger.warning(f"取得 GUID 失敗，等待 {wait:.1f}s 後重試")
            time.sleep(wait)
            # 失敗太多次就重建 Session
            session = make_session()
            session_count = 0
            continue

        # ── 隨機等待（模擬使用者看頁面）──
        read_delay = random.uniform(1.5, 4.0)
        time.sleep(read_delay)

        # ── 下載 CAPTCHA ──
        img_data = fetch_captcha(session, guid, logger)
        if not img_data:
            logger.warning("圖片下載失敗，重試")
            session = make_session()
            session_count = 0
            continue

        # ── 儲存（去重）──
        fname = save_image(img_data, OUTPUT_DIR, existing_hashes, logger, ocr=OCR_INSTANCE)
        if fname:
            collected += 1
            session_count += 1
            progress["total"] = collected
            progress["hashes"] = existing_hashes[-5000:]  # 只保留最近 5000 筆 hash
            progress["hour_count"] = progress.get("hour_count", 0) + 1
            save_progress(progress)
            logger.info(f"✅ [{collected}/{target}] 已儲存：{fname}")
        else:
            logger.info("⚠️  重複圖片，跳過")

        # ── 人類延遲 ──
        actual_wait = human_delay()
        logger.debug(f"   等待 {actual_wait:.1f}s")

    logger.info("=" * 55)
    logger.info(f"🎉 收集完成！共 {collected} 張，存於 {OUTPUT_DIR}")
    logger.info("=" * 55)


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description="TWSE CAPTCHA 圖片收集器")
    parser.add_argument(
        "-n", "--count",
        type=int, default=500,
        help="目標收集張數（預設 500）"
    )
    parser.add_argument(
        "-l", "--limit",
        type=int, default=0,
        help="每小時最多抓幾張限制（預設 0 代表無限制）"
    )
    parser.add_argument(
        "--min-delay",
        type=float, default=1.5,
        help="最小等待秒數（預設 1.5）"
    )
    parser.add_argument(
        "--max-delay",
        type=float, default=6.0,
        help="最大等待秒數（預設 6.0）"
    )
    args = parser.parse_args()

    # 更新全域參數設定
    HOURLY_LIMIT = args.limit
    MIN_DELAY = args.min_delay
    MAX_DELAY = args.max_delay

    collect(target=args.count)
