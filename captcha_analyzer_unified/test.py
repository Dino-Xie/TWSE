# -*- coding: utf-8 -*-
"""Measure real TWSE BSR CAPTCHA pass rate with low-frequency requests.

This script uses TWSE's public BSR form as an oracle: fetch a challenge, solve
it once, submit the stock query, and count whether the CSV download link appears.
It does not scrape many stocks or loop aggressively; keep --delay conservative.
"""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

import requests
from bs4 import BeautifulSoup

from twse_solvers import make_twse_solver

BASE_URL = "https://bsr.twse.com.tw/bshtm/bsMenu.aspx"
ROOT = "https://bsr.twse.com.tw/bshtm/"


def _hidden(soup, name: str) -> str:
    el = soup.find("input", {"name": name})
    return el.get("value", "") if el else ""


def run_one(stock: str, solver, timeout: int) -> tuple[bool, str, str]:
    session = requests.Session()
    soup = BeautifulSoup(session.get(BASE_URL, timeout=timeout).text, "lxml")
    img = soup.select_one("#Panel_bshtm img")
    if img is None:
        return False, "", "missing captcha image"

    cap_bytes = session.get(ROOT + img.get("src", ""), timeout=timeout).content
    answer = solver.solve(cap_bytes)
    data = {
        "__VIEWSTATE": _hidden(soup, "__VIEWSTATE"),
        "__VIEWSTATEGENERATOR": _hidden(soup, "__VIEWSTATEGENERATOR"),
        "__EVENTVALIDATION": _hidden(soup, "__EVENTVALIDATION"),
        "RadioButton_Normal": "RadioButton_Normal",
        "TextBox_Stkno": stock,
        "CaptchaControl1": answer,
        "btnOK": "查詢",
    }
    resp = BeautifulSoup(session.post(BASE_URL, data=data, timeout=timeout).text, "lxml")
    ok = resp.find("a", {"id": "HyperLink_DownloadCSV"}) is not None
    err = resp.find(id="Label_ErrorMsg")
    msg = err.get_text(strip=True) if err else ""
    return ok, answer, msg


def main() -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:  # noqa: BLE001
        pass

    ap = argparse.ArgumentParser(description="低頻量測 TWSE BSR 驗證碼線上通過率")
    ap.add_argument("--solver", default="invert", choices=["baseline", "beta", "invert", "beta_invert"],
                    help="要測的 solver（預設 invert）")

    ap.add_argument("--stock", default="2330", help="查詢用股票代碼（預設 2330）")
    ap.add_argument("--n", type=int, default=20, help="測幾次 challenge（預設 20）")
    ap.add_argument("--delay", type=float, default=0.5, help="每次間隔秒數（預設 1.5）")
    ap.add_argument("--timeout", type=int, default=30)
    args = ap.parse_args()

    solver = make_twse_solver(args.solver)
    ok_count = 0
    print(f"TWSE BSR online pass-rate: solver={args.solver} stock={args.stock} n={args.n}")
    print("Only one answer is submitted per challenge; keep this low-frequency.\n")
    for i in range(1, args.n + 1):
        try:
            ok, answer, msg = run_one(args.stock, solver, args.timeout)
        except Exception as exc:  # noqa: BLE001
            ok, answer, msg = False, "", f"{type(exc).__name__}: {exc}"
        ok_count += int(ok)
        mark = "OK" if ok else "X"
        detail = "" if ok else f" ({msg or 'no download link'})"
        print(f"[{i:02d}/{args.n}] {mark} answer={answer!r}{detail}", flush=True)
        if i < args.n:
            time.sleep(args.delay)

    rate = ok_count / args.n if args.n else 0.0
    print(f"\npass_rate={ok_count}/{args.n} = {rate:.1%}")
    if rate >= 0.80:
        print("result: >= 80% on this online sample")
    else:
        print("result: < 80% on this online sample")
    return 0 if ok_count else 1


if __name__ == "__main__":
    sys.exit(main())
