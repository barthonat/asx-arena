# Tideline

*Above the line, or below it.* Tideline (formerly ASX Model Arena) is a personal dashboard where practice portfolios are measured against the line set by an index fund.


Sixteen paper-trading models (4 professional "roles" × 3 risk profiles, plus 4 news-reactive versions) each get a hypothetical $10,000 and trade the ASX 200 every day. A dashboard compares them day on day, week on week, month on month and year on year against an ASX 200 ETF, and shows every trade with its reasons, checks and source links.

Personal research and education only. Not financial advice. No real money is involved.

## The models

| Role | Copies | Buys when | Sells when |
| --- | --- | --- | --- |
| Quality & Value | Long-only fund managers | High return on equity, sensible debt, cash-backed profit, P/E at or below sector | P/E above 1.5x sector, or checks fail at review |
| Earnings & News Momentum | Earnings-first managers, event traders | Jumped ≥4% vs market on ≥2.5x volume in the last 60 days and kept the gain | Falls below the news-day low, or a sharp drop on heavy volume |
| Trend & Strength | Technical / swing traders | Above 200-day average, 50 > 200, top 30% 12-month momentum, within 15% of high | Closes below 200-day average |
| Positioning | Long/short hedge funds | Low and falling short interest (ASIC), beating the market, above 200-day | Short interest above 8% or up 1.5 points in two weeks |

| Profile | Universe | Holdings | Max per stock | Sector cap | Trailing stop | Invested in downtrend | Review |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Conservative | 50 most-traded | 15 | 8% | 25% | 20% | 50% | 21 days |
| Balanced | ASX 200 | 10 | 12% | 35% | 15% | 70% | 10 days |
| Aggressive | ASX 200 | 6 | 20% | 50% | 10% | 100% | 5 days |
| Balanced + news | ASX 200 | 10 | 12% | 35% | 15% | 70% | 10 days, plus news watch |

All settings live in `arena/config.py`.

## News watch (Balanced + news models)

Four extra models, "Balanced + news", started as exact copies of the Balanced models on the live start date. During ASX hours, `arena/intraday.py` runs in a loop (two GitHub jobs a day, 10am-1pm and 1pm-4:05pm): announcements every 2 minutes, prices every 5 (about 20 minutes delayed), headlines every 10, and the dashboard republished every 15 minutes or straight after a trade. It:

- reads new ASX announcements for every held or watched stock, and market headlines (RBA, inflation, China, geopolitics, oil, trade, Wall Street, ASX)
- **sells** a holding straight away on bad company news (capital raising, profit warning, downgrade, impairment), or at the next open if the stock is in a trading halt, and won't re-buy it for 20 trading days
- **raises cash** to 70% invested on a market shock (ASX 200 down 2%, or down 1% with negative headlines) and stays cautious for 3 trading days
- **sells** a holding whose sector is hit by negative news when the stock is also down 2% that day
- **buys** a watchlist stock that announces good news, if there's a free slot

Intraday fills use Yahoo's ~20-minute-delayed price plus 0.5% slippage. Headlines are read with keyword rules. To have Claude read them instead, add a repository secret named `ANTHROPIC_API_KEY` (Settings → Secrets and variables → Actions). Comparing each "Balanced + news" model with its "Balanced" twin shows whether reacting during the day helps.

## How a day works

1. After the close (7:30pm Sydney in summer), GitHub Actions downloads free data: Yahoo prices and fundamentals, ASX announcements, ASIC short positions, Google News headlines, RBA cash rate and market prices.
2. Each model checks stops and "thesis breaks" on its holdings, and on review days ranks the universe.
3. Orders fill at the **next** open with 0.2% slippage and $2 brokerage. The ASX $500 minimum first parcel applies.
4. Every buy records a dated prediction ("beats the ASX 200 ETF over 63 trading days") with a confidence learned from the model's own track record. Predictions are marked right or wrong when due, and misses are tagged by cause.
5. Results are committed to `data/` and the dashboard in `site/` is published to GitHub Pages.

The first run replays the previous year (labelled **replay**) so there are results straight away. Everything after that is **live** paper trading.

## Training: can a model beat the index fund?

`arena/train.py` runs every Saturday. It downloads about 10 years of prices and ASIC short data, then simulates 24 variations of each model's rules (stop distance, review frequency and two role-specific thresholds). For each test year it picks the variation that did best over the 3 years **before** that year and records how it did in the year itself, which it never saw. The Training page compares those out-of-sample results with the default rules and the index fund, year by year, after costs.

Live rules only change in January, April, July and October, and only when the new setting beats the current one by a clear margin over the last 3 years **and** re-tuning has helped that model on unseen years. Quality & Value is not trained, because free data only has today's company figures. Every change is logged in `data/params/changelog.json` and shown on the model's Rules tab.

Cash earns interest at the RBA cash rate. To cut needless trading, a holding is only sold at a review after failing two reviews in a row, and never within 10 trading days of buying (stops and broken theses still sell straight away).

See SECURITY.md for how the project is protected.

## Known limitations of free data

- **Survivorship bias:** replay uses today's ASX 200 members, so failed companies are missing. Replay results are optimistic.
- **Look-ahead in Quality & Value replay:** it uses today's fundamentals for past dates.
- **No historical announcements or news in replay:** replay trades link to a dated Google News search and the company's Market Index page instead.
- **Fragile sources:** Yahoo and the ASX announcements feed are unofficial and can change. Failed sources are logged and skipped; check the Actions log if numbers look stale.
- **No franking credits** in returns, and cash earns no interest.

The project saves dated snapshots of everything it downloads (`data/history`, `data/snapshots`), so it builds its own point-in-time history over time.

## Running it yourself

```bash
pip install -r requirements.txt
python -m arena.run              # real data
python -m arena.run --synthetic  # offline test with a fake market
python -m pytest -q tests        # offline tests
cd site && python -m http.server # then open http://localhost:8000
```

To run locally every weekday instead of on GitHub, schedule `python -m arena.run` for about 6:30pm with cron (Mac/Linux) or Task Scheduler (Windows).

## Making it private later

GitHub Pages on a free account only publishes public repositories, and even a Pro account's Pages site is publicly reachable. For real holdings, make the repository private and either run it locally or deploy `site/` to Cloudflare Pages behind Cloudflare Access (free for personal use).
