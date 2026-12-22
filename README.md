# MCX:CRUDEOILM 15m Order Flow Continuation Strategy

A rule-based intraday algorithmic backtest built on **MCX Crude Oil Mini (`CRUDEOILM-I`)** 15-minute order flow data exported from GoCharting. The strategy translates the **order-flow persistence (long memory)** principle from [arXiv:2307.02375](https://arxiv.org/pdf/2307.02375) (*Tsaknaki, Lillo & Mazzarisi, 2023*) into a strict, executable continuation model using real bid/ask aggressor Delta, VWAP alignment, and whole-lot MCX position sizing.

![Backtest Dashboard](backtest_dashboard.png)

---

## Key Results (₹100,000 Start | 10-Barrel Whole Lots)

| Metric | Value |
| :--- | :--- |
| **Net Return** | **+35.81%** |
| **Profit Factor** | **1.44** |
| **Win Rate** | **37.5%** (break-even @ 2.5R is 28.6%) |
| **Avg R-Multiple** | **+0.30R** |
| **Max Drawdown** | **-7.48%** |
| **Risk per Trade** | 1.0% target (2.0% hard cap per single lot) |

*(Note: An earlier 13-month run from `2025-12` to `2026-12` on a ₹50,000 starting base produced 101 executed trades, 40.59% win rate, 1.45 profit factor, +0.41R avg, -9.99% max DD, and +33.74% return—with Out-of-Sample `Sep–Dec 2026` achieving a 1.83 profit factor vs. 1.32 In-Sample.)*

![Monthly Returns](monthly_returns.png)

---

## Strategy Rules (Locked-In Production Setup)

All **6 conditions** must be true on the closed **15-minute** trigger bar:

| Rule | Long Entry | Short Entry |
| :--- | :--- | :--- |
| **1. Session Window** | Bar closes between **17:00 – 22:45 IST** | Bar closes between **17:00 – 22:45 IST** |
| **2. VWAP Alignment** | `Close > VWAP` | `Close < VWAP` |
| **3. Delta Regime** | **4 prior bars + trigger bar** (5 total) all have `Delta > 0` | **4 prior bars + trigger bar** (5 total) all have `Delta < 0` |
| **4. Delta Strength** | `\|Delta\| >= 1.0x` 20-bar rolling mean `\|Delta\|` | `\|Delta\| >= 1.0x` 20-bar rolling mean `\|Delta\|` |
| **5. Candle Body** | Bullish (`Close > Open`) | Bearish (`Close < Open`) |
| **6. News Filter** | Skip 15 min before/after high-impact USD or EIA inventory releases | Same |

### Execution & Risk Management
- **Instrument:** `MCX:CRUDEOILM` (10 barrels per lot, ₹1 tick size)
- **Entry:** Next bar `Open` + 1 tick slippage
- **Stop-Loss (SL):** `2 ticks` (₹2) beyond the 2-bar swing extreme (trigger bar and previous bar)
- **Take-Profit (TP):** Fixed **2.5R** (`Entry ± 2.5 × Risk`)
- **Sizing:** Whole-lot rounding (`int((Equity * 0.01) // Risk_per_Lot)`). Trades where 1 lot exceeds **2.0%** of equity are skipped.
- **Friction Model:** `1 tick` slippage per side + `₹0.50/bbl` commission per side (`₹5/lot` per side).
- **Overlap Rule:** Maximum **1 open position** at a time.

---

## Research Journey & Why This Setup Won

1. **Baseline Reversal Test (`streak=3, RR=1.5`):** Fading 3-bar delta streaks lost `-41.02%` across 861 trades (`39.84%` win rate, `0.90` PF, `-0.02R` avg). Friction and fighting persistent order flow erased edge.
2. **Grid Search (`reversal` vs. `continuation`):** **9 out of the top 10** configurations were **`continuation`**, validating the long-memory order-flow property described in the paper.
3. **Filter & Upgrade Comparison:**
   - Adding **`Open_interest > 0`** raised `avg_R` from `0.359` to `0.407`, but cut trade count from 120 to 69.
   - Higher target (`3.5R`) and early delta-flip trailing both reduced expectancy (`0.311R` and `0.241R` vs. `0.359R`).
   - **Flat 1.0% risk** outperformed tiered conviction sizing (`1.5% OI>0 | 1.0% OI<=0`) on risk-adjusted metrics (`1.51` PF / `-8.11%` DD vs. `1.47` PF / `-10.30%` DD).

---

## Repository Structure

```text
├── crudeoilm_15m_final.py       # Complete executable backtest & chart generator
├── crudeoilm_15m_delta.csv      # Input 15m OHLCV + Order Flow dataset (user-supplied)
├── final_backtest_trades.csv    # Generated trade-by-trade audit log
├── monthly_summary.csv          # Generated monthly PnL, win rate & % return table
├── backtest_dashboard.png       # 3-panel Equity, Drawdown & R-Multiple dashboard
├── monthly_returns.png          # Monthly Return (%) & Win Rate vs. break-even chart
└── README.md


