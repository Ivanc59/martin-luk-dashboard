from __future__ import annotations

import logging
from dataclasses import asdict, dataclass
from typing import Any

import numpy as np
import pandas as pd
import yfinance as yf

from config import Config
from hk_lots import get_hk_chinese_name, get_hk_lot_size
from universe import UniverseCandidate

logger = logging.getLogger(__name__)


@dataclass
class TradeSignal:
    market: str
    yf_ticker: str
    symbol: str
    name: str
    sector: str
    tier: str
    direction: str  # "LONG" or "SHORT"
    setup_type: str
    confidence: int  # 0-100 score
    current_price: float
    entry_price: float
    stop_price: float
    stop_pct: float
    target_3r: float
    target_5r: float
    currency: str
    # Risk-first position sizing
    risk_amount_usd: float
    risk_amount_local: float
    position_value_local: float
    position_value_usd: float
    position_pct_equity: float
    shares: int
    lot_note: str
    # Key technical context
    adr_pct: float
    ema9: float
    ema21: float
    ema50: float
    avwap_anchor: float | None
    rel_vol: float
    regime_note: str
    reasons: list[str]
    trigger_tf: str  # "15m", "5m", or "Daily"
    timestamp: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _ema(series: pd.Series, span: int) -> pd.Series:
    return series.ewm(span=span, adjust=False).mean()


def _compute_avwap(df: pd.DataFrame, anchor_idx: int) -> float | None:
    if anchor_idx < 0 or anchor_idx >= len(df):
        return None
    sub = df.iloc[anchor_idx:]
    typ = (sub["High"] + sub["Low"] + sub["Close"]) / 3.0
    vol = sub["Volume"].replace(0, np.nan)
    cum_vol = vol.sum()
    if not cum_vol or np.isnan(cum_vol) or cum_vol <= 0:
        return None
    return float((typ * sub["Volume"]).sum() / cum_vol)


def assess_market_regime(market: str) -> tuple[str, str]:
    """
    Top-down market regime check (QQQ/SPY/IWM for US, ^HSI/2800.HK for HK).
    Returns (regime_label, summary_text).
    """
    benchmarks = ["QQQ", "SPY", "IWM"] if market == "US" else ["^HSI", "2800.HK", "3033.HK"]
    bull_count = 0
    bear_count = 0
    details: list[str] = []

    for sym in benchmarks:
        try:
            df = yf.Ticker(sym).history(period="4mo", interval="1d", auto_adjust=True)
            if df is None or len(df) < 55:
                continue
            close = df["Close"]
            e9 = float(_ema(close, 9).iloc[-1])
            e21 = float(_ema(close, 21).iloc[-1])
            e50 = float(_ema(close, 50).iloc[-1])
            px = float(close.iloc[-1])
            if px > e9 and px > e21 and e9 >= e21:
                state = "強勢"
                bull_count += 1
            elif px < e9 and px < e21 and e9 <= e21:
                state = "弱勢"
                bear_count += 1
            elif px >= e50:
                state = "整固偏多"
            else:
                state = "震盪偏空"
            details.append(f"{sym}:{state}")
        except Exception as exc:
            logger.debug("Regime fetch failed for %s: %s", sym, exc)

    if bull_count >= 2:
        label = "BULLISH"
    elif bear_count >= 2:
        label = "BEARISH"
    else:
        label = "CHOPPY"

    summary = f"{label} ({' | '.join(details)})" if details else label
    return label, summary


