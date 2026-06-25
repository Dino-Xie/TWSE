"""
TWSE 券商分點進出爬蟲核心
使用 requests.Session 維持 Cookie，OpenCV + pytesseract 識別 CAPTCHA
演算法參考：coldnew/twse-captcha-solver (MIT License)
"""
import re
import io
import base64
import logging
import requests
from bs4 import BeautifulSoup
from PIL import Image
import numpy as np

logger = logging.getLogger(__name__)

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


# 初始化 ddddocr (如果在環境中可用)
try:
    import ddddocr
    DDDD_OCR = ddddocr.DdddOcr(beta=True, show_ad=False)
    logger.info("本機 ddddocr (Beta 模型) 載入成功，將作為主要驗證碼辨識引擎")
except ImportError:
    DDDD_OCR = None
    logger.info("未偵測到 ddddocr，驗證碼辨識將使用預設的 Tesseract OCR")


def solve_captcha_ocr(image_bytes: bytes) -> str:
    """
    驗證碼識別：
      - 優先：使用本地 ddddocr 深度學習模型進行秒級識別。
      - 備援：使用 OpenCV 圖像預處理 + pytesseract OCR 識別。
    """
    # 1. 優先採用 ddddocr 本地模型
    if DDDD_OCR:
        try:
            res = DDDD_OCR.classification(image_bytes)
            cleaned = re.sub(r"[^A-Za-z0-9]", "", res).strip().upper()
            if len(cleaned) == 5:
                logger.info(f"ddddocr 辨識結果: {cleaned}")
                return cleaned
            else:
                logger.warning(f"ddddocr 辨識長度非 5 碼 ({cleaned})，嘗試降級採用 Tesseract")
        except Exception as e:
            logger.error(f"ddddocr 辨識過程發生異常: {e}，降級採用 Tesseract")

    # 2. Tesseract OCR 備援機制
    try:
        import cv2
        import pytesseract

        img_array = np.frombuffer(image_bytes, dtype=np.uint8)
        img = cv2.imdecode(img_array, cv2.IMREAD_COLOR)

        # Step 1: 灰度化
        gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)

        # Step 2: 中值濾波降噪（去除雜訊點）
        denoised = cv2.medianBlur(gray, 3)

        # Step 3: OTSU 二值化（自動計算最佳閾值）
        _, binary = cv2.threshold(
            denoised, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU
        )

        # 驗證碼背景為深色，文字為淺色 → 反轉
        binary = cv2.bitwise_not(binary)

        # Step 4: 形態學操作 - 去除小雜訊點
        kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (2, 2))
        cleaned = cv2.morphologyEx(binary, cv2.MORPH_OPEN, kernel)

        # 放大提高 OCR 準確率
        scaled = cv2.resize(cleaned, None, fx=2, fy=2, interpolation=cv2.INTER_CUBIC)

        # Step 5: Tesseract OCR
        pil_img = Image.fromarray(scaled)
        config = "--psm 8 --oem 3 -c tessedit_char_whitelist=ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789"
        text = pytesseract.image_to_string(pil_img, config=config)
        result = re.sub(r"[^A-Za-z0-9]", "", text).strip().upper()
        logger.info(f"Tesseract 辨識結果: {result}")
        return result
    except ImportError:
        logger.warning("cv2/pytesseract 未安裝，跳過備援 OCR")
        return ""
    except Exception as e:
        logger.error(f"Tesseract 辨識失敗: {e}")
        return ""


def get_captcha_image_b64(session: requests.Session, guid: str) -> str:
    """取得驗證碼圖片並轉 base64"""
    try:
        resp = session.get(
            f"{CAPTCHA_URL}?guid={guid}",
            headers=HEADERS,
            timeout=15
        )
        if resp.status_code == 200:
            b64 = base64.b64encode(resp.content).decode("utf-8")
            return f"data:image/png;base64,{b64}", resp.content
    except Exception as e:
        logger.error(f"取得驗證碼圖片失敗: {e}")
    return "", b""


