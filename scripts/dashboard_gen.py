from __future__ import annotations

import json
import logging
from datetime import datetime
from pathlib import Path
from typing import Any

import pytz

from config import Config

logger = logging.getLogger(__name__)

ARTIFACT_DASHBOARD_PATH = Path(
    "/home/antigravity/.gemini/jetski/brain/v1/default/jetski_remote_agents_3p_devbox/"
    "864f5787-3b01-46e2-b5fa-85167fbe98e8/martin_luk_dashboard.html"
)


def _compact_signals(raw_signals: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for s in raw_signals:
        out.append(
            {
                "m": s["market"],
                "t": s["yf_ticker"],
                "n": s["name"],
                "d": s["direction"],
                "st": s["setup_type"],
                "c": s["confidence"],
                "e": round(float(s["entry_price"]), 3),
                "sl": round(float(s["stop_price"]), 3),
                "sp": round(float(s["stop_pct"]), 2),
                "t3": round(float(s["target_3r"]), 3),
                "t5": round(float(s["target_5r"]), 3),
                "cur": s["currency"],
                "sh": int(s["shares"]),
                "pv": round(float(s["position_value_local"]), 2),
                "pu": round(float(s["position_value_usd"]), 2),
                "pp": round(float(s["position_pct_equity"]), 1),
                "ln": s.get("lot_note", ""),
                "adr": round(float(s["adr_pct"]), 2),
                "rv": round(float(s["rel_vol"]), 2),
                "e9": round(float(s["ema9"]), 3),
                "e21": round(float(s["ema21"]), 3),
                "e50": round(float(s["ema50"]), 3),
                "tf": s.get("trigger_tf", "Daily"),
                "rg": s.get("regime_note", ""),
            }
        )
    return out


def _render_html(
    cfg: Config,
    compact_sigs: list[dict[str, Any]],
    bt: dict[str, Any],
    updated_hkt: str,
    us_regime: str,
    hk_regime: str,
    review: dict[str, Any] | None = None,
    market_flow: dict[str, Any] | None = None,
    autopsy: dict[str, Any] | None = None,
) -> str:
    sigs_json = json.dumps(compact_sigs, ensure_ascii=False)
    curve_raw = bt.get("equity_curve", [])
    curve_pts = [
        [p["date"], round(float(p["equity"])), round(float(p["cum_r"]), 2)]
        for p in curve_raw
    ]
    curve_json = json.dumps(curve_pts, ensure_ascii=False)

    ap = autopsy or {}
    ap_sum = ap.get("summary", {})
    ap_has = bool(ap.get("holding_buckets"))
    ap_json = json.dumps(ap, ensure_ascii=False)

    mf = market_flow or {}
    mf_items = mf.get("items", [])
    mf_guide = mf.get("guidance", {})
    flow_cards_html = ""
    for item in mf_items:
        cmf_val = float(item.get("cmf20", 0.0))
        cmf_cls = "text-[var(--success)]" if cmf_val > 0.05 else ("text-[var(--error)]" if cmf_val < -0.05 else "text-[var(--muted-foreground)]")
        chg_val = float(item.get("change_pct", 0.0))
        chg_cls = "text-[var(--success)]" if chg_val >= 0 else "text-[var(--error)]"
        ratio_txt = f"｜量比 {item['flow_ratio_5d']:.1f}x" if item.get("flow_ratio_5d") else ""
        flow_cards_html += (
            f"<div class=\"p-2.5 rounded-lg bg-[var(--background)] border border-[var(--border)] text-xs\">"
            f"<div class=\"flex justify-between items-center gap-1\">"
            f"<span class=\"font-semibold\">{item['symbol']}</span>"
            f"<span class=\"{chg_cls} font-mono tabular-nums\">{'+' if chg_val >= 0 else ''}{chg_val:.2f}%</span>"
            f"</div>"
            f"<div class=\"text-[var(--muted-foreground)] mt-0.5\">{item['label']} ｜ {item['trend']}</div>"
            f"<div class=\"mt-1 font-mono tabular-nums {cmf_cls}\">CMF {cmf_val:+.3f} ({item['flow_status']}){ratio_txt}</div>"
            f"</div>"
        )
    flow_strip_html = ""
    if mf_items:
        flow_strip_html = (
            f"<section class=\"bg-[var(--card)] border border-[var(--border)] rounded-xl p-3 sm:p-4 space-y-2.5\">"
            f"<div class=\"flex flex-wrap items-center justify-between gap-2 text-xs\">"
            f"<span class=\"font-semibold\">大市資金流向 & 多空配合指引（CMF20 + 5日多空量比）</span>"
            f"<span class=\"text-[var(--muted-foreground)]\">美股：{mf_guide.get('US', '—')} ｜ 港股：{mf_guide.get('HK', '—')}</span>"
            f"</div>"
            f"<div class=\"grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-6 gap-2\">{flow_cards_html}</div>"
            f"</section>"
        )

    rev = review or {}
    rev_sum = rev.get("summary", {})
    rev_items = rev.get("items", [])
    rev_json = json.dumps(rev_items, ensure_ascii=False)
    rev_date = rev.get("review_date", "2026-12-22")
    rev_strict_r = float(rev_sum.get("strict_total_r", 0.0))
    rev_hold_r = float(rev_sum.get("hold_total_r", 0.0))
    rev_saved_r = float(rev_sum.get("stop_saved_r", 0.0))
    rev_wr = float(rev_sum.get("win_rate_pct", 0.0))
    rev_eq_ret = float(rev_sum.get("equity_return_pct", 0.0))
    rev_hk_r = float(rev_sum.get("hk_strict_r", 0.0))
    rev_us_r = float(rev_sum.get("us_strict_r", 0.0))
    rev_tab_label = f"琴日戰績覆盤 ({'+' if rev_strict_r >= 0 else ''}{rev_strict_r:.2f}R)"

    total_trades = bt.get("total_trades", 0)
    win_rate = bt.get("win_rate_pct", 0)
    total_r = bt.get("total_r", 0)
    pf = bt.get("profit_factor", 0)
    max_dd = bt.get("max_drawdown_pct", 0)
    net_ret = bt.get("net_return_pct", 0)
    final_eq = round(float(bt.get("final_equity_usd", cfg.account_equity_usd)))
    total_r_str = f"{'+' if total_r >= 0 else ''}{total_r:.2f}R"
    net_ret_str = f"{'+' if net_ret >= 0 else ''}{net_ret:.1f}%"

    setup_rows_html = ""
    for row in bt.get("by_setup", []):
        r_val = float(row.get("total_r", 0))
        r_cls = "text-[var(--success)] font-semibold" if r_val >= 0 else "text-[var(--error)]"
        avg_r = float(row.get("avg_r", 0))
        setup_rows_html += (
            f"<tr>"
            f"<td class=\"py-2 font-medium\">{row['setup_type']}</td>"
            f"<td class=\"text-right py-2 tabular-nums\">{row['count']}</td>"
            f"<td class=\"text-right py-2 tabular-nums\">{row['win_rate_pct']}%</td>"
            f"<td class=\"text-right py-2 tabular-nums {r_cls}\">{'+' if r_val >= 0 else ''}{r_val:.2f}R</td>"
            f"<td class=\"text-right py-2 tabular-nums\">{'+' if avg_r >= 0 else ''}{avg_r:.2f}R</td>"
            f"<td class=\"text-right py-2 tabular-nums\">{row['profit_factor']:.2f}</td>"
            f"</tr>"
        )

    us_bt = bt.get("by_market", {}).get("US", {"count": 0, "win_rate_pct": 0, "total_r": 0, "avg_r": 0})
    hk_bt = bt.get("by_market", {}).get("HK", {"count": 0, "win_rate_pct": 0, "total_r": 0, "avg_r": 0})

    risk_usd = int(round(cfg.risk_amount_usd()))
    equity_usd = int(round(cfg.account_equity_usd))

    return f"""<!DOCTYPE html>
<html lang="zh-Hant">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>Martin Luk 2026 美港股策略看板</title>
  <script src="https://www.gstatic.com/antigravity/web/dev/tailwindcss.min.js"></script>
</head>
<body class="bg-[var(--background)] text-[var(--foreground)] antialiased">
  <div class="max-w-7xl mx-auto p-4 sm:p-6 space-y-5">

    <header class="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3 pb-4 border-b border-[var(--border)]">
      <div>
        <h1 class="text-xl sm:text-2xl font-bold tracking-tight">Martin Luk 2026 美港股策略看板</h1>
        <p class="text-xs sm:text-sm text-[var(--muted-foreground)] mt-1">
          本金 USD ${equity_usd:,} ｜ 單筆風險 {cfg.risk_per_trade_pct}% (USD ${risk_usd:,}) ｜ 單股上限 {cfg.max_position_pct:.0f}% ｜ 最後自動更新：<span class="font-mono">{updated_hkt}</span>
        </p>
      </div>
      <div class="flex flex-wrap gap-2 text-xs">
        <span class="px-2.5 py-1 rounded-full bg-[var(--card)] border border-[var(--border)]">
          美股大市：<strong>{us_regime}</strong>
        </span>
        <span class="px-2.5 py-1 rounded-full bg-[var(--card)] border border-[var(--border)]">
          港股大市：<strong>{hk_regime}</strong>
        </span>
      </div>
    </header>

    {flow_strip_html}

    <nav class="flex gap-2 overflow-x-auto whitespace-nowrap border-b border-[var(--border)] pb-2">
      <button onclick="switchTab('signals')" id="tab-signals" class="tab-btn px-4 py-2 rounded-lg text-sm font-medium bg-[var(--primary)] text-[var(--primary-foreground)]">
        即時訊號 ({len(compact_sigs)})
      </button>
      <button onclick="switchTab('review')" id="tab-review" class="tab-btn px-4 py-2 rounded-lg text-sm font-medium bg-[var(--card)] text-[var(--foreground)] border border-[var(--border)]">
        {rev_tab_label}
      </button>
      <button onclick="switchTab('backtest')" id="tab-backtest" class="tab-btn px-4 py-2 rounded-lg text-sm font-medium bg-[var(--card)] text-[var(--foreground)] border border-[var(--border)]">
        1年歷史回測 ({total_r_str})
      </button>
      <button onclick="switchTab('autopsy')" id="tab-autopsy" class="tab-btn px-4 py-2 rounded-lg text-sm font-medium bg-[var(--card)] text-[var(--foreground)] border border-[var(--border)]">
        富途帳戶體檢
      </button>
      <button onclick="switchTab('calc')" id="tab-calc" class="tab-btn px-4 py-2 rounded-lg text-sm font-medium bg-[var(--card)] text-[var(--foreground)] border border-[var(--border)]">
        倉位計算機
      </button>
    </nav>

    <section id="panel-signals" class="space-y-4">
      <div class="bg-[var(--card)] border border-[var(--border)] rounded-xl p-3 sm:p-4 flex flex-col lg:flex-row gap-3 lg:items-center lg:justify-between">
        <div class="flex flex-wrap gap-2 items-center">
          <div class="flex rounded-lg overflow-hidden border border-[var(--border)] text-xs">
            <button onclick="setFilter('market','ALL')" data-mkt="ALL" class="mkt-btn px-3 py-1.5 bg-[var(--primary)] text-[var(--primary-foreground)]">全部市場</button>
            <button onclick="setFilter('market','US')" data-mkt="US" class="mkt-btn px-3 py-1.5 bg-[var(--card)] text-[var(--foreground)]">美股 US</button>
            <button onclick="setFilter('market','HK')" data-mkt="HK" class="mkt-btn px-3 py-1.5 bg-[var(--card)] text-[var(--foreground)]">港股 HK</button>
          </div>
          <div class="flex rounded-lg overflow-hidden border border-[var(--border)] text-xs">
            <button onclick="setFilter('dir','ALL')" data-dir="ALL" class="dir-btn px-3 py-1.5 bg-[var(--primary)] text-[var(--primary-foreground)]">雙向</button>
            <button onclick="setFilter('dir','LONG')" data-dir="LONG" class="dir-btn px-3 py-1.5 bg-[var(--card)] text-[var(--foreground)]">做多 LONG</button>
            <button onclick="setFilter('dir','SHORT')" data-dir="SHORT" class="dir-btn px-3 py-1.5 bg-[var(--card)] text-[var(--foreground)]">做空 SHORT</button>
          </div>
        </div>
        <div class="flex flex-wrap gap-2 items-center">
          <input id="search-input" type="text" placeholder="搜尋股票代碼或名稱..." oninput="renderSignals()"
            class="px-3 py-1.5 rounded-lg text-xs bg-[var(--background)] border border-[var(--border)] text-[var(--foreground)] placeholder-[var(--placeholder)] min-w-[180px]" />
          <select id="sort-select" onchange="renderSignals()"
            class="px-3 py-1.5 rounded-lg text-xs bg-[var(--background)] border border-[var(--border)] text-[var(--foreground)]">
            <option value="score">排序：評分最高</option>
            <option value="stop">排序：止蝕最窄</option>
            <option value="adr">排序：ADR 最高</option>
            <option value="pos">排序：部位佔比</option>
          </select>
        </div>
      </div>

      <div class="grid grid-cols-2 sm:grid-cols-4 gap-3 text-xs">
        <div class="bg-[var(--card)] border border-[var(--border)] rounded-xl p-3">
          <div class="text-[var(--muted-foreground)]">篩選後訊號</div>
          <div id="kpi-count" class="text-xl font-bold tabular-nums mt-1">{len(compact_sigs)}</div>
        </div>
        <div class="bg-[var(--card)] border border-[var(--border)] rounded-xl p-3">
          <div class="text-[var(--muted-foreground)]">做多 / 做空</div>
          <div id="kpi-split" class="text-xl font-bold tabular-nums mt-1">-</div>
        </div>
        <div class="bg-[var(--card)] border border-[var(--border)] rounded-xl p-3">
          <div class="text-[var(--muted-foreground)]">平均止蝕距離</div>
          <div id="kpi-stop" class="text-xl font-bold tabular-nums mt-1">-</div>
        </div>
        <div class="bg-[var(--card)] border border-[var(--border)] rounded-xl p-3">
          <div class="text-[var(--muted-foreground)]">單筆最大風險</div>
          <div class="text-xl font-bold tabular-nums mt-1 text-[var(--error)]">USD ${risk_usd:,}</div>
        </div>
      </div>

      <div class="grid grid-cols-1 xl:grid-cols-3 gap-4 items-start">
        <div class="xl:col-span-2 bg-[var(--card)] border border-[var(--border)] rounded-xl overflow-hidden">
          <div class="overflow-x-auto">
            <table class="w-full text-xs">
              <thead class="bg-[var(--sidebar)] text-[var(--muted-foreground)] border-b border-[var(--border)]">
                <tr>
                  <th class="text-left px-3 py-2.5 font-medium">股票</th>
                  <th class="text-left px-2 py-2.5 font-medium">方向</th>
                  <th class="text-right px-2 py-2.5 font-medium">評分</th>
                  <th class="text-right px-2 py-2.5 font-medium">入場價</th>
                  <th class="text-right px-2 py-2.5 font-medium">止蝕價</th>
                  <th class="text-right px-2 py-2.5 font-medium">部位 (股)</th>
                  <th class="text-right px-3 py-2.5 font-medium">佔比</th>
                </tr>
              </thead>
              <tbody id="signals-tbody" class="divide-y divide-[var(--border)]"></tbody>
            </table>
          </div>
        </div>
        <div id="detail-panel" class="bg-[var(--card)] border border-[var(--border)] rounded-xl p-4 space-y-3">
          <p class="text-xs text-[var(--muted-foreground)]">點擊左側任何一隻股票，查看完整 3R/5R 盈虧比、港股真實每手股數、均線結構同複製 WhatsApp 訊息。</p>
        </div>
      </div>
    </section>

    <section id="panel-backtest" class="hidden space-y-4">
      <div class="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-6 gap-3 text-xs">
        <div class="bg-[var(--card)] border border-[var(--border)] rounded-xl p-3">
          <div class="text-[var(--muted-foreground)]">總交易次數</div>
          <div class="text-lg font-bold tabular-nums mt-1">{total_trades}</div>
        </div>
        <div class="bg-[var(--card)] border border-[var(--border)] rounded-xl p-3">
          <div class="text-[var(--muted-foreground)]">勝率</div>
          <div class="text-lg font-bold tabular-nums mt-1">{win_rate}%</div>
        </div>
        <div class="bg-[var(--card)] border border-[var(--border)] rounded-xl p-3">
          <div class="text-[var(--muted-foreground)]">累積 R 值</div>
          <div class="text-lg font-bold tabular-nums mt-1 text-[var(--success)]">{total_r_str}</div>
        </div>
        <div class="bg-[var(--card)] border border-[var(--border)] rounded-xl p-3">
          <div class="text-[var(--muted-foreground)]">獲利因子 (PF)</div>
          <div class="text-lg font-bold tabular-nums mt-1">{pf}</div>
        </div>
        <div class="bg-[var(--card)] border border-[var(--border)] rounded-xl p-3">
          <div class="text-[var(--muted-foreground)]">最大回撤</div>
          <div class="text-lg font-bold tabular-nums mt-1 text-[var(--error)]">{max_dd}%</div>
        </div>
        <div class="bg-[var(--card)] border border-[var(--border)] rounded-xl p-3">
          <div class="text-[var(--muted-foreground)]">帳戶淨回報</div>
          <div class="text-lg font-bold tabular-nums mt-1 text-[var(--success)]">{net_ret_str}</div>
        </div>
      </div>

      <div class="bg-[var(--card)] border border-[var(--border)] rounded-xl p-4 space-y-2">
        <div class="flex flex-wrap items-center justify-between gap-2">
          <div>
            <h2 class="text-sm font-semibold">1 年資金曲線（USD $50,000 → ${final_eq:,}）</h2>
            <p class="text-xs text-[var(--muted-foreground)]">出場規則：+3R 減倉 15% 並移止蝕至成本價，85% 以日線 9 EMA 收盤移動止盈（扣除 0.05R 滑點）</p>
          </div>
          <span id="bt-hover" class="text-xs font-mono tabular-nums text-[var(--muted-foreground)]">移動滑鼠睇數值</span>
        </div>
        <div id="equity-chart" class="w-full overflow-x-auto"></div>
      </div>

      <div class="grid grid-cols-1 lg:grid-cols-2 gap-4">
        <div class="bg-[var(--card)] border border-[var(--border)] rounded-xl p-4 space-y-3">
          <h3 class="text-sm font-semibold">按策略型態表現</h3>
          <div class="overflow-x-auto">
            <table class="w-full text-xs">
              <thead class="text-[var(--muted-foreground)] border-b border-[var(--border)]">
                <tr>
                  <th class="text-left py-2">型態</th>
                  <th class="text-right py-2">次數</th>
                  <th class="text-right py-2">勝率</th>
                  <th class="text-right py-2">總 R</th>
                  <th class="text-right py-2">平均 R</th>
                  <th class="text-right py-2">PF</th>
                </tr>
              </thead>
              <tbody class="divide-y divide-[var(--border)]">{setup_rows_html}</tbody>
            </table>
          </div>
        </div>

        <div class="bg-[var(--card)] border border-[var(--border)] rounded-xl p-4 space-y-3">
          <h3 class="text-sm font-semibold">按市場表現</h3>
          <div class="grid grid-cols-2 gap-3 text-xs">
            <div class="p-3 rounded-lg bg-[var(--background)] border border-[var(--border)] space-y-1">
              <div class="font-semibold">美股 (US)</div>
              <div class="text-[var(--muted-foreground)]">次數：<span class="text-[var(--foreground)] font-mono">{us_bt['count']}</span></div>
              <div class="text-[var(--muted-foreground)]">勝率：<span class="text-[var(--foreground)] font-mono">{us_bt['win_rate_pct']}%</span></div>
              <div class="text-[var(--muted-foreground)]">總 R：<span class="text-[var(--success)] font-mono font-semibold">+{us_bt['total_r']}R</span></div>
              <div class="text-[var(--muted-foreground)]">平均 R：<span class="text-[var(--foreground)] font-mono">+{us_bt['avg_r']}R</span></div>
            </div>
            <div class="p-3 rounded-lg bg-[var(--background)] border border-[var(--border)] space-y-1">
              <div class="font-semibold">港股 (HK)</div>
              <div class="text-[var(--muted-foreground)]">次數：<span class="text-[var(--foreground)] font-mono">{hk_bt['count']}</span></div>
              <div class="text-[var(--muted-foreground)]">勝率：<span class="text-[var(--foreground)] font-mono">{hk_bt['win_rate_pct']}%</span></div>
              <div class="text-[var(--muted-foreground)]">總 R：<span class="text-[var(--success)] font-mono font-semibold">+{hk_bt['total_r']}R</span></div>
              <div class="text-[var(--muted-foreground)]">平均 R：<span class="text-[var(--foreground)] font-mono">+{hk_bt['avg_r']}R</span></div>
            </div>
          </div>
          <p class="text-xs text-[var(--muted-foreground)]">回測更新時間：{bt.get('generated_at', updated_hkt)}</p>
        </div>
      </div>
    </section>

    <section id="panel-calc" class="hidden">
      <div class="max-w-2xl bg-[var(--card)] border border-[var(--border)] rounded-xl p-5 space-y-4">
        <h2 class="text-base font-semibold">Martin Luk 緊止蝕倉位計算機</h2>
        <div class="grid grid-cols-1 sm:grid-cols-2 gap-3 text-xs">
          <label class="space-y-1">
            <span class="text-[var(--muted-foreground)]">帳戶本金 (USD)</span>
            <input id="c-eq" type="number" value="{equity_usd}" oninput="calcPos()" class="w-full px-3 py-2 rounded-lg bg-[var(--background)] border border-[var(--border)]" />
          </label>
          <label class="space-y-1">
            <span class="text-[var(--muted-foreground)]">單筆風險百分比 (%)</span>
            <input id="c-risk" type="number" step="0.05" value="{cfg.risk_per_trade_pct}" oninput="calcPos()" class="w-full px-3 py-2 rounded-lg bg-[var(--background)] border border-[var(--border)]" />
          </label>
          <label class="space-y-1">
            <span class="text-[var(--muted-foreground)]">市場 / 幣別</span>
            <select id="c-mkt" onchange="calcPos()" class="w-full px-3 py-2 rounded-lg bg-[var(--background)] border border-[var(--border)]">
              <option value="US">美股 (USD)</option>
              <option value="HK">港股 (HKD，匯率 7.83)</option>
            </select>
          </label>
          <label class="space-y-1">
            <span class="text-[var(--muted-foreground)]">每手股數（美股填 1）</span>
            <input id="c-lot" type="number" value="1" oninput="calcPos()" class="w-full px-3 py-2 rounded-lg bg-[var(--background)] border border-[var(--border)]" />
          </label>
          <label class="space-y-1">
            <span class="text-[var(--muted-foreground)]">入場價</span>
            <input id="c-entry" type="number" step="0.01" value="150" oninput="calcPos()" class="w-full px-3 py-2 rounded-lg bg-[var(--background)] border border-[var(--border)]" />
          </label>
          <label class="space-y-1">
            <span class="text-[var(--muted-foreground)]">止蝕價</span>
            <input id="c-stop" type="number" step="0.01" value="148.2" oninput="calcPos()" class="w-full px-3 py-2 rounded-lg bg-[var(--background)] border border-[var(--border)]" />
          </label>
        </div>
        <div id="calc-out" class="p-4 rounded-xl bg-[var(--background)] border border-[var(--border)] grid grid-cols-2 sm:grid-cols-4 gap-3 text-xs"></div>
      </div>
    </section>

    <section id="panel-review" class="hidden space-y-4">
      <div class="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-6 gap-3 text-xs">
        <div class="bg-[var(--card)] border border-[var(--border)] rounded-xl p-3">
          <div class="text-[var(--muted-foreground)]">嚴守止蝕 總 R</div>
          <div class="text-lg font-bold tabular-nums mt-1 text-[var(--success)]">{'+' if rev_strict_r >= 0 else ''}{rev_strict_r:.2f}R</div>
        </div>
        <div class="bg-[var(--card)] border border-[var(--border)] rounded-xl p-3">
          <div class="text-[var(--muted-foreground)]">唔止蝕（死扛）</div>
          <div class="text-lg font-bold tabular-nums mt-1 text-[var(--error)]">{rev_hold_r:.2f}R</div>
        </div>
        <div class="bg-[var(--card)] border border-[var(--border)] rounded-xl p-3">
          <div class="text-[var(--muted-foreground)]">止蝕保護差額</div>
          <div class="text-lg font-bold tabular-nums mt-1 text-[var(--primary)]">+{rev_saved_r:.2f}R</div>
        </div>
        <div class="bg-[var(--card)] border border-[var(--border)] rounded-xl p-3">
          <div class="text-[var(--muted-foreground)]">勝率 / 單日回報</div>
          <div class="text-lg font-bold tabular-nums mt-1">{rev_wr:.1f}% <span class="text-xs text-[var(--success)]">(+{rev_eq_ret:.2f}%)</span></div>
        </div>
        <div class="bg-[var(--card)] border border-[var(--border)] rounded-xl p-3">
          <div class="text-[var(--muted-foreground)]">港股精選 Top 10</div>
          <div class="text-lg font-bold tabular-nums mt-1 text-[var(--success)]">{'+' if rev_hk_r >= 0 else ''}{rev_hk_r:.2f}R</div>
        </div>
        <div class="bg-[var(--card)] border border-[var(--border)] rounded-xl p-3">
          <div class="text-[var(--muted-foreground)]">美股精選 Top 9</div>
          <div class="text-lg font-bold tabular-nums mt-1 text-[var(--success)]">{'+' if rev_us_r >= 0 else ''}{rev_us_r:.2f}R</div>
        </div>
      </div>

      <div class="bg-[var(--card)] border border-[var(--border)] rounded-xl p-3 sm:p-4 flex flex-wrap items-center justify-between gap-2 text-xs">
        <div class="flex flex-wrap gap-2">
          <button onclick="setReviewFilter('ALL')" data-rf="ALL" class="rf-btn px-3 py-1.5 rounded-lg bg-[var(--primary)] text-[var(--primary-foreground)]">全部 ({len(rev_items)})</button>
          <button onclick="setReviewFilter('HK')" data-rf="HK" class="rf-btn px-3 py-1.5 rounded-lg bg-[var(--background)] border border-[var(--border)]">港股 (10)</button>
          <button onclick="setReviewFilter('US')" data-rf="US" class="rf-btn px-3 py-1.5 rounded-lg bg-[var(--background)] border border-[var(--border)]">美股 (9)</button>
          <button onclick="setReviewFilter('3R')" data-rf="3R" class="rf-btn px-3 py-1.5 rounded-lg bg-[var(--background)] border border-[var(--border)]">已達 3R+</button>
          <button onclick="setReviewFilter('STOP')" data-rf="STOP" class="rf-btn px-3 py-1.5 rounded-lg bg-[var(--background)] border border-[var(--border)]">止蝕避險</button>
        </div>
        <span class="text-[var(--muted-foreground)]">覆盤日期：{rev_date}（港股 14:00 HKT 後 15m K 線｜美股完整交易日，零未來函數）</span>
      </div>

      <div class="bg-[var(--card)] border border-[var(--border)] rounded-xl overflow-hidden">
        <div class="overflow-x-auto">
          <table class="w-full text-xs">
            <thead class="bg-[var(--sidebar)] text-[var(--muted-foreground)] border-b border-[var(--border)]">
              <tr>
                <th class="text-left px-3 py-2.5 font-medium">股票</th>
                <th class="text-left px-2 py-2.5 font-medium">方向</th>
                <th class="text-right px-2 py-2.5 font-medium">入場 → 收市</th>
                <th class="text-right px-2 py-2.5 font-medium">嚴守止蝕 R</th>
                <th class="text-left px-2 py-2.5 font-medium min-w-[140px]">R 值表現條</th>
                <th class="text-right px-2 py-2.5 font-medium">盤中最佳 R</th>
                <th class="text-right px-3 py-2.5 font-medium">狀態 / 避險</th>
              </tr>
            </thead>
            <tbody id="review-tbody" class="divide-y divide-[var(--border)]"></tbody>
          </table>
        </div>
      </div>
    </section>

    <section id="panel-autopsy" class="hidden space-y-4">
      <div id="autopsy-root" class="space-y-4"></div>
    </section>

  </div>

  <script>
    const SIGNALS = {sigs_json};
    const CURVE = {curve_json};
    const REVIEW = {rev_json};
    const AUTOPSY = {ap_json};
    let state = {{ market: 'ALL', dir: 'ALL', revFilter: 'ALL', selected: SIGNALS[0] || null }};

    function switchTab(tab) {{
      ['signals', 'review', 'backtest', 'autopsy', 'calc'].forEach(t => {{
        document.getElementById('panel-' + t).classList.toggle('hidden', t !== tab);
        const btn = document.getElementById('tab-' + t);
        btn.className = t === tab
          ? 'tab-btn px-4 py-2 rounded-lg text-sm font-medium bg-[var(--primary)] text-[var(--primary-foreground)]'
          : 'tab-btn px-4 py-2 rounded-lg text-sm font-medium bg-[var(--card)] text-[var(--foreground)] border border-[var(--border)]';
      }});
      if (tab === 'review') renderReview();
      if (tab === 'backtest') drawEquityChart();
      if (tab === 'autopsy') renderAutopsy();
      if (tab === 'calc') calcPos();
    }}

    function renderAutopsy() {{
      const root = document.getElementById('autopsy-root');
      if (!root) return;
      if (!AUTOPSY || !AUTOPSY.holding_buckets) {{
        root.innerHTML = '<div class="bg-[var(--card)] border border-[var(--border)] rounded-xl p-4 text-xs text-[var(--muted-foreground)]">暫無帳戶體檢數據</div>';
        return;
      }}
      const s = AUTOPSY.summary;
      const fmt = v => (v >= 0 ? '+' : '') + Math.round(v).toLocaleString();
      const cls = v => v >= 0 ? 'text-[var(--success)] font-semibold' : 'text-[var(--error)] font-semibold';
      const bucketsHtml = AUTOPSY.holding_buckets.map(b => `
        <tr class="hover:bg-[var(--background)]">
          <td class="py-2 px-3 font-medium">${{b.label}}</td>
          <td class="py-2 px-2 text-right font-mono">${{b.hk_n}}</td>
          <td class="py-2 px-2 text-right font-mono">${{b.hk_wr}}%</td>
          <td class="py-2 px-2 text-right font-mono ${{cls(b.hk_net)}}">HKD ${{fmt(b.hk_net)}}</td>
          <td class="py-2 px-2 text-right font-mono">${{b.us_n}}</td>
          <td class="py-2 px-2 text-right font-mono">${{b.us_wr}}%</td>
          <td class="py-2 px-3 text-right font-mono ${{cls(b.us_net)}}">USD ${{fmt(b.us_net)}}</td>
        </tr>`).join('');
      const maxHkAbs = Math.max(...AUTOPSY.monthly_hk.map(x => Math.abs(x.net)), 1);
      const hkMonthsHtml = AUTOPSY.monthly_hk.map(x => {{
        const pct = Math.max(4, Math.round(Math.abs(x.net) / maxHkAbs * 100));
        const barCls = x.net >= 0 ? 'bg-[var(--success)]' : 'bg-[var(--error)]';
        return `<div class="space-y-1 text-xs">
          <div class="flex justify-between font-mono"><span>${{x.m}} (${{x.n}}筆 / 勝${{x.wr}}%)</span><span class="${{cls(x.net)}}">HKD ${{fmt(x.net)}}</span></div>
          <div class="h-2 bg-[var(--background)] rounded overflow-hidden"><div style="width:${{pct}}%" class="h-full ${{barCls}}"></div></div>
        </div>`;
      }}).join('');
      root.innerHTML = `
        <div class="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-6 gap-3 text-xs">
          <div class="bg-[var(--card)] border border-[var(--border)] rounded-xl p-3"><div class="text-[var(--muted-foreground)]">港股淨盈虧</div><div class="text-lg font-bold tabular-nums mt-1 text-[var(--success)]">+$${{Math.round(s.hk_net).toLocaleString()}}</div></div>
          <div class="bg-[var(--card)] border border-[var(--border)] rounded-xl p-3"><div class="text-[var(--muted-foreground)]">美股淨盈虧(拆股修正)</div><div class="text-lg font-bold tabular-nums mt-1 text-[var(--error)]">-$${{Math.abs(Math.round(s.us_net_adj)).toLocaleString()}}</div></div>
          <div class="bg-[var(--card)] border border-[var(--border)] rounded-xl p-3"><div class="text-[var(--muted-foreground)]">總手續費(約HKD)</div><div class="text-lg font-bold tabular-nums mt-1 text-[var(--error)]">$${{s.total_fee_hkd_est.toLocaleString()}}</div></div>
          <div class="bg-[var(--card)] border border-[var(--border)] rounded-xl p-3"><div class="text-[var(--muted-foreground)]">掛止損單比例</div><div class="text-lg font-bold tabular-nums mt-1">${{AUTOPSY.stop_order_pct}}%</div></div>
          <div class="bg-[var(--card)] border border-[var(--border)] rounded-xl p-3"><div class="text-[var(--muted-foreground)]">港股盈虧比</div><div class="text-lg font-bold tabular-nums mt-1 text-[var(--success)]">${{s.hk_payoff}}</div></div>
          <div class="bg-[var(--card)] border border-[var(--border)] rounded-xl p-3"><div class="text-[var(--muted-foreground)]">過度交易日(≥15筆)</div><div class="text-lg font-bold tabular-nums mt-1 text-[var(--warning)]">${{AUTOPSY.overtrading_days}} 日</div></div>
        </div>
        <div class="bg-[var(--card)] border border-[var(--border)] rounded-xl overflow-hidden">
          <div class="p-3 sm:p-4 border-b border-[var(--border)] text-xs flex flex-wrap justify-between gap-2">
            <span class="font-semibold">持倉時間 vs 盈虧拆解（關鍵發現：&lt;3日短炒係最大出血口！）</span>
            <span class="text-[var(--muted-foreground)]">${{AUTOPSY.note}}</span>
          </div>
          <div class="overflow-x-auto">
            <table class="w-full text-xs">
              <thead class="bg-[var(--sidebar)] text-[var(--muted-foreground)] border-b border-[var(--border)]">
                <tr><th class="text-left py-2 px-3">持倉時間</th><th class="text-right py-2 px-2">港股筆數</th><th class="text-right py-2 px-2">港股勝率</th><th class="text-right py-2 px-2">港股淨盈虧</th><th class="text-right py-2 px-2">美股筆數</th><th class="text-right py-2 px-2">美股勝率</th><th class="text-right py-2 px-3">美股淨盈虧</th></tr>
              </thead>
              <tbody class="divide-y divide-[var(--border)]">${{bucketsHtml}}</tbody>
            </table>
          </div>
        </div>
        <div class="grid grid-cols-1 lg:grid-cols-2 gap-4">
          <div class="bg-[var(--card)] border border-[var(--border)] rounded-xl p-4 space-y-2.5">
            <h3 class="text-sm font-semibold">港股每月淨盈虧（注意 7 月 / 9 月失控回撤）</h3>
            ${{hkMonthsHtml}}
          </div>
          <div class="bg-[var(--card)] border border-[var(--border)] rounded-xl p-4 space-y-3 text-xs">
            <h3 class="text-sm font-semibold">3 條即刻見效嘅紀律處方</h3>
            <div class="p-3 rounded-lg bg-[var(--background)] border border-[var(--border)]"><strong>1. 每日新單上限 2–3 筆</strong><br/>連輸 3 筆或單週回撤 &gt; 2% 強制減半倉並停手 2 日，杜絕 7/9 單日 36 筆嘅報復性交易。</div>
            <div class="p-3 rounded-lg bg-[var(--background)] border border-[var(--border)]"><strong>2. 停止低質素港股短炒</strong><br/>港股平均每筆費用 HKD $60.67，食走 60.3% 毛利；港股只做高確定性波段或弱反彈 SHORT。</div>
            <div class="p-3 rounded-lg bg-[var(--background)] border border-[var(--border)]"><strong>3. 100% 成交即掛硬止蝕，嚴禁溝貨</strong><br/>切斷類似鍋圈（02517）溝貨死扛 -42.85% 嘅致命大虧損。</div>
          </div>
        </div>
      `;
    }}

    function setReviewFilter(f) {{
      state.revFilter = f;
      document.querySelectorAll('.rf-btn').forEach(b => {{
        const active = b.getAttribute('data-rf') === f;
        b.className = active
          ? 'rf-btn px-3 py-1.5 rounded-lg bg-[var(--primary)] text-[var(--primary-foreground)]'
          : 'rf-btn px-3 py-1.5 rounded-lg bg-[var(--background)] border border-[var(--border)]';
      }});
      renderReview();
    }}

    function renderReview() {{
      const tbody = document.getElementById('review-tbody');
      if (!tbody) return;
      const list = REVIEW.filter(x => {{
        if (state.revFilter === 'HK') return x.m === 'HK';
        if (state.revFilter === 'US') return x.m === 'US';
        if (state.revFilter === '3R') return x.hit_3r;
        if (state.revFilter === 'STOP') return x.status === 'STOP';
        return true;
      }});
      tbody.innerHTML = list.map(x => {{
        const r = Number(x.strict_r);
        const rCls = r >= 0 ? 'text-[var(--success)] font-bold' : 'text-[var(--error)] font-bold';
        const dirBadge = x.d === 'LONG'
          ? `<span class="px-1.5 py-0.5 rounded bg-[var(--background)] border border-[var(--success)] text-[var(--success)] font-medium">LONG</span>`
          : `<span class="px-1.5 py-0.5 rounded bg-[var(--background)] border border-[var(--error)] text-[var(--error)] font-medium">SHORT</span>`;
        const pct = Math.min(100, Math.abs(r) / 3.0 * 100).toFixed(0);
        const bar = r >= 0
          ? `<div class="flex items-center"><div class="w-1/3 flex justify-end"></div><div class="w-2/3 h-2.5 bg-[var(--background)] rounded-r overflow-hidden"><div style="width:${{Math.min(100, r/2.5*100).toFixed(0)}}%" class="h-full bg-[var(--success)]"></div></div></div>`
          : `<div class="flex items-center"><div class="w-1/3 h-2.5 bg-[var(--background)] rounded-l overflow-hidden flex justify-end"><div style="width:${{pct}}%" class="h-full bg-[var(--error)]"></div></div><div class="w-2/3"></div></div>`;
        let stText = x.status === 'STOP' ? '<span class="text-[var(--error)] font-semibold">STOP (-1R)</span>' : '<span class="text-[var(--muted-foreground)]">OPEN</span>';
        if (x.hit_3r) stText = '<span class="text-[var(--success)] font-semibold">OPEN [3R+]</span>';
        if (x.status === 'STOP' && x.mtm_r < -2.0) stText += ` <span class="text-[var(--error)]">(避蝕 ${{x.mtm_r.toFixed(1)}}R)</span>`;
        return `<tr class="hover:bg-[var(--background)]">
          <td class="px-3 py-2.5"><div class="font-semibold">${{x.t}}</div><div class="text-[var(--muted-foreground)]">${{x.n}}</div></td>
          <td class="px-2 py-2.5">${{dirBadge}}</td>
          <td class="text-right px-2 py-2.5 font-mono tabular-nums">${{x.e.toFixed(2)}} → ${{x.cl.toFixed(2)}}</td>
          <td class="text-right px-2 py-2.5 font-mono tabular-nums ${{rCls}}">${{r >= 0 ? '+' : ''}}${{r.toFixed(2)}}R</td>
          <td class="px-2 py-2.5">${{bar}}</td>
          <td class="text-right px-2 py-2.5 font-mono tabular-nums">${{x.best_r >= 0 ? '+' : ''}}${{x.best_r.toFixed(2)}}R</td>
          <td class="text-right px-3 py-2.5 font-mono tabular-nums">${{stText}}</td>
        </tr>`;
      }}).join('');
    }}

    function setFilter(key, val) {{
      state[key] = val;
      const cls = key === 'market' ? '.mkt-btn' : '.dir-btn';
      const attr = key === 'market' ? 'data-mkt' : 'data-dir';
      document.querySelectorAll(cls).forEach(b => {{
        const active = b.getAttribute(attr) === val;
        b.className = (key === 'market' ? 'mkt-btn' : 'dir-btn') + ' px-3 py-1.5 ' +
          (active ? 'bg-[var(--primary)] text-[var(--primary-foreground)]' : 'bg-[var(--card)] text-[var(--foreground)]');
      }});
      renderSignals();
    }}

    function renderSignals() {{
      const q = document.getElementById('search-input').value.trim().toLowerCase();
      const sortBy = document.getElementById('sort-select').value;
      let list = SIGNALS.filter(s => {{
        if (state.market !== 'ALL' && s.m !== state.market) return false;
        if (state.dir !== 'ALL' && s.d !== state.dir) return false;
        if (q && !(s.t.toLowerCase().includes(q) || s.n.toLowerCase().includes(q))) return false;
        return true;
      }});
      list.sort((a, b) => sortBy === 'stop' ? a.sp - b.sp : sortBy === 'adr' ? b.adr - a.adr : sortBy === 'pos' ? b.pp - a.pp : b.c - a.c);
      const longs = list.filter(s => s.d === 'LONG').length;
      const avgStop = list.length ? (list.reduce((a, s) => a + s.sp, 0) / list.length).toFixed(2) : '0.00';
      document.getElementById('kpi-count').textContent = list.length;
      document.getElementById('kpi-split').innerHTML = `<span class="text-[var(--success)]">${{longs}}</span> / <span class="text-[var(--error)]">${{list.length - longs}}</span>`;
      document.getElementById('kpi-stop').textContent = `${{avgStop}}%`;
      document.getElementById('signals-tbody').innerHTML = list.map(s => {{
        const isSel = state.selected && state.selected.t === s.t;
        const badge = s.d === 'LONG'
          ? `<span class="px-1.5 py-0.5 rounded bg-[var(--background)] border border-[var(--success)] text-[var(--success)] font-medium">LONG</span>`
          : `<span class="px-1.5 py-0.5 rounded bg-[var(--background)] border border-[var(--error)] text-[var(--error)] font-medium">SHORT</span>`;
        return `<tr onclick="selectTicker('${{s.t}}')" class="cursor-pointer hover:bg-[var(--background)] ${{isSel ? 'bg-[var(--background)]' : ''}}">
          <td class="px-3 py-2.5"><div class="font-semibold">${{s.t}}</div><div class="text-[var(--muted-foreground)] truncate max-w-[140px]">${{s.n}}</div></td>
          <td class="px-2 py-2.5">${{badge}}</td>
          <td class="text-right px-2 py-2.5 font-mono tabular-nums font-semibold">${{s.c}}</td>
          <td class="text-right px-2 py-2.5 font-mono tabular-nums">${{s.cur}} ${{s.e.toFixed(2)}}</td>
          <td class="text-right px-2 py-2.5 font-mono tabular-nums text-[var(--error)]">${{s.sl.toFixed(2)}} <span class="text-[var(--muted-foreground)]">(-${{s.sp}}%)</span></td>
          <td class="text-right px-2 py-2.5 font-mono tabular-nums">${{s.sh.toLocaleString()}}</td>
          <td class="text-right px-3 py-2.5 font-mono tabular-nums">${{s.pp.toFixed(1)}}%</td>
        </tr>`;
      }}).join('');
    }}

    function selectTicker(t) {{
      const s = SIGNALS.find(x => x.t === t);
      if (!s) return;
      state.selected = s;
      renderSignals();
      const isLong = s.d === 'LONG';
      document.getElementById('detail-panel').innerHTML = `
        <div class="flex items-start justify-between gap-2 pb-3 border-b border-[var(--border)]">
          <div>
            <div class="flex items-center gap-2">
              <span class="text-lg font-bold">${{s.t}}</span>
              <span class="text-xs px-2 py-0.5 rounded-full border ${{isLong ? 'border-[var(--success)] text-[var(--success)]' : 'border-[var(--error)] text-[var(--error)]'}} font-semibold">${{s.d}}</span>
            </div>
            <div class="text-xs text-[var(--muted-foreground)] mt-0.5">${{s.n}} ｜ ${{s.st}} (${{s.tf}})</div>
          </div>
          <div class="text-right"><div class="text-xs text-[var(--muted-foreground)]">評分</div><div class="text-xl font-bold font-mono">${{s.c}}/100</div></div>
        </div>
        <div class="grid grid-cols-2 gap-2 text-xs">
          <div class="p-2.5 rounded-lg bg-[var(--background)] border border-[var(--border)]"><div class="text-[var(--muted-foreground)]">入場價</div><div class="text-sm font-bold font-mono mt-0.5">${{s.cur}} ${{s.e.toFixed(2)}}</div></div>
          <div class="p-2.5 rounded-lg bg-[var(--background)] border border-[var(--border)]"><div class="text-[var(--muted-foreground)]">止蝕價 (-${{s.sp}}%)</div><div class="text-sm font-bold font-mono text-[var(--error)] mt-0.5">${{s.cur}} ${{s.sl.toFixed(2)}}</div></div>
          <div class="p-2.5 rounded-lg bg-[var(--background)] border border-[var(--border)]"><div class="text-[var(--muted-foreground)]">3R 減倉價 (賣15%)</div><div class="text-sm font-bold font-mono text-[var(--success)] mt-0.5">${{s.cur}} ${{s.t3.toFixed(2)}}</div></div>
          <div class="p-2.5 rounded-lg bg-[var(--background)] border border-[var(--border)]"><div class="text-[var(--muted-foreground)]">5R 減倉價 (賣15%)</div><div class="text-sm font-bold font-mono text-[var(--success)] mt-0.5">${{s.cur}} ${{s.t5.toFixed(2)}}</div></div>
        </div>
        <div class="p-3 rounded-lg bg-[var(--background)] border border-[var(--border)] text-xs space-y-1">
          <div class="font-semibold">建議入場部位（鎖定風險 USD ${risk_usd:,}）</div>
          <div>股數：<span class="font-mono font-bold">${{s.sh.toLocaleString()}} 股</span>（${{s.ln}}）</div>
          <div>金額：<span class="font-mono">${{s.cur}} ${{Math.round(s.pv).toLocaleString()}}</span> ｜ 佔本金 <span class="font-mono font-semibold">${{s.pp.toFixed(1)}}%</span></div>
          <div>均線：<span class="font-mono">9EMA ${{s.e9.toFixed(2)}} / 21EMA ${{s.e21.toFixed(2)}} / 50EMA ${{s.e50.toFixed(2)}}</span></div>
          <div>ADR：<span class="font-mono">${{s.adr}}%</span> ｜ 相對量能：<span class="font-mono">${{s.rv}}x</span></div>
        </div>
        <button onclick="copyWA('${{s.t}}')" class="w-full py-2 rounded-lg text-xs font-medium bg-[var(--primary)] text-[var(--primary-foreground)] hover:opacity-90">一鍵複製 WhatsApp 通知文字</button>
      `;
    }}

    function copyWA(t) {{
      const s = SIGNALS.find(x => x.t === t);
      if (!s) return;
      const txt = `🚨 Martin Luk 訊號 [${{s.m === 'US' ? '美股' : '港股'}}]\\n${{s.t}} (${{s.n}})\\n方向: ${{s.d}} | 評分: ${{s.c}}/100\\n入場價: ${{s.cur}} ${{s.e.toFixed(2)}}\\n止蝕價: ${{s.cur}} ${{s.sl.toFixed(2)}} (-${{s.sp}}%)\\n入場部位: ${{s.sh.toLocaleString()}} 股 (${{s.ln}}, 佔本金 ${{s.pp}}%)\\n減倉目標: 3R ${{s.cur}} ${{s.t3.toFixed(2)}} | 5R ${{s.cur}} ${{s.t5.toFixed(2)}}`;
      navigator.clipboard.writeText(txt).then(() => alert('已複製 ' + s.t + ' 嘅 WhatsApp 通知內容！'));
    }}

    function drawEquityChart() {{
      const el = document.getElementById('equity-chart');
      if (!CURVE.length) {{ el.innerHTML = '<p class="text-xs text-[var(--muted-foreground)]">暫無回測曲線數據</p>'; return; }}
      const W = 760, H = 240, P = 38;
      const vals = CURVE.map(p => p[1]);
      const minV = Math.min(...vals) * 0.96, maxV = Math.max(...vals) * 1.03;
      const x = i => P + (i / Math.max(1, CURVE.length - 1)) * (W - P * 1.5);
      const y = v => H - P - ((v - minV) / Math.max(1, maxV - minV)) * (H - P * 1.5);
      const pts = CURVE.map((p, i) => `${{x(i).toFixed(1)}},${{y(p[1]).toFixed(1)}}`).join(' ');
      const y50 = y(50000).toFixed(1);
      el.innerHTML = `<svg viewBox="0 0 ${{W}} ${{H}}" class="w-full h-auto">
        <line x1="${{P}}" y1="${{y50}}" x2="${{W - 18}}" y2="${{y50}}" stroke="var(--border)" stroke-dasharray="4 4" />
        <text x="6" y="${{Number(y50) + 4}}" font-size="12" fill="var(--muted-foreground)">$50k</text>
        <text x="6" y="${{y(maxV) + 12}}" font-size="12" fill="var(--muted-foreground)">$${{Math.round(maxV/1000)}}k</text>
        <text x="6" y="${{y(minV)}}" font-size="12" fill="var(--muted-foreground)">$${{Math.round(minV/1000)}}k</text>
        <polyline fill="none" stroke="var(--primary)" stroke-width="2.5" points="${{pts}}" />
        ${{CURVE.map((p, i) => `<circle cx="${{x(i).toFixed(1)}}" cy="${{y(p[1]).toFixed(1)}}" r="4" fill="transparent" class="hover:fill-[var(--primary)] cursor-pointer" onmouseenter="document.getElementById('bt-hover').textContent='${{p[0]}} ｜ $${{p[1].toLocaleString()}} ｜ ${{p[2] >= 0 ? '+' : ''}}${{p[2]}}R'"></circle>`).join('')}}
        <text x="${{P}}" y="${{H - 8}}" font-size="12" fill="var(--muted-foreground)">${{CURVE[0][0]}}</text>
        <text x="${{W - 95}}" y="${{H - 8}}" font-size="12" fill="var(--muted-foreground)">${{CURVE[CURVE.length-1][0]}}</text>
      </svg>`;
    }}

    function calcPos() {{
      const eq = Number(document.getElementById('c-eq').value) || 0;
      const riskPct = Number(document.getElementById('c-risk').value) || 0;
      const mkt = document.getElementById('c-mkt').value;
      const lot = Math.max(1, Number(document.getElementById('c-lot').value) || 1);
      const entry = Number(document.getElementById('c-entry').value) || 0;
      const stop = Number(document.getElementById('c-stop').value) || 0;
      const fx = mkt === 'HK' ? 7.83 : 1;
      const cur = mkt === 'HK' ? 'HKD' : 'USD';
      const dist = Math.abs(entry - stop);
      const out = document.getElementById('calc-out');
      if (entry <= 0 || dist <= 0) {{ out.innerHTML = '<div class="col-span-4 text-[var(--muted-foreground)]">請輸入有效入場價同止蝕價</div>'; return; }}
      const riskUsd = eq * riskPct / 100;
      const stopPct = dist / entry * 100;
      const rawPos = Math.min((riskUsd * fx) / (stopPct / 100), eq * fx * 0.35);
      const shares = Math.floor(Math.floor(rawPos / entry) / lot) * lot;
      const valLocal = shares * entry;
      const pctEq = valLocal / (eq * fx) * 100;
      out.innerHTML = `
        <div><div class="text-[var(--muted-foreground)]">止蝕距離</div><div class="text-base font-bold font-mono text-[var(--error)]">${{stopPct.toFixed(2)}}%</div></div>
        <div><div class="text-[var(--muted-foreground)]">單筆風險</div><div class="text-base font-bold font-mono">USD $${{riskUsd.toFixed(0)}}</div></div>
        <div><div class="text-[var(--muted-foreground)]">建議股數</div><div class="text-base font-bold font-mono">${{shares.toLocaleString()}} 股</div></div>
        <div><div class="text-[var(--muted-foreground)]">部位金額 / 佔比</div><div class="text-base font-bold font-mono">${{cur}} ${{Math.round(valLocal).toLocaleString()}} (${{pctEq.toFixed(1)}}%)</div></div>
      `;
    }}

    renderSignals();
    if (SIGNALS.length) selectTicker(SIGNALS[0].t);
  </script>
</body>
</html>
"""


def update_dashboard(
    cfg: Config,
    signals_raw: list[dict[str, Any]] | None = None,
    backtest_summary: dict[str, Any] | None = None,
) -> list[Path]:
    """
    Regenerate martin_luk_dashboard.html from the latest signals JSON & backtest JSON.
    Writes to both reports/martin_luk_dashboard.html and the conversation artifact path.
    """
    if signals_raw is None:
        verified = cfg.output_dir / "latest_verified_signals.json"
        if verified.exists():
            signals_raw = json.loads(verified.read_text(encoding="utf-8"))
        else:
            files = sorted(cfg.output_dir.glob("scan_*.json"))
            signals_raw = json.loads(files[-1].read_text(encoding="utf-8")) if files else []

    if backtest_summary is None:
        bt_path = cfg.output_dir / "backtest_summary.json"
        backtest_summary = json.loads(bt_path.read_text(encoding="utf-8")) if bt_path.exists() else {}

    rev_path = cfg.output_dir / "yesterday_review.json"
    review_data = json.loads(rev_path.read_text(encoding="utf-8")) if rev_path.exists() else {}

    mf_path = cfg.output_dir / "market_flow.json"
    flow_data = json.loads(mf_path.read_text(encoding="utf-8")) if mf_path.exists() else {}

    ap_path = cfg.output_dir / "futu_autopsy.json"
    autopsy_data = json.loads(ap_path.read_text(encoding="utf-8")) if ap_path.exists() else {}

    compact = _compact_signals(signals_raw)
    us_regime = next((s["rg"] for s in compact if s["m"] == "US" and s["rg"]), "N/A")
    hk_regime = next((s["rg"] for s in compact if s["m"] == "HK" and s["rg"]), "N/A")
    updated_hkt = datetime.now(pytz.timezone("Asia/Hong_Kong")).strftime("%Y-%m-%d %H:%M HKT")

    html = _render_html(
        cfg,
        compact,
        backtest_summary,
        updated_hkt,
        us_regime,
        hk_regime,
        review=review_data,
        market_flow=flow_data,
        autopsy=autopsy_data,
    )

    written: list[Path] = []
    cfg.output_dir.mkdir(parents=True, exist_ok=True)
    local_out = cfg.output_dir / "martin_luk_dashboard.html"
    local_out.write_text(html, encoding="utf-8")
    written.append(local_out)

    if ARTIFACT_DASHBOARD_PATH.parent.exists():
        ARTIFACT_DASHBOARD_PATH.write_text(html, encoding="utf-8")
        written.append(ARTIFACT_DASHBOARD_PATH)

    logger.info("Auto-updated dashboard HTML (%d signals) -> %s", len(compact), [str(p) for p in written])
    return written


if __name__ == "__main__":
    update_dashboard(Config())
