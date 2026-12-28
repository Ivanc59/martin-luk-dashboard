from __future__ import annotations

import io
import json
import logging
import time
from pathlib import Path

import openpyxl
import requests

logger = logging.getLogger(__name__)

HKEX_CHI_URL = (
    "https://www.hkex.com.hk/chi/services/trading/securities/securitieslists/ListOfSecurities_c.xlsx"
)
HKEX_ENG_URL = (
    "https://www.hkex.com.hk/eng/services/trading/securities/securitieslists/ListOfSecurities.xlsx"
)
BASE_DIR = Path(__file__).resolve().parent
LOTS_CACHE_PATH = BASE_DIR / "hk_board_lots.json"
NAMES_CACHE_PATH = BASE_DIR / "hk_stock_names_zh.json"
CACHE_MAX_AGE_SECONDS = 7 * 24 * 3600  # refresh weekly

_LOTS_MEM: dict[str, int] | None = None
_NAMES_MEM: dict[str, str] | None = None


def _parse_hkex_xlsx(content: bytes) -> tuple[dict[str, int], dict[str, str]]:
    wb = openpyxl.load_workbook(io.BytesIO(content), data_only=True)
    ws = wb.active
    lots: dict[str, int] = {}
    names: dict[str, str] = {}

    for row in ws.iter_rows(min_row=4, max_col=5, values_only=True):
        code_raw, name_raw, category, _subcat, lot_raw = row
        if not code_raw:
            continue
        code = str(code_raw).strip().replace(".0", "")
        if not code.isdigit():
            continue
        cat_str = str(category or "").strip().lower()
        # Support both English and Chinese category labels
        is_valid_cat = any(
            k in cat_str for k in ("equity", "etp", "exchange traded", "股本", "交易所買賣")
        )
        if not is_valid_cat:
            continue

        yf_code = f"{code.lstrip('0').zfill(4) if code.lstrip('0') else '0000'}.HK"

        if name_raw:
            clean_name = str(name_raw).strip()
            if clean_name:
                names[yf_code] = clean_name

        if lot_raw:
            lot_str = str(lot_raw).replace(",", "").strip()
            if lot_str.isdigit() and int(lot_str) > 0:
                lots[yf_code] = int(lot_str)

    return lots, names


def refresh_hk_board_lots(force: bool = False) -> dict[str, int]:
    """
    Download official HKEX Traditional Chinese securities list (ListOfSecurities_c.xlsx)
    and cache BOTH board-lot sizes and Traditional Chinese stock names locally.
    Falls back to English list for board lots if Chinese list is unavailable.
    """
    global _LOTS_MEM, _NAMES_MEM

    cache_fresh = (
        not force
        and LOTS_CACHE_PATH.exists()
        and NAMES_CACHE_PATH.exists()
        and (time.time() - LOTS_CACHE_PATH.stat().st_mtime) < CACHE_MAX_AGE_SECONDS
    )
    if cache_fresh:
        try:
            lots_data = json.loads(LOTS_CACHE_PATH.read_text(encoding="utf-8"))
            names_data = json.loads(NAMES_CACHE_PATH.read_text(encoding="utf-8"))
            if len(lots_data) > 500 and len(names_data) > 500:
                _LOTS_MEM = {str(k): int(v) for k, v in lots_data.items()}
                _NAMES_MEM = {str(k): str(v) for k, v in names_data.items()}
                return _LOTS_MEM
        except Exception:
            pass

    logger.info("Downloading official HKEX ListOfSecurities_c.xlsx (Chinese names + board lots)...")
    try:
        resp = requests.get(HKEX_CHI_URL, timeout=30, headers={"User-Agent": "Mozilla/5.0"})
        resp.raise_for_status()
        lots, names = _parse_hkex_xlsx(resp.content)
        if lots:
            LOTS_CACHE_PATH.write_text(json.dumps(lots, indent=2, sort_keys=True), encoding="utf-8")
            _LOTS_MEM = lots
        if names:
            NAMES_CACHE_PATH.write_text(
                json.dumps(names, ensure_ascii=False, indent=2, sort_keys=True),
                encoding="utf-8",
            )
            _NAMES_MEM = names
        logger.info("Cached %d HKEX board lots and %d Chinese names.", len(lots), len(names))
        if lots:
            return lots
    except Exception as exc:
        logger.warning("Failed to fetch HKEX Chinese list, trying English fallback: %s", exc)

    resp = requests.get(HKEX_ENG_URL, timeout=30, headers={"User-Agent": "Mozilla/5.0"})
    resp.raise_for_status()
    lots, _ = _parse_hkex_xlsx(resp.content)
    LOTS_CACHE_PATH.write_text(json.dumps(lots, indent=2, sort_keys=True), encoding="utf-8")
    _LOTS_MEM = lots
    _NAMES_MEM = _NAMES_MEM or {}
    return lots


def get_hk_lot_size(yf_ticker: str) -> int | None:
    global _LOTS_MEM
    if _LOTS_MEM is None:
        try:
            refresh_hk_board_lots(force=False)
        except Exception as exc:
            logger.warning("Could not load HKEX board-lot cache: %s", exc)
            _LOTS_MEM = {}
    return _LOTS_MEM.get(yf_ticker.upper())


def get_hk_chinese_name(yf_ticker: str) -> str | None:
    global _NAMES_MEM
    if _NAMES_MEM is None:
        try:
            refresh_hk_board_lots(force=False)
        except Exception as exc:
            logger.warning("Could not load HKEX Chinese name cache: %s", exc)
            _NAMES_MEM = {}
    return _NAMES_MEM.get(yf_ticker.upper())
