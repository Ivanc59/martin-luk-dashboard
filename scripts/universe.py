from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any

import requests
import yfinance as yf

from config import Config

logger = logging.getLogger(__name__)

TV_SCAN_URL = "https://scanner.tradingview.com/{market}/scan"
USER_AGENT = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
)


@dataclass
class UniverseCandidate:
    market: str  # "US" or "HK"
    symbol: str  # TradingView symbol e.g. "NASDAQ:NVDA" or "HKEX:700"
    yf_ticker: str  # Yahoo Finance ticker e.g. "NVDA" or "0700.HK"
    name: str
    exchange: str
    currency: str
    sector: str
    close: float
    change_pct: float
    dollar_volume: float
    adr_pct: float
    ema9: float | None
    ema21: float | None
    ema50: float | None
    perf_1m: float | None
    perf_3m: float | None
    perf_6m: float | None
    rel_vol: float | None
    gap_pct: float | None
    bucket: str  # "LONG_WATCH", "SHORT_WATCH", "EP_GAP"
    tier: str  # "TOP_SHELF" or "LIQUID"


def to_yf_ticker(market: str, raw_name: str, exchange: str) -> str:
    if market == "HK":
        code = raw_name.strip().lstrip("0") or "0"
        return f"{code.zfill(4)}.HK"
    # US class shares like BRK.B -> BRK-B for Yahoo Finance
    return raw_name.strip().replace(".", "-").replace("/", "-")


def get_usd_to_hkd(fallback: float = 7.78) -> float:
    try:
        hist = yf.Ticker("HKD=X").history(period="5d", interval="1d")
        if hist is not None and not hist.empty:
            rate = float(hist["Close"].dropna().iloc[-1])
            if 7.0 < rate < 8.5:
                return rate
    except Exception as exc:
        logger.warning("Failed to fetch live USD/HKD rate, using fallback: %s", exc)
    return fallback


def _query_tv_scanner(
    tv_market: str,
    min_price: float,
    min_dollar_vol: float,
    limit: int = 500,
) -> list[dict[str, Any]]:
    url = TV_SCAN_URL.format(market=tv_market)
    columns = [
        "name",
        "description",
        "close",
        "change",
        "Value.Traded",
        "ADR",
        "EMA9",
        "EMA21",
        "EMA50",
        "Perf.1M",
        "Perf.3M",
        "Perf.6M",
        "relative_volume_10d_calc",
        "gap",
        "exchange",
        "currency",
        "sector",
    ]
    payload = {
        "filter": [
            {"left": "type", "operation": "equal", "right": "stock"},
            {
                "left": "subtype",
                "operation": "in_range",
                "right": ["common", "foreign-issuer"],
            },
            {"left": "Value.Traded", "operation": "greater", "right": min_dollar_vol},
            {"left": "close", "operation": "greater", "right": min_price},
        ],
        "options": {"lang": "en"},
        "markets": [tv_market],
        "columns": columns,
        "sort": {"sortBy": "Value.Traded", "sortOrder": "desc"},
        "range": [0, limit],
    }
    resp = requests.post(
        url,
        json=payload,
        headers={"User-Agent": USER_AGENT, "Content-Type": "application/json"},
        timeout=20,
    )
    resp.raise_for_status()
    rows = resp.json().get("data", [])
    results: list[dict[str, Any]] = []
    for row in rows:
        vals = row.get("d", [])
        if len(vals) != len(columns):
            continue
        item = dict(zip(columns, vals))
        item["symbol"] = row.get("s", "")
        results.append(item)
    return results


def _safe_float(val: Any) -> float | None:
    if val is None:
        return None
    try:
        f = float(val)
        return f if f == f else None  # exclude NaN
    except (TypeError, ValueError):
        return None