def _compute_position_sizing(
    cfg: Config,
    market: str,
    yf_ticker: str,
    entry: float,
    stop: float,
    usd_hkd: float,
) -> tuple[float, float, float, float, float, int, str]:
    """
    Martin Luk position sizing formula:
      Position Value = Risk Amount / Stop Distance %
      Capped at MAX_POSITION_PCT (35%) of account equity.
      For HK stocks, rounds down to the official HKEX board lot size.
    """
    stop_dist = abs(entry - stop)
    stop_pct = stop_dist / entry * 100.0
    risk_usd = cfg.risk_amount_usd()

    if market == "HK":
        risk_local = risk_usd * usd_hkd
        equity_local = cfg.account_equity_usd * usd_hkd
    else:
        risk_local = risk_usd
        equity_local = cfg.account_equity_usd

    raw_pos_local = risk_local / (stop_pct / 100.0)
    max_pos_local = equity_local * (cfg.max_position_pct / 100.0)
    pos_local = min(raw_pos_local, max_pos_local)

    raw_shares = int(pos_local // entry)
    if market == "HK":
        lot_size = get_hk_lot_size(yf_ticker) or 100
        num_lots = raw_shares // lot_size
        if num_lots >= 1:
            shares = num_lots * lot_size
            lot_note = f"{num_lots:,} 手 (每手 {lot_size:,} 股，港交所真實每手)"
        else:
            # If 1 lot exceeds risk cap, skip noisy oversize entry by keeping 0
            shares = 0
            lot_note = f"每手 {lot_size:,} 股 (單手金額超出現有風險上限)"
        pos_usd = (shares * entry) / usd_hkd
    else:
        lot_note = "美股可精確買入整股"
        shares = max(raw_shares, 0)
        pos_usd = pos_local

    # Recompute exact position value based on rounded shares if > 0
    if shares > 0:
        pos_local = shares * entry
        pos_usd = pos_local / usd_hkd if market == "HK" else pos_local

    pos_pct_equity = (pos_usd / cfg.account_equity_usd) * 100.0
    return risk_usd, risk_local, pos_local, pos_usd, pos_pct_equity, shares, lot_note


def _fetch_intraday_refinement(
    yf_ticker: str,
    direction: str,
    fallback_entry: float,
    fallback_stop: float,
    cfg: Config,
) -> tuple[float, float, str, str | None]:
    """
    Use recent 15m/5m intraday candles (Martin Luk executes on 1m/5m/15m)
    to tighten stop-loss and improve entry precision.
    """
    try:
        intra = yf.Ticker(yf_ticker).history(period="5d", interval="15m", auto_adjust=True)
        if intra is None or len(intra) < 8:
            return fallback_entry, fallback_stop, "Daily", None

        last_date = intra.index[-1].date()
        today = intra[intra.index.date == last_date]
        if len(today) < 2:
            today = intra.tail(8)

        last_bar = today.iloc[-1]
        prev_bar = today.iloc[-2]
        today_low = float(today["Low"].min())
        today_high = float(today["High"].max())
        last_close = float(last_bar["Close"])

        # Intraday VWAP for latest session
        typ = (today["High"] + today["Low"] + today["Close"]) / 3.0
        vol_sum = float(today["Volume"].sum())
        vwap = float((typ * today["Volume"]).sum() / vol_sum) if vol_sum > 0 else None

        if direction == "LONG":
            # Entry near reclaiming bar high / current close; stop just below intraday higher low or LOD
            entry = max(last_close, float(last_bar["Open"]))
            cand_stop = min(float(last_bar["Low"]), float(prev_bar["Low"])) * 0.9985
            lod_stop = today_low * 0.998
            stop = cand_stop if (entry - cand_stop) / entry * 100.0 >= cfg.min_stop_pct else lod_stop
            stop_pct = (entry - stop) / entry * 100.0
            if cfg.min_stop_pct <= stop_pct <= cfg.max_stop_pct:
                note = f"15m VWAP={vwap:.2f}" if vwap else "15m 結構止蝕"
                return entry, stop, "15m", note
        else:
            entry = min(last_close, float(last_bar["Open"]))
            cand_stop = max(float(last_bar["High"]), float(prev_bar["High"])) * 1.0015
            hod_stop = today_high * 1.002
            stop = cand_stop if (cand_stop - entry) / entry * 100.0 >= cfg.min_stop_pct else hod_stop
            stop_pct = (stop - entry) / entry * 100.0
            if cfg.min_stop_pct <= stop_pct <= cfg.max_stop_pct:
                note = f"15m VWAP={vwap:.2f}" if vwap else "15m 結構止蝕"
                return entry, stop, "15m", note
    except Exception as exc:
        logger.debug("Intraday refinement failed for %s: %s", yf_ticker, exc)

    return fallback_entry, fallback_stop, "Daily", None


def analyze_candidate(
    cand: UniverseCandidate,
    daily_df: pd.DataFrame,
    cfg: Config,
    usd_hkd: float,
    regime_label: str,
    regime_text: str,
) -> TradeSignal | None:
    """
    Evaluate a single stock against Martin Luk's 2026 strategy rules:
      LONG:
        1) Pullback to Rising 9/21/50 EMA (+ AVWAP confluence)
        2) Undercut & Reclaim (shakeout recovery)
        3) Episodic Pivot (catalyst gap-up + huge volume)
      SHORT:
        1) Weak Bounce into Declining 9/21 EMA (+ AVWAP resistance)
        2) Parabolic Blow-off / Extended Short
    """
    if daily_df is None or len(daily_df) < 60:
        return None

    df = daily_df.dropna(subset=["Open", "High", "Low", "Close", "Volume"]).copy()
    if len(df) < 60:
        return None

    close_s = df["Close"]
    df["ema9"] = _ema(close_s, 9)
    df["ema21"] = _ema(close_s, 21)
    df["ema50"] = _ema(close_s, 50)
    df["vol_ma20"] = df["Volume"].rolling(20).mean()

    last = df.iloc[-1]
    prev = df.iloc[-2]
    prev5 = df.iloc[-6]

    price = float(last["Close"])
    open_px = float(last["Open"])
    high_px = float(last["High"])
    low_px = float(last["Low"])
    vol = float(last["Volume"])
    vol_ma20 = float(last["vol_ma20"]) if not np.isnan(last["vol_ma20"]) else vol
    rel_vol = (vol / vol_ma20) if vol_ma20 > 0 else 1.0

    ema9 = float(last["ema9"])
    ema21 = float(last["ema21"])
    ema50 = float(last["ema50"])
    ema9_prev = float(prev["ema9"])
    ema21_prev = float(prev["ema21"])
    ema50_prev = float(prev["ema50"])

    # Compute accurate 20-day ADR%
    recent20 = df.tail(20)
    adr_pct = float(((recent20["High"] - recent20["Low"]) / recent20["Low"] * 100.0).mean())
    if adr_pct < (cfg.hk_min_adr_pct if cand.market == "HK" else cfg.us_min_adr_pct):
        return None

    # Key AVWAPs: anchor from recent 40-bar highest-volume catalyst day & swing high/low
    win40 = df.tail(40)
    hv_pos = int(np.argmax(win40["Volume"].values))
    sh_pos = int(np.argmax(win40["High"].values))
    sl_pos = int(np.argmin(win40["Low"].values))
    avwap_hv = _compute_avwap(win40, hv_pos)
    avwap_sh = _compute_avwap(win40, sh_pos)
    avwap_sl = _compute_avwap(win40, sl_pos)

    gap_pct = (open_px - float(prev["Close"])) / float(prev["Close"]) * 100.0
    max_stop_allowed = min(cfg.max_stop_pct, max(2.2, adr_pct * 0.6))

    # Recent multi-month momentum
    ret_1m = (price / float(df["Close"].iloc[-22]) - 1.0) * 100.0 if len(df) >= 22 else 0.0
    ret_3m = (price / float(df["Close"].iloc[-63]) - 1.0) * 100.0 if len(df) >= 63 else 0.0
    ema_cluster_spread = (max(ema9, ema21, ema50) - min(ema9, ema21, ema50)) / price * 100.0

    best_signal: TradeSignal | None = None

    def _build_signal(
        direction: str,
        setup_type: str,
        score: int,
        entry_px: float,
        stop_px: float,
        avwap_val: float | None,
        reasons: list[str],
    ) -> TradeSignal | None:
        # Optional intraday refinement for tighter stop
        trigger_tf = "Daily"
        if cfg.use_intraday:
            entry_px, stop_px, trigger_tf, intra_note = _fetch_intraday_refinement(
                cand.yf_ticker, direction, entry_px, stop_px, cfg
            )
            if intra_note:
                reasons = [*reasons, intra_note]

        if direction == "LONG" and stop_px >= entry_px:
            return None
        if direction == "SHORT" and stop_px <= entry_px:
            return None

        stop_pct = abs(entry_px - stop_px) / entry_px * 100.0
        if stop_pct < cfg.min_stop_pct:
            # Widen slightly to min_stop_pct to avoid spread noise
            stop_px = (
                entry_px * (1 - cfg.min_stop_pct / 100.0)
                if direction == "LONG"
                else entry_px * (1 + cfg.min_stop_pct / 100.0)
            )
            stop_pct = cfg.min_stop_pct

        if stop_pct > max_stop_allowed:
            # Cap theoretical stop to half-ADR / max_stop_pct only if close enough; else reject
            if stop_pct > cfg.max_stop_pct * 1.35:
                return None
            return None

        r_dist = abs(entry_px - stop_px)
        target_3r = entry_px + 3.0 * r_dist if direction == "LONG" else entry_px - 3.0 * r_dist
        target_5r = entry_px + 5.0 * r_dist if direction == "LONG" else entry_px - 5.0 * r_dist

        risk_usd, risk_local, pos_local, pos_usd, pos_pct, shares, lot_note = (
            _compute_position_sizing(cfg, cand.market, cand.yf_ticker, entry_px, stop_px, usd_hkd)
        )
        if shares <= 0:
            return None

        # Slight regime alignment boost/penalty
        adj_score = score
        if (direction == "LONG" and regime_label == "BULLISH") or (
            direction == "SHORT" and regime_label == "BEARISH"
        ):
            adj_score = min(99, adj_score + 8)
        elif (direction == "LONG" and regime_label == "BEARISH") or (
            direction == "SHORT" and regime_label == "BULLISH"
        ):
            adj_score = max(10, adj_score - 10)

        display_name = cand.name
        if cand.market == "HK":
            zh_name = get_hk_chinese_name(cand.yf_ticker)
            if zh_name:
                display_name = f"{zh_name}"

        return TradeSignal(
            market=cand.market,
            yf_ticker=cand.yf_ticker,
            symbol=cand.symbol,
            name=display_name,
            sector=cand.sector,
            tier=cand.tier,
            direction=direction,
            setup_type=setup_type,
            confidence=adj_score,
            current_price=round(price, 3),
            entry_price=round(entry_px, 3),
            stop_price=round(stop_px, 3),
            stop_pct=round(stop_pct, 2),
            target_3r=round(target_3r, 3),
            target_5r=round(target_5r, 3),
            currency="HKD" if cand.market == "HK" else "USD",
            risk_amount_usd=round(risk_usd, 2),
            risk_amount_local=round(risk_local, 2),
            position_value_local=round(pos_local, 2),
            position_value_usd=round(pos_usd, 2),
            position_pct_equity=round(pos_pct, 1),
            shares=shares,
            lot_note=lot_note,
            adr_pct=round(adr_pct, 2),
            ema9=round(ema9, 3),
            ema21=round(ema21, 3),
            ema50=round(ema50, 3),
            avwap_anchor=round(avwap_val, 3) if avwap_val else None,
            rel_vol=round(rel_vol, 2),
            regime_note=regime_text,
            reasons=reasons,
            trigger_tf=trigger_tf,
            timestamp=str(df.index[-1])[:19],
        )

    # ============================================================
    # LONG SETUPS
    # ============================================================
    if cfg.scan_direction in {"both", "long"}:
        # 1) Pullback to Rising 9/21/50 EMA (Core ~66% of Martin's longs)
        ema_rising = ema9 >= ema9_prev * 0.998 and ema21 >= ema21_prev * 0.998
        prior_strength = ret_1m >= 10.0 or ret_3m >= 22.0 or (cand.perf_6m or 0) >= 35.0
        touched_ema = (
            low_px <= ema9 * 1.015 and price >= ema9 * 0.985
        ) or (
            low_px <= ema21 * 1.015 and price >= ema21 * 0.985
        ) or (
            low_px <= ema50 * 1.015 and price >= ema50 * 0.99
        )
        reclaimed = price >= open_px or (price - low_px) / max(high_px - low_px, 1e-6) >= 0.45
        if prior_strength and ema_rising and touched_ema and reclaimed and price >= ema50 * 0.97:
            reasons = [
                f"強勢股回踩上升均線 (1M:{ret_1m:+.1f}%, 3M:{ret_3m:+.1f}%)",
                f"日線 9/21/50 EMA 匯聚度 {ema_cluster_spread:.1f}%",
            ]
            score = 68
            if ema_cluster_spread <= 6.0:
                score += 10
                reasons.append("9/21/50 EMA 緊密匯聚 (高勝率起爆區)")
            if avwap_hv and abs(low_px - avwap_hv) / price <= 0.025:
                score += 8
                reasons.append(f"回踩巨量 AVWAP 支撐 ({avwap_hv:.2f})")
            if avwap_sl and low_px <= avwap_sl * 1.02 and price >= avwap_sl * 0.99:
                score += 5
                reasons.append(f"守住波段低點 AVWAP ({avwap_sl:.2f})")
            if cand.tier == "TOP_SHELF":
                score += 6
                reasons.append("高流動性核心標的 (Top Shelf)")
            if rel_vol <= 1.1:
                score += 4
                reasons.append("回調縮量整理")

            entry_px = price
            # Tight stop right below today's low (or just under support EMA)
            stop_px = low_px * 0.997
            if (entry_px - stop_px) / entry_px * 100.0 > max_stop_allowed:
                # Try tighter pivot at yesterday/EMA reclaim zone
                stop_px = max(low_px * 0.998, entry_px * (1 - min(cfg.ideal_stop_pct, max_stop_allowed) / 100.0))

            sig = _build_signal(
                "LONG",
                "Pullback to Rising EMA / AVWAP",
                score,
                entry_px,
                stop_px,
                avwap_hv or avwap_sl,
                reasons,
            )
            if sig and (best_signal is None or sig.confidence > best_signal.confidence):
                best_signal = sig

        # 2) Undercut & Reclaim (~21% of Martin's longs)
        prev_low_3 = float(df["Low"].iloc[-4:-1].min())
        undercut = low_px < prev_low_3 and price > prev_low_3 and price > open_px
        if prior_strength and undercut and price >= ema21 * 0.96:
            reasons = [
                f"洗盤跌穿前低 {prev_low_3:.2f} 後強勢收回 (Undercut & Reclaim)",
                f"收盤位於當日高位區間，止蝕緊貼洗盤低點",
            ]
            score = 66 + (8 if cand.tier == "TOP_SHELF" else 0) + (6 if rel_vol >= 1.2 else 0)
            sig = _build_signal(
                "LONG",
                "Undercut & Pivot Reclaim",
                score,
                price,
                low_px * 0.997,
                avwap_sl,
                reasons,
            )
            if sig and (best_signal is None or sig.confidence > best_signal.confidence):
                best_signal = sig

        # 3) Episodic Pivot / Catalyst Gap-Up (~11% of Martin's longs)
        if gap_pct >= 4.0 and rel_vol >= 2.0 and price >= open_px * 0.985:
            reasons = [
                f"催化劑跳空缺口 +{gap_pct:.1f}% (Episodic Pivot)",
                f"爆量 {rel_vol:.1f}x (相對 20 日均量)",
            ]
            score = 70 + (8 if rel_vol >= 3.5 else 0) + (6 if cand.tier == "TOP_SHELF" else 0)
            stop_px = max(low_px * 0.997, price * (1 - min(cfg.max_stop_pct, 3.0) / 100.0))
            sig = _build_signal(
                "LONG",
                "Episodic Pivot (Gap-Up)",
                score,
                price,
                stop_px,
                avwap_hv,
                reasons,
            )
            if sig and (best_signal is None or sig.confidence > best_signal.confidence):
                best_signal = sig

    # ============================================================
    # SHORT SETUPS
    # ============================================================
    if cfg.scan_direction in {"both", "short"}:
        # 1) Weak Bounce into Declining 9/21 EMA (~75% of Martin's shorts)
        ema_falling = ema9 <= ema9_prev * 1.002 and ema21 <= ema21_prev * 1.002
        below_structure = ema9 <= ema21 * 1.01 and price <= ema50 * 1.04
        bounced_into_ema = (
            (high_px >= ema9 * 0.985 and price <= ema9 * 1.02)
            or (high_px >= ema21 * 0.985 and price <= ema21 * 1.02)
        )
        prior_bounce = price >= float(df["Low"].iloc[-5:-1].min()) * 1.01
        rejection = price <= open_px or (high_px - price) / max(high_px - low_px, 1e-6) >= 0.45
        if ema_falling and below_structure and bounced_into_ema and prior_bounce and rejection:
            reasons = [
                f"跌穿均線後弱勢反彈受阻 (9EMA:{ema9:.2f}, 21EMA:{ema21:.2f})",
                f"日線收陰/留上影線，呈現拋壓拒絕",
            ]
            score = 68
            if avwap_sh and high_px >= avwap_sh * 0.985 and price <= avwap_sh * 1.01:
                score += 8
                reasons.append(f"受阻於高點下錨 AVWAP ({avwap_sh:.2f})")
            if rel_vol <= 1.05:
                score += 6
                reasons.append("反彈量能萎縮 (典型弱反彈)")
            if cand.tier == "TOP_SHELF":
                score += 6
                reasons.append("高流動性標的，適合緊止蝕做空")
            if ret_1m <= -10.0:
                score += 4
                reasons.append(f"近一月趨勢轉弱 ({ret_1m:+.1f}%)")

            stop_px = high_px * 1.003
            if (stop_px - price) / price * 100.0 > max_stop_allowed:
                stop_px = min(high_px * 1.002, price * (1 + min(cfg.ideal_stop_pct, max_stop_allowed) / 100.0))

            sig = _build_signal(
                "SHORT",
                "Weak Bounce into Declining EMA",
                score,
                price,
                stop_px,
                avwap_sh,
                reasons,
            )
            if sig and (best_signal is None or sig.confidence > best_signal.confidence):
                best_signal = sig

        # 2) Parabolic Blow-Off Short (Extended vertical move + reversal/gap-up fail)
        ext_from_ema9 = (price - ema9) / ema9 * 100.0
        ext_from_ema50 = (price - ema50) / ema50 * 100.0
        five_day_run = (high_px / float(prev5["Low"]) - 1.0) * 100.0
        if (ext_from_ema9 >= max(10.0, adr_pct * 2.0) or ext_from_ema50 >= 30.0) and five_day_run >= 22.0 and price < open_px:
            reasons = [
                f"拋物線急升嚴重乖離 (距 9EMA +{ext_from_ema9:.1f}%, 距 50EMA +{ext_from_ema50:.1f}%)",
                f"近 5 日飆升 {five_day_run:.1f}% 後出現高開低走/陰線反轉",
            ]
            score = 72 + (8 if rel_vol >= 1.8 else 0) + (5 if gap_pct >= 2.0 else 0)
            stop_px = min(high_px * 1.003, price * (1 + min(cfg.max_stop_pct, 3.0) / 100.0))
            sig = _build_signal(
                "SHORT",
                "Parabolic Blow-Off Short",
                score,
                price,
                stop_px,
                avwap_sh,
                reasons,
            )
            if sig and (best_signal is None or sig.confidence > best_signal.confidence):
                best_signal = sig

    return best_signal
