"""
Flask 後端 API 伺服器
提供 TWSE 券商分點進出查詢的 REST API
"""
import logging
from flask import Flask, jsonify, request
from flask_cors import CORS
from scraper import TWSEScraper

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s"
)

app = Flask(__name__, static_folder=".", static_url_path="")
CORS(app)

# 全域 Scraper 實例（維持 session）
scraper = TWSEScraper()


@app.route("/", methods=["GET"])
def index():
    """首頁：回傳前端介面"""
    return app.send_static_file("index.html")


@app.route("/api/health", methods=["GET"])
def health():
    return jsonify({"status": "ok", "message": "TWSE 券商分點查詢服務運行中"})


@app.route("/api/captcha", methods=["GET"])
def get_captcha():
    """
    取得新的驗證碼圖片（同時嘗試 OCR 自動識別）
    回傳:
      - captcha_image: base64 圖片 data URL
      - ocr_guess: OCR 猜測結果（可能為空）
    """
    tx_type = request.args.get("transaction_type", "normal")
    result = scraper.fetch_page(transaction_type=tx_type)
    if result["success"]:
        return jsonify({
            "success": True,
            "captcha_image": result["captcha_image"],
            "ocr_guess": result.get("ocr_guess", ""),
        })
    return jsonify({"success": False, "error": result.get("error", "未知錯誤")}), 500


@app.route("/api/query", methods=["POST"])
def query():
    """
    提交查詢
    Body (JSON):
      - stock_id: 股票代碼（必填）
    """
    body = request.get_json(silent=True) or {}
    stock_id = body.get("stock_id", "").strip()

    if not stock_id:
        return jsonify({"success": False, "error": "請輸入股票代碼"}), 400

    result = scraper.query_combined(stock_id)
    if result["success"]:
        return jsonify(result)
    return jsonify(result), 422


if __name__ == "__main__":
    print("=" * 50)
    print("  TWSE 券商分點進出查詢服務")
    print("  http://127.0.0.1:5001")
    print("=" * 50)
    app.run(host="127.0.0.1", port=5001, debug=True)