def _filter_and_classify(
    rows: list[dict[str, Any]],
    market: str,
    min_adr_pct: float,
    top_shelf_vol: float,
    max_candidates: int,
    direction: str,
) -> list[UniverseCandidate]:
    """
    Pre-filter full US/HK stock universe into high-probability Martin Luk buckets:
    - LONG_WATCH: Strong 1M/3M/6M leaders pulling back near rising 9/21/50 EMAs
    - SHORT_WATCH: Weak bounces near declining 9/21 EMAs or parabolic extensions
    - EP_GAP: Episodic Pivot catalyst gap-ups (>= 4% gap or big volume burst)
    """
    long_cands: list[tuple[float, UniverseCandidate]] = []
    short_cands: list[tuple[float, UniverseCandidate]] = []
    ep_cands: list[tuple[float, UniverseCandidate]] = []

    for r in rows:
        close = _safe_float(r.get("close"))
        dvol = _safe_float(r.get("Value.Traded"))
        adr_abs = _safe_float(r.get("ADR"))
        if not close or close <= 0 or not dvol:
            continue

        adr_pct = (adr_abs / close * 100.0) if adr_abs else 0.0
        if adr_pct < min_adr_pct:
            continue

        exchange = str(r.get("exchange") or "")
        if market == "US" and exchange not in {"NASDAQ", "NYSE", "AMEX", "ARCA", ""}:
            continue

        raw_name = str(r.get("name") or "")
        if not raw_name:
            continue

        sector = str(r.get("sector") or "Unknown")
        # Martin Luk skips clinical biotechs / flat M&A buyouts when scanning momentum
        if sector == "Health Technology" and (adr_pct > 15.0 or (r.get("gap") or 0) > 25):
            continue

        ema9 = _safe_float(r.get("EMA9"))
        ema21 = _safe_float(r.get("EMA21"))
        ema50 = _safe_float(r.get("EMA50"))
        perf_1m = _safe_float(r.get("Perf.1M")) or 0.0
        perf_3m = _safe_float(r.get("Perf.3M")) or 0.0
        perf_6m = _safe_float(r.get("Perf.6M")) or 0.0
        rel_vol = _safe_float(r.get("relative_volume_10d_calc")) or 0.0
        gap_pct = _safe_float(r.get("gap")) or 0.0
        change_pct = _safe_float(r.get("change")) or 0.0
        tier = "TOP_SHELF" if dvol >= top_shelf_vol else "LIQUID"

        yf_ticker = to_yf_ticker(market, raw_name, exchange)
        base_kwargs = dict(
            market=market,
            symbol=str(r.get("symbol") or f"{exchange}:{raw_name}"),
            yf_ticker=yf_ticker,
            name=str(r.get("description") or raw_name),
            exchange=exchange,
            currency=str(r.get("currency") or ("HKD" if market == "HK" else "USD")),
            sector=sector,
            close=close,
            change_pct=change_pct,
            dollar_volume=dvol,
            adr_pct=adr_pct,
            ema9=ema9,
            ema21=ema21,
            ema50=ema50,
            perf_1m=perf_1m,
            perf_3m=perf_3m,
            perf_6m=perf_6m,
            rel_vol=rel_vol,
            gap_pct=gap_pct,
            tier=tier,
        )

        # 1) Episodic Pivot / High-volume Gap-Up
        if direction in {"both", "long"} and (gap_pct >= 3.5 or (change_pct >= 6.0 and rel_vol >= 2.0)):
            score = gap_pct * 2.0 + rel_vol * 5.0 + (10.0 if tier == "TOP_SHELF" else 0.0)
            ep_cands.append((score, UniverseCandidate(**base_kwargs, bucket="EP_GAP")))

        # 2) Long Pullback Watchlist: Prior strength + near 9/21/50 EMA
        if direction in {"both", "long"} and ema9 and ema21 and ema50:
            has_strength = (perf_1m >= 10.0) or (perf_3m >= 20.0) or (perf_6m >= 30.0)
            dist_ema9 = abs(close - ema9) / ema9 * 100.0
            dist_ema21 = abs(close - ema21) / ema21 * 100.0
            dist_ema50 = abs(close - ema50) / ema50 * 100.0
            min_dist = min(dist_ema9, dist_ema21, dist_ema50)
            above_50 = close >= ema50 * 0.96
            ema_stacked = ema21 >= ema50 * 0.97
            if has_strength and above_50 and ema_stacked and min_dist <= max(6.0, adr_pct * 1.1):
                tightness_bonus = max(0.0, 10.0 - min_dist) * 2.0
                score = (
                    tightness_bonus
                    + min(perf_3m, 100.0) * 0.3
                    + min(perf_1m, 60.0) * 0.3
                    + (15.0 if tier == "TOP_SHELF" else 0.0)
                )
                long_cands.append((score, UniverseCandidate(**base_kwargs, bucket="LONG_WATCH")))

        # 3) Short Watchlist: Weak bounce into declining 9/21 EMA OR Parabolic climax
        if direction in {"both", "short"} and ema9 and ema21 and ema50:
            dist_ema9 = abs(close - ema9) / ema9 * 100.0
            dist_ema21 = abs(close - ema21) / ema21 * 100.0
            weak_structure = ema9 <= ema21 * 1.02 and close <= ema50 * 1.05
            parabolic_ext = (perf_1m >= 45.0 or (close - ema9) / ema9 * 100.0 >= max(10.0, adr_pct * 2.2))
            if (weak_structure and min(dist_ema9, dist_ema21) <= max(6.0, adr_pct * 1.1)) or parabolic_ext:
                score = (
                    (25.0 if parabolic_ext else 0.0)
                    + max(0.0, -perf_1m) * 0.5
                    + max(0.0, 8.0 - min(dist_ema9, dist_ema21)) * 2.0
                    + (12.0 if tier == "TOP_SHELF" else 0.0)
                )
                short_cands.append((score, UniverseCandidate(**base_kwargs, bucket="SHORT_WATCH")))

    # Deduplicate while preserving priority across buckets
    long_cands.sort(key=lambda x: x[0], reverse=True)
    short_cands.sort(key=lambda x: x[0], reverse=True)
    ep_cands.sort(key=lambda x: x[0], reverse=True)

    selected: list[UniverseCandidate] = []
    seen: set[str] = set()

    # Balanced allocation across buckets
    ep_quota = max(5, max_candidates // 5)
    half_rem = (max_candidates - ep_quota) // 2

    def _add_from(pool: list[tuple[float, UniverseCandidate]], quota: int) -> None:
        count = 0
        for _, cand in pool:
            if count >= quota or len(selected) >= max_candidates:
                break
            if cand.yf_ticker in seen:
                continue
            seen.add(cand.yf_ticker)
            selected.append(cand)
            count += 1

    if direction == "long":
        _add_from(ep_cands, ep_quota)
        _add_from(long_cands, max_candidates)
    elif direction == "short":
        _add_from(short_cands, max_candidates)
    else:
        _add_from(ep_cands, ep_quota)
        _add_from(long_cands, half_rem)
        _add_from(short_cands, half_rem)
        # Fill any leftover slots
        _add_from(long_cands + short_cands + ep_cands, max_candidates)

    return selected


def scan_universe(cfg: Config, market: str) -> tuple[list[UniverseCandidate], int]:
    """
    Scan the entire US or HK stock market via TradingView Scanner API.
    Returns (filtered_candidates, total_liquid_stocks_scanned).
    """
    market = market.upper()
    if market == "US":
        rows = _query_tv_scanner(
            tv_market="america",
            min_price=cfg.us_min_price,
            min_dollar_vol=cfg.us_min_dollar_vol,
            limit=1200,
        )
        cands = _filter_and_classify(
            rows=rows,
            market="US",
            min_adr_pct=cfg.us_min_adr_pct,
            top_shelf_vol=cfg.us_top_shelf_dollar_vol,
            max_candidates=cfg.us_max_candidates,
            direction=cfg.scan_direction,
        )
        return cands, len(rows)

    if market == "HK":
        rows = _query_tv_scanner(
            tv_market="hongkong",
            min_price=cfg.hk_min_price,
            min_dollar_vol=cfg.hk_min_turnover_hkd,
            limit=500,
        )
        cands = _filter_and_classify(
            rows=rows,
            market="HK",
            min_adr_pct=cfg.hk_min_adr_pct,
            top_shelf_vol=cfg.hk_top_shelf_turnover_hkd,
            max_candidates=cfg.hk_max_candidates,
            direction=cfg.scan_direction,
        )
        return cands, len(rows)

    raise ValueError(f"Unsupported market: {market}")
