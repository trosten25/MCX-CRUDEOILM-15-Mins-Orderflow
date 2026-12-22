import numpy as np
import pandas as pd
import matplotlib.pyplot as plt
import matplotlib.ticker as mtick
from matplotlib.gridspec import GridSpec

# ============================================================
# 1. CONFIGURATION (FINAL LOCKED-IN PRODUCTION RULES)
# ============================================================
FILE_PATH = "crudeoilm_15m_delta.csv"
INITIAL_CAPITAL = 100_000.0

# Order Flow Regime Parameters
STREAK = 4                  # 4 prior bars + trigger bar = 5 consecutive same-sign delta bars
MIN_DELTA_STRENGTH = 1.0    # Trigger |Delta| >= 1.0x 20-bar rolling mean |Delta|
EVENING_START_HOUR = 17     # 17:00 IST
EVENING_END_HOUR = 22       # Up to 22:45 IST bar close

# Risk & Execution Parameters (MCX CRUDEOILM = 10 bbl/lot)
RR_RATIO = 2.5
LOT_SIZE = 10
RISK_PER_TRADE = 0.01       # Target 1.0% risk per trade
MAX_RISK_CAP = 0.02         # Skip trade if 1 whole lot risks > 2.0% of equity
SL_BUFFER_TICKS = 2.0       # 2 ticks beyond 2-bar swing extreme
TICK_SIZE = 1.0             # ₹1 per point
SLIPPAGE_TICKS = 1.0        # 1 tick per side
COMMISSION_PER_SIDE = 0.5   # ₹0.50/bbl per side (₹5 per side per 10-bbl lot)

# Output Files (GitHub Ready)
TRADES_CSV = "final_backtest_trades.csv"
MONTHLY_CSV = "monthly_summary.csv"
DASHBOARD_PNG = "backtest_dashboard.png"
MONTHLY_PNG = "monthly_returns.png"

# ============================================================
# 2. LOAD & CLEAN DATA
# ============================================================
df = pd.read_csv(FILE_PATH)
df["Date"] = pd.to_datetime(df["Date"])
df = df.sort_values("Date").reset_index(drop=True)

num_cols = ["Open", "High", "Low", "Close", "Delta", "Vwap"]
for col in num_cols:
    df[col] = pd.to_numeric(df[col], errors="coerce")
df = df.dropna(subset=num_cols).reset_index(drop=True)

# ============================================================
# 3. FEATURE ENGINEERING & SIGNAL GENERATION
# ============================================================
df["hour"] = df["Date"].dt.hour
df["delta_abs_ma20"] = df["Delta"].abs().rolling(20).mean().shift(1)
df["delta_strength"] = df["Delta"].abs() / df["delta_abs_ma20"].replace(0, np.nan)

neg_delta = (df["Delta"] < 0).astype(int)
pos_delta = (df["Delta"] > 0).astype(int)
df["prev_neg_streak"] = (
    neg_delta.groupby((neg_delta != neg_delta.shift()).cumsum()).cumsum().shift(1)
)
df["prev_pos_streak"] = (
    pos_delta.groupby((pos_delta != pos_delta.shift()).cumsum()).cumsum().shift(1)
)

cond_time = df["hour"].between(EVENING_START_HOUR, EVENING_END_HOUR)
cond_str = df["delta_strength"] >= MIN_DELTA_STRENGTH

long_sig = (
    (df["prev_pos_streak"] >= STREAK)
    & (df["Delta"] > 0)
    & (df["Close"] > df["Open"])
    & (df["Close"] > df["Vwap"])
    & cond_str
    & cond_time
)
short_sig = (
    (df["prev_neg_streak"] >= STREAK)
    & (df["Delta"] < 0)
    & (df["Close"] < df["Open"])
    & (df["Close"] < df["Vwap"])
    & cond_str
    & cond_time
)
df["signal"] = np.where(long_sig, 1, np.where(short_sig, -1, 0))

