from __future__ import annotations

import json
import logging
import sys
from datetime import datetime
from pathlib import Path

import pandas as pd
import pytz
import yfinance as yf

SCRIPT_DIR = Path(__file__).resolve().parent
REPO_ROOT = SCRIPT_DIR.parent
DATA_DIR = REPO_ROOT / "data"
INDEX_HTML = REPO_ROOT / "index.html"

sys.path.insert(0, str(SCRIPT_DIR))

from config import Config
from dashboard_gen import _compact_signals, _render_html
from hk_lots import refresh_hk_board_lots
from market_flow import fetch_market_flow
from strategy import TradeSignal, analyze_candidate, assess_market_regime
from universe import get_usd_to_hkd, scan_universe

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
logger = logging.getLogger("auto_update_public")

STANDALONE_HEAD = """  <script src="https://cdn.tailwindcss.com"></script>
  <style>
    :root {
      --background: #0b0f17;
      --content: #0f1522;
      --card: #131b2c;
      --sidebar: #182235;
      --card-border: #24324a;
      --border: #24324a;
      --foreground: #e6edf7;
      --muted-foreground: #94a3b8;
      --placeholder: #64748b;
      --primary: #3b82f6;
      --primary-foreground: #ffffff;
      --success: #22c55e;
      --warning: #f59e0b;
      --error: #ef4444;
    }
    body { font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', 'PingFang TC', 'Noto Sans TC', sans-serif; }
  </style>"""


def _batch_download_daily(tickers: list[str]) -> dict[str, pd.DataFrame]:
    result: dict[str, pd.DataFrame] = {}
    chunk_size = 40
    for i in range(0, len(tickers), chunk_size):
        chunk = tickers[i : i + chunk_size]
        try:
            data = yf.download(
                tickers=chunk,
                period="6mo",
                interval="1d",
                group_by="ticker",
                auto_adjust=True,
                threads=False,
                progress=False,
            )
        except Exception as exc:
            logger.warning("Batch download failed for chunk %d: %s", i // chunk_size, exc)
            continue

        if data is None or data.empty:
            continue

        if len(chunk) == 1:
            result[chunk[0]] = data
        else:
            for t in chunk:
                try:
                    if isinstance(data.columns, pd.MultiIndex) and t in data.columns.get_level_values(0):
                        df = data[t].dropna(how="all")
                        if not df.empty:
                            result[t] = df
                except Exception:
                    continue
    return result


def build_public_index(cfg: Config, signals_raw: list[dict], market_flow: dict) -> None:
    bt_path = DATA_DIR / "backtest_summary.json"
    rev_path = DATA_DIR / "yesterday_review.json"
    bt = json.loads(bt_path.read_text(encoding="utf-8")) if bt_path.exists() else {}
    rev = json.loads(rev_path.read_text(encoding="utf-8")) if rev_path.exists() else {}

    compact = _compact_signals(signals_raw)
    us_regime = next((s["rg"] for s in compact if s["m"] == "US" and s["rg"]), "N/A")
    hk_regime = next((s["rg"] for s in compact if s["m"] == "HK" and s["rg"]), "N/A")
    updated_hkt = datetime.now(pytz.timezone("Asia/Hong_Kong")).strftime("%Y-%m-%d %H:%M HKT (自動更新)")

    # Exclude private personal autopsy tab on the public GitHub Pages URL
    html = _render_html(
        cfg,
        compact,
        bt,
        updated_hkt,
        us_regime,
        hk_regime,
        review=rev,
        market_flow=market_flow,
        autopsy=None,
    )
    html = html.replace(
        '<button onclick="switchTab(\'autopsy\')" id="tab-autopsy" class="tab-btn px-4 py-2 rounded-lg text-sm font-medium bg-[var(--card)] text-[var(--foreground)] border border-[var(--border)]">\n        富途帳戶體檢\n      </button>',
        "",
    )
    html = html.replace("'autopsy', ", "")
    html = html.replace(
        '<script src="https://www.gstatic.com/antigravity/web/dev/tailwindcss.min.js"></script>',
        STANDALONE_HEAD,
    )
    INDEX_HTML.write_text(html, encoding="utf-8")
    logger.info("Rebuilt public index.html (%d signals, %d bytes)", len(compact), INDEX_HTML.stat().st_size)


def main() -> None:
    cfg = Config()
    cfg.output_dir = DATA_DIR
    DATA_DIR.mkdir(parents=True, exist_ok=True)

    logger.info("Starting GitHub Actions public dashboard auto-update...")
    try:
        refresh_hk_board_lots(force=False)
    except Exception as exc:
        logger.warning("HKEX board-lot refresh skipped (using cached JSON): %s", exc)

    # 1. Update live US/HK market capital flow (CMF20 + 5d Up/Down Volume Ratio)
    try:
        market_flow = fetch_market_flow(cfg)
    except Exception as exc:
        logger.warning("Market flow fetch failed, reusing cached JSON: %s", exc)
        mf_path = DATA_DIR / "market_flow.json"
        market_flow = json.loads(mf_path.read_text(encoding="utf-8")) if mf_path.exists() else {}

    # 2. Run full US & HK Martin Luk scan
    usd_hkd = get_usd_to_hkd(cfg.usd_to_hkd_fallback)
    all_signals: list[TradeSignal] = []

    for mkt in ["US", "HK"]:
        try:
            regime_label, regime_text = assess_market_regime(mkt)
            cands, total_liquid = scan_universe(cfg, mkt)
            logger.info("[%s] Regime=%s | liquid=%d -> analyzing top %d", mkt, regime_label, total_liquid, len(cands))
            if not cands:
                continue
            daily_map = _batch_download_daily([c.yf_ticker for c in cands])
            mkt_sigs: list[TradeSignal] = []
            for cand in cands:
                df = daily_map.get(cand.yf_ticker)
                if df is None:
                    continue
                sig = analyze_candidate(cand, df, cfg, usd_hkd, regime_label, regime_text)
                if sig and sig.confidence >= 65:
                    mkt_sigs.append(sig)
            mkt_sigs.sort(key=lambda s: s.confidence, reverse=True)
            logger.info("[%s] Qualified signals: %d", mkt, len(mkt_sigs))
            all_signals.extend(mkt_sigs)
        except Exception as exc:
            logger.error("[%s] Scan failed: %s", mkt, exc)

    all_signals.sort(key=lambda s: s.confidence, reverse=True)
    signals_raw = [s.to_dict() for s in all_signals]

    # Only overwrite cached signals if we got a valid non-empty scan
    if signals_raw:
        (DATA_DIR / "latest_verified_signals.json").write_text(
            json.dumps(signals_raw, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
    else:
        logger.warning("No new signals fetched; keeping previous latest_verified_signals.json")
        cached = DATA_DIR / "latest_verified_signals.json"
        signals_raw = json.loads(cached.read_text(encoding="utf-8")) if cached.exists() else []

    # 3. Rebuild standalone public index.html
    build_public_index(cfg, signals_raw, market_flow)


if __name__ == "__main__":
    main()
