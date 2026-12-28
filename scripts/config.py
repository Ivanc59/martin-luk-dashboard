from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env")


def _get_bool(name: str, default: bool) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "y", "on"}


@dataclass
class Config:
    # Account & Risk (Martin Luk 2026 video: 0.3% risk per trade)
    account_equity_usd: float = field(
        default_factory=lambda: float(os.getenv("ACCOUNT_EQUITY_USD", "50000"))
    )
    risk_per_trade_pct: float = field(
        default_factory=lambda: float(os.getenv("RISK_PER_TRADE_PCT", "0.3"))
    )
    max_position_pct: float = field(
        default_factory=lambda: float(os.getenv("MAX_POSITION_PCT", "35.0"))
    )
    usd_to_hkd_fallback: float = field(
        default_factory=lambda: float(os.getenv("USD_TO_HKD_FALLBACK", "7.78"))
    )

    # Scan scope
    scan_direction: str = field(
        default_factory=lambda: os.getenv("SCAN_DIRECTION", "both").strip().lower()
    )
    markets: list[str] = field(
        default_factory=lambda: [
            m.strip().upper()
            for m in os.getenv("MARKETS", "US,HK").split(",")
            if m.strip()
        ]
    )

    # US liquidity / volatility floors (filter out noisy low-price micro-caps)
    us_min_price: float = field(
        default_factory=lambda: float(os.getenv("US_MIN_PRICE", "8.0"))
    )
    us_min_dollar_vol: float = field(
        default_factory=lambda: float(os.getenv("US_MIN_DOLLAR_VOL", "100000000"))
    )
    us_top_shelf_dollar_vol: float = field(
        default_factory=lambda: float(
            os.getenv("US_TOP_SHELF_DOLLAR_VOL", "500000000")
        )
    )
    us_min_adr_pct: float = field(
        default_factory=lambda: float(os.getenv("US_MIN_ADR_PCT", "3.5"))
    )

    # HK liquidity / volatility floors (filter out wide-tick penny stocks < HK$2)
    hk_min_price: float = field(
        default_factory=lambda: float(os.getenv("HK_MIN_PRICE", "2.0"))
    )
    hk_min_turnover_hkd: float = field(
        default_factory=lambda: float(os.getenv("HK_MIN_TURNOVER_HKD", "80000000"))
    )
    hk_top_shelf_turnover_hkd: float = field(
        default_factory=lambda: float(
            os.getenv("HK_TOP_SHELF_TURNOVER_HKD", "500000000")
        )
    )
    hk_min_adr_pct: float = field(
        default_factory=lambda: float(os.getenv("HK_MIN_ADR_PCT", "2.8"))
    )

    # Stop distance guardrails
    max_stop_pct: float = field(
        default_factory=lambda: float(os.getenv("MAX_STOP_PCT", "3.5"))
    )
    ideal_stop_pct: float = field(
        default_factory=lambda: float(os.getenv("IDEAL_STOP_PCT", "2.5"))
    )
    min_stop_pct: float = field(
        default_factory=lambda: float(os.getenv("MIN_STOP_PCT", "0.5"))
    )

    use_intraday: bool = field(default_factory=lambda: _get_bool("USE_INTRADAY", True))
    us_max_candidates: int = field(
        default_factory=lambda: int(os.getenv("US_MAX_CANDIDATES", "80"))
    )
    hk_max_candidates: int = field(
        default_factory=lambda: int(os.getenv("HK_MAX_CANDIDATES", "60"))
    )

    # Twilio WhatsApp settings
    twilio_account_sid: str = field(
        default_factory=lambda: os.getenv("TWILIO_ACCOUNT_SID", "").strip()
    )
    twilio_auth_token: str = field(
        default_factory=lambda: os.getenv("TWILIO_AUTH_TOKEN", "").strip()
    )
    twilio_whatsapp_from: str = field(
        default_factory=lambda: os.getenv(
            "TWILIO_WHATSAPP_FROM", "whatsapp:+14155238886"
        ).strip()
    )
    twilio_whatsapp_to: str = field(
        default_factory=lambda: os.getenv("TWILIO_WHATSAPP_TO", "").strip()
    )
    dry_run: bool = field(default_factory=lambda: _get_bool("DRY_RUN", True))
    alert_cooldown_hours: float = field(
        default_factory=lambda: float(os.getenv("ALERT_COOLDOWN_HOURS", "6"))
    )

    # Storage paths
    state_db_path: Path = BASE_DIR / "alerts_state.db"
    output_dir: Path = BASE_DIR / "reports"

    def risk_amount_usd(self) -> float:
        return self.account_equity_usd * (self.risk_per_trade_pct / 100.0)