# ============================================================
# 4. BACKTEST ENGINE (WHOLE-LOT EXECUTABLE)
# ============================================================
def run_backtest(data, start_capital=INITIAL_CAPITAL):
    d = data.reset_index(drop=True)
    equity = start_capital
    in_trade = False
    skipped_oversized = 0
    trades = []

    for i in range(25, len(d) - 1):
        if not in_trade and d["signal"].iat[i] != 0:
            direction = int(d["signal"].iat[i])
            entry = d["Open"].iat[i + 1] + (SLIPPAGE_TICKS * TICK_SIZE * direction)
            sl = (
                min(d["Low"].iat[i], d["Low"].iat[i - 1]) - SL_BUFFER_TICKS * TICK_SIZE
                if direction == 1
                else max(d["High"].iat[i], d["High"].iat[i - 1]) + SL_BUFFER_TICKS * TICK_SIZE
            )
            risk_per_bbl = (entry - sl) * direction
            if risk_per_bbl <= 0:
                continue

            risk_per_lot = risk_per_bbl * LOT_SIZE
            target_risk_rs = equity * RISK_PER_TRADE
            lots = int(target_risk_rs // risk_per_lot)

            if lots == 0:
                if risk_per_lot <= equity * MAX_RISK_CAP:
                    lots = 1
                else:
                    skipped_oversized += 1
                    continue

            qty = lots * LOT_SIZE
            tp = entry + RR_RATIO * risk_per_bbl * direction
            entry_time = d["Date"].iat[i + 1]
            in_trade = True

        elif in_trade:
            exit_p = None
            outcome = None
            if direction == 1:
                if d["Low"].iat[i] <= sl:
                    exit_p = sl - SLIPPAGE_TICKS * TICK_SIZE
                    outcome = "SL"
                elif d["High"].iat[i] >= tp:
                    exit_p = tp
                    outcome = "TP"
            else:
                if d["High"].iat[i] >= sl:
                    exit_p = sl + SLIPPAGE_TICKS * TICK_SIZE
                    outcome = "SL"
                elif d["Low"].iat[i] <= tp:
                    exit_p = tp
                    outcome = "TP"

            if exit_p is not None:
                raw_pnl = (exit_p - entry) * direction * qty
                fees = (COMMISSION_PER_SIDE * 2) * qty
                net_pnl = raw_pnl - fees
                equity += net_pnl
                r_mult = (exit_p - entry) * direction / risk_per_bbl

                trades.append({
                    "entry_time": entry_time,
                    "exit_time": d["Date"].iat[i],
                    "month": entry_time.strftime("%Y-%m"),
                    "direction": "LONG" if direction == 1 else "SHORT",
                    "lots": lots,
                    "entry": round(entry, 2),
                    "sl": round(sl, 2),
                    "tp": round(tp, 2),
                    "exit": round(exit_p, 2),
                    "outcome": outcome,
                    "risk_rs": round(risk_per_lot * lots, 2),
                    "r_multiple": round(r_mult, 2),
                    "net_pnl": round(net_pnl, 2),
                    "equity": round(equity, 2),
                })
                in_trade = False

    tdf = pd.DataFrame(trades)
    if tdf.empty:
        return tdf, {}, pd.DataFrame()

    # Running peak & drawdown
    tdf["peak_equity"] = tdf["equity"].cummax()
    tdf["drawdown_pct"] = (tdf["equity"] - tdf["peak_equity"]) / tdf["peak_equity"] * 100
    tdf["return_pct"] = (tdf["equity"] - start_capital) / start_capital * 100
    tdf["cum_r"] = tdf["r_multiple"].cumsum()

    wins = tdf[tdf["net_pnl"] > 0]
    losses = tdf[tdf["net_pnl"] <= 0]
    gross_profit = wins["net_pnl"].sum()
    gross_loss = abs(losses["net_pnl"].sum())
    pf = gross_profit / gross_loss if gross_loss > 0 else np.inf

    # Expectancy & streaks
    is_win = (tdf["net_pnl"] > 0).astype(int)
    max_win_streak = is_win.groupby((is_win != is_win.shift()).cumsum()).cumsum().max()
    is_loss = (tdf["net_pnl"] <= 0).astype(int)
    max_loss_streak = is_loss.groupby((is_loss != is_loss.shift()).cumsum()).cumsum().max()

    stats = {
        "Executed Trades": len(tdf),
        "Skipped (>2% risk)": skipped_oversized,
        "Avg Lots": round(tdf["lots"].mean(), 2),
        "Win Rate %": round(len(wins) / len(tdf) * 100, 2),
        "Profit Factor": round(pf, 2),
        "Avg R-Multiple": round(tdf["r_multiple"].mean(), 2),
        "Total R": round(tdf["r_multiple"].sum(), 2),
        "Max Win Streak": int(max_win_streak),
        "Max Loss Streak": int(max_loss_streak),
        "Max DD %": round(tdf["drawdown_pct"].min(), 2),
        "Max DD (₹)": round((tdf["equity"] - tdf["peak_equity"]).min(), 2),
        "Return %": round((equity - start_capital) / start_capital * 100, 2),
        "Ending Equity (₹)": round(equity, 2),
    }

    # Monthly breakdown with % return based on start-of-month equity
    monthly = tdf.groupby("month").agg(
        Trades=("net_pnl", "count"),
        Avg_Lots=("lots", lambda x: round(x.mean(), 1)),
        Win_Rate=("r_multiple", lambda x: round((x > 0).mean() * 100, 1)),
        Total_R=("r_multiple", lambda x: round(x.sum(), 2)),
        Net_PnL=("net_pnl", lambda x: round(x.sum(), 2)),
        End_Equity=("equity", lambda x: round(x.iloc[-1], 2)),
    ).reset_index()

    start_eq = monthly["End_Equity"] - monthly["Net_PnL"]
    monthly["Return_Pct"] = (monthly["Net_PnL"] / start_eq * 100).round(2)

    return tdf, stats, monthly

# ============================================================
# 5. GITHUB-READY DARK MODE VISUALIZATIONS
# ============================================================
def generate_charts(tdf, stats, monthly, start_capital=INITIAL_CAPITAL):
    plt.rcParams.update({
        "figure.facecolor": "#0d1117",
        "axes.facecolor": "#161b22",
        "axes.edgecolor": "#30363d",
        "axes.labelcolor": "#c9d1d9",
        "xtick.color": "#8b949e",
        "ytick.color": "#8b949e",
        "text.color": "#c9d1d9",
        "grid.color": "#21262d",
        "grid.linestyle": "--",
        "grid.linewidth": 0.6,
        "font.size": 10,
    })

    # --- Chart 1: 4-Panel Performance Dashboard ---
    fig = plt.figure(figsize=(15, 10), dpi=150)
    gs = GridSpec(2, 2, height_ratios=[1.3, 1.0], hspace=0.32, wspace=0.22)

    # Panel A: Equity Curve & Peak (Full Width Top)
    ax1 = fig.add_subplot(gs[0, :])
    trade_nums = np.arange(1, len(tdf) + 1)
    ax1.plot(trade_nums, tdf["equity"], color="#3fb950", linewidth=2.2, label="Equity Curve (₹)")
    ax1.plot(trade_nums, tdf["peak_equity"], color="#8b949e", linestyle="--", linewidth=1.1, alpha=0.8, label="High-Water Mark")
    ax1.fill_between(trade_nums, tdf["equity"], start_capital,
                     where=(tdf["equity"] >= start_capital), color="#3fb950", alpha=0.12)
    ax1.fill_between(trade_nums, tdf["equity"], start_capital,
                     where=(tdf["equity"] < start_capital), color="#f85149", alpha=0.12)
    ax1.axhline(start_capital, color="#58a6ff", linestyle=":", linewidth=1.0, alpha=0.7, label=f"Start Capital (₹{start_capital:,.0f})")
    ax1.set_title(
        f"MCX:CRUDEOILM 15m Order Flow Continuation  |  "
        f"Return: {stats['Return %']:+.2f}%  |  PF: {stats['Profit Factor']}  |  "
        f"Win Rate: {stats['Win Rate %']}%  |  Max DD: {stats['Max DD %']}%",
        fontsize=13, fontweight="bold", pad=12, color="#f0f6fc"
    )
    ax1.set_xlabel("Trade #")
    ax1.set_ylabel("Portfolio Equity (₹)")
    ax1.yaxis.set_major_formatter(mtick.StrMethodFormatter("₹{x:,.0f}"))
    ax1.grid(True)
    ax1.legend(loc="upper left", frameon=True, facecolor="#0d1117", edgecolor="#30363d")

    # Panel B: Drawdown % Underwater Chart
    ax2 = fig.add_subplot(gs[1, 0])
    ax2.fill_between(trade_nums, tdf["drawdown_pct"], 0, color="#f85149", alpha=0.35)
    ax2.plot(trade_nums, tdf["drawdown_pct"], color="#f85149", linewidth=1.5)
    ax2.axhline(stats["Max DD %"], color="#ffa657", linestyle="--", linewidth=1.0,
                label=f"Max DD: {stats['Max DD %']}%")
    ax2.set_title("Underwater Drawdown (%)", fontsize=11, fontweight="bold", color="#f0f6fc")
    ax2.set_xlabel("Trade #")
    ax2.set_ylabel("Drawdown (%)")
    ax2.yaxis.set_major_formatter(mtick.PercentFormatter())
    ax2.grid(True)
    ax2.legend(loc="lower left", frameon=True, facecolor="#0d1117", edgecolor="#30363d")

    # Panel C: R-Multiple Distribution
    ax3 = fig.add_subplot(gs[1, 1])
    bins = np.linspace(tdf["r_multiple"].min() - 0.25, tdf["r_multiple"].max() + 0.25, 18)
    colors = ["#3fb950" if r > 0 else "#f85149" for r in tdf["r_multiple"]]
    ax3.hist(tdf["r_multiple"], bins=bins, color="#58a6ff", edgecolor="#0d1117", alpha=0.8)
    ax3.axvline(tdf["r_multiple"].mean(), color="#3fb950", linestyle="--", linewidth=1.6,
                label=f"Avg R: {stats['Avg R-Multiple']:+.2f}R")
    ax3.axvline(0, color="#8b949e", linestyle="-", linewidth=0.9)
    ax3.set_title("R-Multiple Distribution per Trade", fontsize=11, fontweight="bold", color="#f0f6fc")
    ax3.set_xlabel("R-Multiple")
    ax3.set_ylabel("Frequency (Trades)")
    ax3.grid(True)
    ax3.legend(loc="upper right", frameon=True, facecolor="#0d1117", edgecolor="#30363d")

    fig.savefig(DASHBOARD_PNG, bbox_inches="tight", facecolor=fig.get_facecolor())
    plt.close(fig)

    # --- Chart 2: Monthly Returns (%) & Win Rate ---
    fig2, (ax_top, ax_bot) = plt.subplots(2, 1, figsize=(13, 8), dpi=150,
                                          gridspec_kw={"height_ratios": [1.4, 1.0], "hspace": 0.35})
    months = monthly["month"]
    ret_pct = monthly["Return_Pct"]
    bar_colors = ["#3fb950" if v >= 0 else "#f85149" for v in ret_pct]

    bars = ax_top.bar(months, ret_pct, color=bar_colors, edgecolor="#0d1117", width=0.65)
    ax_top.axhline(0, color="#8b949e", linewidth=0.9)
    for bar, val in zip(bars, ret_pct):
        offset = 0.25 if val >= 0 else -0.55
        ax_top.text(bar.get_x() + bar.get_width() / 2, val + offset,
                    f"{val:+.1f}%", ha="center", va="bottom" if val >= 0 else "top",
                    fontsize=8.5, fontweight="bold", color="#f0f6fc")

    ax_top.set_title("Monthly Return (%) — Whole-Lot Executable Backtest", fontsize=12, fontweight="bold", color="#f0f6fc", pad=10)
    ax_top.set_ylabel("Monthly Return (%)")
    ax_top.yaxis.set_major_formatter(mtick.PercentFormatter())
    ax_top.tick_params(axis="x", rotation=35)
    ax_top.grid(True, axis="y")

    # Bottom: Monthly Win Rate % + Trade Count
    w_bars = ax_bot.bar(months, monthly["Win_Rate"], color="#58a6ff", edgecolor="#0d1117", alpha=0.85, width=0.65)
    ax_bot.axhline(28.6, color="#ffa657", linestyle="--", linewidth=1.2, label="Break-Even Win Rate @ 2.5R (28.6%)")
    for bar, wr, tr in zip(w_bars, monthly["Win_Rate"], monthly["Trades"]):
        ax_bot.text(bar.get_x() + bar.get_width() / 2, wr + 1.5,
                    f"{wr:.0f}%\n({tr}t)", ha="center", va="bottom", fontsize=7.8, color="#c9d1d9")

    ax_bot.set_title("Monthly Win Rate (%) & Trade Count", fontsize=11, fontweight="bold", color="#f0f6fc")
    ax_bot.set_ylabel("Win Rate (%)")
    ax_bot.set_ylim(0, max(85, monthly["Win_Rate"].max() + 18))
    ax_bot.yaxis.set_major_formatter(mtick.PercentFormatter())
    ax_bot.tick_params(axis="x", rotation=35)
    ax_bot.grid(True, axis="y")
    ax_bot.legend(loc="upper right", frameon=True, facecolor="#0d1117", edgecolor="#30363d")

    fig2.savefig(MONTHLY_PNG, bbox_inches="tight", facecolor=fig2.get_facecolor())
    plt.close(fig2)

# ============================================================
# 6. RUN FULL YEAR + IN-SAMPLE / OUT-OF-SAMPLE CHECK
# ============================================================
tdf, stats, monthly = run_backtest(df)
print("=== FINAL EXECUTABLE BACKTEST SUMMARY (CRUDEOILM 15m | 10 BBL/LOT) ===")
for k, v in stats.items():
    print(f"{k:20s}: {v}")

print("\n=== MONTHLY BREAKDOWN (WITH % RETURN) ===")
print(monthly.to_string(index=False))

split_date = pd.Timestamp("2026-09-01", tz="Asia/Kolkata")
_, is_stats, _ = run_backtest(df[df["Date"] < split_date])
_, oos_stats, _ = run_backtest(df[df["Date"] >= split_date])

print("\n=== IN-SAMPLE (DEC 2025 – AUG 2026) vs OUT-OF-SAMPLE (SEP 2026 – DEC 2026) ===")
print("IN-SAMPLE :", is_stats)
print("OUT-SAMPLE:", oos_stats)

tdf.to_csv(TRADES_CSV, index=False)
monthly.to_csv(MONTHLY_CSV, index=False)
generate_charts(tdf, stats, monthly)

print(f"\nSaved files for GitHub:\n - {TRADES_CSV}\n - {MONTHLY_CSV}\n - {DASHBOARD_PNG}\n - {MONTHLY_PNG}")