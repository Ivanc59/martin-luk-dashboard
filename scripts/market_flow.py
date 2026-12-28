from __future__ import annotations

import json
import logging
from datetime import datetime
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import pytz
import yfinance as yf

from config import Config

logger = logging.getLogger(__name__)

BENCHMARKS = [
    ("US", "QQQ", "納指100 ETF"),
    ("US", "SPY", "標普500 ETF"),
    ("US", "IWM", "羅素2000 ETF"),
    ("HK", "^HSI", "恒生指數"),
    ("HK", "2800.HK", "盈富基金"),
    ("HK", "3033.HK", "南方恒生科技"),
]


def calc_cmf(df: pd.DataFrame, n: int = 20) -> float:
    hl_range = (df["High"] - df["Low"]).replace(0, np.nan)
    mfm = ((df["Close"] - df["Low"]) - (df["High"] - df["Close"])) / hl_range
    mfv = mfm.fillna(0.0) * df["Volume"]
    vol_sum = df["Volume"].rolling(n).sum().replace(0, np.nan)
    cmf_series = (mfv.rolling(n).sum() / vol_sum).fillna(0.0)
    return float(cmf_series.iloc[-1])


def fetch_market_flow(cfg: Config | None = None) -> dict[str, Any]:
    cfg = cfg or Config()
    items: list[dict[str, Any]] = []

    for mkt, sym, zh_label in BENCHMARKS:
        try:
            df = yf.Ticker(sym).history(period="4mo", interval="1d", auto_adjust=True)
            if df is None or df.empty:
                continue
            df = df.dropna(subset=["Open", "High", "Low", "Close", "Volume"])
            # Exclude zero-volume placeholder bars before market open
            df = df[df["Volume"] > 0]
            if len(df) < 30:
                continue

            cl = df["Close"]
            px = float(cl.iloc[-1])
            prev_px = float(cl.iloc[-2])
            chg_pct = (px / prev_px - 1.0) * 100.0
            e9 = float(cl.ewm(span=9, adjust=False).mean().iloc[-1])
            e21 = float(cl.ewm(span=21, adjust=False).mean().iloc[-1])
            e50 = float(cl.ewm(span=50, adjust=False).mean().iloc[-1])

            cmf20 = calc_cmf(df, 20)
            tail5 = df.tail(5)
            up_v = float(tail5.loc[tail5["Close"] >= tail5["Open"], "Volume"].sum())
            dn_v = float(tail5.loc[tail5["Close"] < tail5["Open"], "Volume"].sum())
            flow_ratio = round(up_v / dn_v, 2) if dn_v > 0 else round(up_v / 1.0, 2)

            if px > e9 and px > e21 and e9 >= e21:
                trend = "強勢"
            elif px < e9 and px < e21 and e9 <= e21:
                trend = "弱勢"
            elif px >= e50:
                trend = "偏多整固"
            else:
                trend = "震盪偏空"

            if cmf20 > 0.05:
                flow_status = "淨流入"
            elif cmf20 < -0.05:
                flow_status = "淨流出"
            else:
                flow_status = "中性"

            items.append(
                {
                    "market": mkt,
                    "symbol": sym,
                    "label": zh_label,
                    "price": round(px, 2),
                    "change_pct": round(chg_pct, 2),
                    "ema9": round(e9, 2),
                    "ema21": round(e21, 2),
                    "ema50": round(e50, 2),
                    "cmf20": round(cmf20, 3),
                    "flow_ratio_5d": flow_ratio if dn_v > 0 else None,
                    "trend": trend,
                    "flow_status": flow_status,
                }
            )
        except Exception as exc:
            logger.warning("Market flow fetch failed for %s: %s", sym, exc)

    # Generate concise alignment guidance per market
    guidance: dict[str, str] = {}
    for mkt in ("US", "HK"):
        sub = [x for x in items if x["market"] == mkt]
        if not sub:
            guidance[mkt] = "數據暫缺，保持保守"
            continue
        bulls = sum(1 for x in sub if x["trend"] == "強勢")
        bears = sum(1 for x in sub if x["trend"] in ("弱勢", "震盪偏空"))
        inflows = sum(1 for x in sub if x["flow_status"] == "淨流入")
        outflows = sum(1 for x in sub if x["flow_status"] == "淨流出")

        if bulls >= 2 and inflows >= 2:
            guidance[mkt] = "多頭＋資金流入：優先做多強勢回踩 (LONG)"
        elif bears >= 2 and outflows >= 1:
            guidance[mkt] = "偏空＋資金流出：優先做空弱勢反彈 (SHORT)"
        elif bears >= 2 and inflows >= 1:
            guidance[mkt] = "趨勢偏空但有資金承接：主力 SHORT，精選少量高分 LONG"
        else:
            guidance[mkt] = "震盪分歧：控制注碼，多空雙向嚴守止蝕"

    payload = {
        "updated_at": datetime.now(pytz.timezone("Asia/Hong_Kong")).strftime("%Y-%m-%d %H:%M HKT"),
        "guidance": guidance,
        "items": items,
    }
    cfg.output_dir.mkdir(parents=True, exist_ok=True)
    out_path = cfg.output_dir / "market_flow.json"
    out_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    logger.info("Saved market flow report to %s (%d benchmarks)", out_path, len(items))
    return payload


if __name__ == "__main__":
    data = fetch_market_flow()
    print(json.dumps(data, ensure_ascii=False, indent=2))