class TWSEScraper:
    def __init__(self):
        self.session = requests.Session()
        self.session.headers.update(HEADERS)
        self._page_data = {}  # 快取 ViewState 等欄位

    def fetch_page(self, transaction_type: str = "normal"):
        """
        取得初始頁面，解析 __VIEWSTATE 等隱藏欄位與 CAPTCHA GUID。
        若 transaction_type 為 "block"，則模擬 ASP.NET PostBack 切換為鉅額交易模式，以取得對應的 ViewState 與 GUID。
        回傳: { captcha_b64, captcha_ocr, viewstate, ... }
        """
        try:
            resp = self.session.get(MENU_URL, timeout=15)
            resp.raise_for_status()
            soup = BeautifulSoup(resp.text, "lxml")

            # 1. 解析初始頁面隱藏欄位
            hidden = {}
            for field in ["__VIEWSTATE", "__VIEWSTATEGENERATOR", "__EVENTVALIDATION",
                          "__EVENTTARGET", "__EVENTARGUMENT", "__LASTFOCUS"]:
                el = soup.find("input", {"name": field})
                hidden[field] = el["value"] if el else ""

            # 2. 若為鉅額交易，模擬 RadioButton_Excd 觸發的 PostBack 狀態切換
            if transaction_type == "block":
                post_data = {
                    "__EVENTTARGET": "RadioButton_Excd",
                    "__EVENTARGUMENT": "",
                    "__LASTFOCUS": "",
                    "__VIEWSTATE": hidden.get("__VIEWSTATE", ""),
                    "__VIEWSTATEGENERATOR": hidden.get("__VIEWSTATEGENERATOR", ""),
                    "__EVENTVALIDATION": hidden.get("__EVENTVALIDATION", ""),
                    "RadioButton_Excd": "RadioButton_Excd",
                    "TextBox_Stkno": "",
                    "CaptchaControl1": ""
                }
                resp = self.session.post(
                    MENU_URL,
                    data=post_data,
                    headers={**HEADERS, "Content-Type": "application/x-www-form-urlencoded"},
                    timeout=15
                )
                resp.raise_for_status()
                soup = BeautifulSoup(resp.text, "lxml")

                # 重新解析切換狀態後的隱藏欄位
                hidden = {}
                for field in ["__VIEWSTATE", "__VIEWSTATEGENERATOR", "__EVENTVALIDATION",
                              "__EVENTTARGET", "__EVENTARGUMENT", "__LASTFOCUS"]:
                    el = soup.find("input", {"name": field})
                    hidden[field] = el["value"] if el else ""

            # 3. 解析 CAPTCHA 圖片 URL 取得 GUID
            img_tag = soup.find("img", src=lambda s: s and "CaptchaImage.aspx" in s)
            guid = ""
            if img_tag:
                src = img_tag.get("src", "")
                m = re.search(r"guid=([^&]+)", src)
                if m:
                    guid = m.group(1)

            # 4. 取得驗證碼圖片
            captcha_b64, captcha_bytes = "", b""
            if guid:
                captcha_b64, captcha_bytes = get_captcha_image_b64(self.session, guid)

            # OCR 自動識別
            ocr_guess = solve_captcha_ocr(captcha_bytes) if captcha_bytes else ""

            self._page_data = hidden
            self._page_data["guid"] = guid

            return {
                "success": True,
                "captcha_image": captcha_b64,
                "ocr_guess": ocr_guess,
                "guid": guid,
            }
        except Exception as e:
            logger.error(f"fetch_page 失敗: {e}")
            return {"success": False, "error": str(e)}

    def query(self, stock_id: str, captcha: str, transaction_type: str = "normal") -> dict:
        """
        提交查詢
        :param stock_id: 股票代碼，例如 "2330"
        :param captcha: 使用者填入或 OCR 識別的驗證碼
        :param transaction_type: "normal" (一般) 或 "block" (鉅額)
        """
        if not self._page_data:
            return {"success": False, "error": "請先呼叫 fetch_page()"}

        post_data = {
            "__EVENTTARGET": "",
            "__EVENTARGUMENT": "",
            "__LASTFOCUS": "",
            "__VIEWSTATE": self._page_data.get("__VIEWSTATE", ""),
            "__VIEWSTATEGENERATOR": self._page_data.get("__VIEWSTATEGENERATOR", ""),
            "__EVENTVALIDATION": self._page_data.get("__EVENTVALIDATION", ""),
            "CaptchaControl1": captcha.strip(),
            "btnOK": "查詢",
        }

        # 交易類型及欄位處理
        if transaction_type == "block":
            post_data["RadioButton_Excd"] = "RadioButton_Excd"
            # 鉅額交易在前端輸入框已消失，不可傳送 TextBox_Stkno，否則 ASP.NET 會拒絕並回傳空頁面
        else:
            post_data["TextBox_Stkno"] = stock_id.strip()
            post_data["RadioButton_Normal"] = "RadioButton_Normal"

        try:
            resp = self.session.post(
                MENU_URL,
                data=post_data,
                headers={**HEADERS, "Content-Type": "application/x-www-form-urlencoded", "Origin": "https://bsr.twse.com.tw"},
                timeout=30,
                allow_redirects=True
            )
            resp.raise_for_status()

            # 0. 優先判斷回傳是否為空白頁面（證交所無資料或無鉅額交易時的表現）
            soup_check = BeautifulSoup(resp.text, "lxml")
            if not resp.text.strip() or (soup_check.body and not soup_check.body.get_text(strip=True)):
                return {"success": False, "error": f"查無 {stock_id} 的明細資料（今日可能無交易或無此交易類型資料）"}

            # 1. 優先判斷是否為明確的「查無資料」
            if "查無資料" in resp.text:
                return {"success": False, "error": f"查無 {stock_id} 的資料（可能非交易日、今日無交易或代碼錯誤）"}

            # 2. 判斷是否為明確的驗證碼錯誤
            if "驗證碼錯誤" in resp.text:
                return {"success": False, "error": "驗證碼錯誤，請重試"}

            # 3. 正常成功時，網頁會含 JavaScript 跳轉至 bsContent.aspx?... 或 bsExcdContent.aspx?...
            target_match = None
            for page in ["bsExcdContent.aspx", "bsContent.aspx"]:
                if page in resp.text:
                    m = re.search(rf"['\"]({page}\?[^'\"]+)['\"]", resp.text)
                    if m:
                        target_match = m.group(1)
                        break

            if target_match:
                content_url = BASE_URL + target_match
                # 真正獲取資料表格的頁面
                resp = self.session.get(content_url, headers={**HEADERS, "Origin": "https://bsr.twse.com.tw"}, timeout=30)
                resp.raise_for_status()
            elif "CaptchaImage" in resp.text and "TableStyle" not in resp.text and "BSBig_Label_Stkno" not in resp.text:
                # 無跳轉字樣且無資料表格，表示停留在輸入頁（驗證碼錯誤）
                return {"success": False, "error": "驗證碼錯誤，請重試"}

            return self._parse_result(resp.text, stock_id)
        except Exception as e:
            logger.error(f"query 失敗: {e}")
            return {"success": False, "error": str(e)}

    def query_with_auto_retry(self, stock_id: str, transaction_type: str) -> dict:
        """在後端自動進行 fetch_page、OCR 辨識與查詢，若遇驗證碼錯誤則自動重試，最多 10 次"""
        import time
        max_attempts = 10
        for attempt in range(1, max_attempts + 1):
            logger.info(f"後端自動查詢 {stock_id} ({transaction_type}) - 嘗試第 {attempt} 次...")
            # 1. 獲取頁面與驗證碼
            fetch_res = self.fetch_page(transaction_type=transaction_type)
            if not fetch_res["success"]:
                logger.warning(f"後端 fetch_page 失敗，500ms 後重試...")
                time.sleep(0.5)
                continue
                
            ocr_code = fetch_res.get("ocr_guess", "")
            if not ocr_code:
                logger.warning("後端辨識出的驗證碼為空，500ms 後重試...")
                time.sleep(0.5)
                continue
                
            # 2. 送出查詢
            query_res = self.query(stock_id, ocr_code, transaction_type=transaction_type)
            if query_res["success"]:
                return query_res
            else:
                err_msg = query_res.get("error", "")
                # 如果是「查無資料」或「無明細資料」，代表該股票此交易類型確實無交易，這是成功結果，回傳空清單
                if "查無" in err_msg or "無明細資料" in err_msg or "無交易數據" in err_msg:
                    logger.info(f"後端確認 {stock_id} ({transaction_type}) 確實無明細資料")
                    return {
                        "success": True,
                        "stock_id": stock_id,
                        "data": [],
                        "total_rows": 0,
                        "date": query_res.get("date", ""),
                        "title": query_res.get("title", "")
                    }
                
                # 如果是驗證碼錯誤，則進行重試
                logger.warning(f"後端查詢失敗: {err_msg}，準備進行第 {attempt+1} 次重試...")
                time.sleep(0.5)
                
        return {"success": False, "error": f"後端辨識並重試 {max_attempts} 次均失敗"}

    def query_combined(self, stock_id: str) -> dict:
        """同時查詢一般交易與鉅額交易，並將其合併"""
        # 1. 查詢一般交易
        normal_res = self.query_with_auto_retry(stock_id, "normal")
        if not normal_res["success"]:
            return normal_res
            
        # 2. 獲取日期並查詢 TWSE 官方鉅額交易清單
        date_str = normal_res.get("date", "")
        has_block_trade = False
        block_stocks = []
        if date_str:
            # 轉換為 YYYYMMDD 格式
            digits = re.findall(r"\d+", date_str)
            if len(digits) >= 3:
                y, m, d = int(digits[0]), int(digits[1]), int(digits[2])
                if y < 1000:  # 民國紀年
                    y += 1911
                formatted_date = f"{y:04d}{m:02d}{d:02d}"
                
                try:
                    # 查詢今日是否有鉅額交易
                    bfiauu_url = f"https://www.twse.com.tw/rwd/zh/block/BFIAUU?date={formatted_date}&response=json"
                    logger.info(f"查詢官網 {formatted_date} 鉅額交易清單: {bfiauu_url}")
                    resp = self.session.get(bfiauu_url, headers=HEADERS, timeout=15)
                    if resp.status_code == 200:
                        bfiauu_data = resp.json()
                        if bfiauu_data.get("stat") == "OK" and "data" in bfiauu_data:
                            block_stocks = [r[0].strip() for r in bfiauu_data["data"] if len(r) > 0]
                            logger.info(f"當日有鉅額交易的股票: {block_stocks}")
                            if stock_id.strip() in block_stocks:
                                has_block_trade = True
                except Exception as e:
                    logger.error(f"查詢官網鉅額交易清單失敗: {e}")
                    # 若失敗，預設為 True 以進行嘗試，確保安全
                    has_block_trade = True
        else:
            # 若無日期，預設嘗試
            has_block_trade = True

        # 3. 查詢鉅額交易
        block_data = []
        if has_block_trade:
            block_res = self.query_with_auto_retry(stock_id, "block")
            if block_res["success"]:
                block_data = block_res.get("data", [])
            else:
                logger.warning(f"鉅額交易抓取失敗: {block_res.get('error')}，此部分將不合併")
        else:
            logger.info(f"官網清單顯示今日 {stock_id} 無鉅額交易，跳過 BSR 鉅額查詢")
            
        # 4. 合併資料並標註交易類型且調整欄位順序
        combined_data = []
        for item in normal_res.get("data", []):
            new_item = {
                "序": item.get("序", ""),
                "交易類型": "一般",
                "證券商": item.get("證券商", ""),
                "成交單價": item.get("成交單價", ""),
                "買進股數": item.get("買進股數", ""),
                "賣出股數": item.get("賣出股數", ""),
                "買賣超股數": item.get("買賣超股數", "")
            }
            combined_data.append(new_item)
            
        for item in block_data:
            new_item = {
                "序": item.get("序", ""),
                "交易類型": "鉅額",
                "證券商": item.get("證券商", ""),
                "成交單價": item.get("成交單價", ""),
                "買進股數": item.get("買進股數", ""),
                "賣出股數": item.get("賣出股數", ""),
                "買賣超股數": item.get("買賣超股數", "")
            }
            combined_data.append(new_item)
            
        # 5. 回傳合併結果
        return {
            "success": True,
            "stock_id": stock_id,
            "date": normal_res.get("date") or (block_res.get("date") if has_block_trade and block_res else "") or "",
            "title": normal_res.get("title") or (block_res.get("title") if has_block_trade and block_res else "") or "",
            "data": combined_data,
            "total_rows": len(combined_data),
        }

    def _parse_result(self, html: str, stock_id: str) -> dict:
        """解析查詢結果 HTML，提取券商分點進出表格"""
        soup = BeautifulSoup(html, "lxml")

        # 確認是否查詢成功
        if "查無資料" in html or not html.strip() or (soup.body and not soup.body.get_text(strip=True)):
            return {"success": False, "error": f"查無 {stock_id} 的資料（今日可能無交易或無此交易類型資料）"}

        if "驗證碼" in html and "TableStyle" not in html and "BSBig_Label_Stkno" not in html:
            return {"success": False, "error": "驗證碼錯誤，請重試"}

        is_block_page = "BSBig_Label_Stkno" in html or "bsExcdContent" in html

        title_info = {}

        # 嘗試解析股票名稱與代號作為標題
        if is_block_page:
            # 鉅額交易：尋找對應 stock_id 的外層表格中的股票代號 span
            for tbl in soup.find_all("table", bgcolor="#9c9c9c"):
                stk_span = tbl.find("span", id=lambda x: x and x.endswith("BSBig_Label_Stkno"))
                if stk_span:
                    stk_text = stk_span.get_text(strip=True)
                    if stock_id.strip() in stk_text:
                        title_info["title"] = stk_text
                        break
        else:
            # 一般交易：尋找「股票代號」單格的下一個單格
            stk_label = soup.find(string=lambda t: t and '股票代號' in t)
            if stk_label:
                td_label = stk_label.find_parent('td')
                if td_label:
                    next_td = td_label.find_next_sibling('td')
                    if next_td:
                        title_info["title"] = next_td.get_text(strip=True).replace('\xa0', ' ')

        # 備援：若上述解析失敗，使用原有的 td class="title" 或 h3/h2
        if not title_info.get("title"):
            title_el = soup.find("td", {"class": "title"}) or soup.find("h3") or soup.find("h2")
            if title_el:
                title_info["title"] = title_el.get_text(strip=True)

        raw_rows = []
        broker_map = {} # 用以儲存 code -> full_name

        is_block_page = "BSBig_Label_Stkno" in html or "bsExcdContent" in html

        if is_block_page:
            # 鉅額交易全市場報表 parsing 邏輯
            for tbl in soup.find_all("table", bgcolor="#9c9c9c"):
                # 檢查個股代碼
                stk_span = tbl.find("span", id=lambda x: x and x.endswith("BSBig_Label_Stkno"))
                if not stk_span:
                    continue
                stk_text = stk_span.get_text(strip=True)
                m_stk = re.search(r"\d+", stk_text)
                if not m_stk:
                    continue
                stk_code = m_stk.group(0)
                if stk_code != stock_id.strip():
                    continue

                # 找到對應個股的鉅額分點交易明細表格
                detail_table = None
                for inner_tbl in tbl.find_all("table"):
                    header_cells = inner_tbl.find_all(["th", "td"])
                    header_texts = [re.sub(r"\s+", "", c.get_text(strip=True)) for c in header_cells]
                    if any(h in ["序", "序號"] for h in header_texts) and any("證券商" in h for h in header_texts):
                        detail_table = inner_tbl
                        break

                if detail_table:
                    rows = detail_table.find_all("tr")
                    if len(rows) < 2:
                        continue

                    # 動態定位欄位索引
                    header_cells = rows[0].find_all(["th", "td"], recursive=False)
                    header_texts = [re.sub(r"\s+", "", c.get_text(strip=True)) for c in header_cells]

                    seq_idx = -1
                    broker_idx = -1
                    price_idx = -1
                    buy_qty_idx = -1
                    sell_qty_idx = -1

                    for idx, text in enumerate(header_texts):
                        if text in ["序", "序號"]:
                            seq_idx = idx
                        elif "證券商" in text or "券商" in text:
                            broker_idx = idx
                        elif "單價" in text or "價格" in text:
                            price_idx = idx
                        elif "買進" in text:
                            buy_qty_idx = idx
                        elif "賣出" in text:
                            sell_qty_idx = idx

                    if seq_idx == -1 or broker_idx == -1 or price_idx == -1 or buy_qty_idx == -1 or sell_qty_idx == -1:
                        continue

                    for row in rows[1:]:
                        cells = row.find_all(["td", "th"], recursive=False)
                        if len(cells) != len(header_texts):
                            continue

                        row_values = [cell.get_text(strip=True).strip() for cell in cells]
                        if not any(row_values):
                            continue

                        seq = row_values[seq_idx]
                        broker = row_values[broker_idx]
                        price = row_values[price_idx]
                        buy_qty_str = row_values[buy_qty_idx]
                        sell_qty_str = row_values[sell_qty_idx]

                        buy_qty_clean = buy_qty_str.replace(",", "")
                        sell_qty_clean = sell_qty_str.replace(",", "")
                        price_clean = price.replace(",", "")

                        broker_cleaned = re.sub(r"\s+", " ", broker).strip()
                        if len(broker_cleaned) > 4:
                            code = broker_cleaned[:4]
                            broker_map[code] = broker_cleaned

                        raw_rows.append({
                            "序": seq,
                            "證券商": broker_cleaned,
                            "成交單價": price_clean,
                            "買進股數": buy_qty_clean,
                            "賣出股數": sell_qty_clean
                        })
        else:
            # 一般交易解析邏輯
            tables = soup.find_all("table")
            if not tables:
                return {"success": False, "error": f"查無 {stock_id} 的明細資料，或該時段無交易數據"}

            for table in tables:
                rows = table.find_all("tr", recursive=False)
                if not rows:
                    continue

                # 檢查表頭
                header_cells = rows[0].find_all(["th", "td"], recursive=False)
                header_texts = [re.sub(r'\s+', '', c.get_text(strip=True)) for c in header_cells]

                # 動態定位欄位索引
                seq_idx = -1
                stock_id_idx = -1
                stock_name_idx = -1
                broker_idx = -1
                price_idx = -1
                buy_qty_idx = -1
                sell_qty_idx = -1

                for idx, text in enumerate(header_texts):
                    if text in ["序", "序號"]:
                        seq_idx = idx
                    elif "代號" in text or "代碼" in text:
                        stock_id_idx = idx
                    elif "名稱" in text:
                        stock_name_idx = idx
                    elif "證券商" in text or "券商" in text:
                        broker_idx = idx
                    elif "單價" in text or "價格" in text:
                        price_idx = idx
                    elif "買進" in text:
                        buy_qty_idx = idx
                    elif "賣出" in text:
                        sell_qty_idx = idx

                # 驗證必要欄位是否都存在
                if seq_idx == -1 or broker_idx == -1 or price_idx == -1 or buy_qty_idx == -1 or sell_qty_idx == -1:
                    continue

                # 這是一個資料表格，解析資料列
                for row in rows[1:]:
                    cells = row.find_all(["td", "th"], recursive=False)
                    if len(cells) != len(header_texts):
                        continue

                    row_values = [cell.get_text(strip=True).strip() for cell in cells]
                    # 如果整行都是空的，跳過
                    if not any(row_values):
                        continue

                    # 如果有證券代號欄位（一般交易合併表），且與當前查詢的 stock_id 不符，則過濾掉
                    if stock_id_idx != -1 and stock_id:
                        row_stock_id = row_values[stock_id_idx].strip()
                        if row_stock_id != stock_id.strip():
                            continue

                    seq = row_values[seq_idx]
                    broker = row_values[broker_idx]
                    price = row_values[price_idx]
                    buy_qty_str = row_values[buy_qty_idx]
                    sell_qty_str = row_values[sell_qty_idx]

                    buy_qty_clean = buy_qty_str.replace(",", "")
                    sell_qty_clean = sell_qty_str.replace(",", "")
                    price_clean = price.replace(",", "")

                    # 建立 broker_map
                    broker_cleaned = re.sub(r'\s+', ' ', broker).strip()
                    if len(broker_cleaned) > 4:
                        code = broker_cleaned[:4]
                        broker_map[code] = broker_cleaned

                    raw_rows.append({
                        "序": seq,
                        "證券商": broker_cleaned,
                        "成交單價": price_clean,
                        "買進股數": buy_qty_clean,
                        "賣出股數": sell_qty_clean
                    })

        if not raw_rows:
            return {"success": False, "error": f"查無 {stock_id} 的明細資料，或該頁面結構不符合預期"}

        # 建立不區分大小寫的對照表
        broker_map_lower = {k.lower(): v for k, v in broker_map.items()}

        # 第二階段：補全券商名稱，並計算買賣超
        all_data = []
        for item in raw_rows:
            broker = item["證券商"]
            if len(broker) == 4:
                code_lower = broker.lower()
                if code_lower in broker_map_lower:
                    item["證券商"] = broker_map_lower[code_lower]

            # 轉換為數值進行買賣超計算
            try:
                buy_val = int(item["買進股數"]) if item["買進股數"] else 0
            except ValueError:
                buy_val = 0
            try:
                sell_val = int(item["賣出股數"]) if item["賣出股數"] else 0
            except ValueError:
                sell_val = 0

            net_val = buy_val - sell_val
            item["買賣超股數"] = str(net_val)
            all_data.append(item)

        # 嘗試取得日期資訊
        date_text = ""
        for text in soup.stripped_strings:
            if re.search(r"\d{3}/\d{2}/\d{2}|\d{4}/\d{2}/\d{2}", text):
                date_text = text
                break

        return {
            "success": True,
            "stock_id": stock_id,
            "date": date_text,
            "title": title_info.get("title", ""),
            "data": all_data,
            "total_rows": len(all_data),
        }


