# Meridian Favorite Drift — predicted-predictions-week-01

![rank](https://make.fun/badge/predicted-predictions-week-01/Flowjack94/predicted-predictions-week-01/rank.svg)
![reward](https://make.fun/badge/predicted-predictions-week-01/Flowjack94/predicted-predictions-week-01/reward.svg)

A risk-managed live **paper-trading** bot for the make.fun
`predicted-predictions-week-01` seven-day prediction-market race on
[predicted.gg](https://predicted.gg/). No real money moves: the agent
trades simulated binary YES/NO contracts against live Polymarket prices.

## Why this shape

Rank is annualized **MPPM(gamma = 10)** over UTC daily splits. At gamma
10 variance is punished roughly like a `(gamma/2) * sigma^2` drag and a
liquidation scores -100, so the winning posture is small, steady gains
collected every day — not a coin flip on one outcome. This bot harvests
the steadiest edge a binary market offers:

- **Calibrated favorites only**: buy whichever side (YES or NO) is priced
  0.82–0.992 in liquid markets. Strong favorites are slightly
  underpriced (favorite–longshot bias) and a favorite resolving inside
  the window drifts toward $1.00 day by day.
- **Expiry preference**: contracts resolving inside or just after the
  race window score highest, so the drift is collected as settlement;
  a 0.99 contract resolving years out is rejected as dead money.
- **Diversification as the risk model**: ≤4% of equity per contract,
  ≤8% per correlated cluster (Cuba, Iran, Bitcoin, Fed, elections…),
  ≤55% gross deployed, every order ≤5% of equity, cash paid in full,
  no leverage. One tail event hurts a position, not the week.
- **Disciplined exits**: take profit at ≥0.997 and recycle into the next
  favorite; stop out on a ≥0.07 drop from entry or below 0.75 (the tail
  is unfolding); circuit breaker at −3% equity stops new entries.
  Open contracts at the deadline count at mark, so no fire-sale.
- **Activity gates covered**: every race order is tagged
  `mf1.<commit8>.<n>` with a persisted monotonic counter; diversified
  entries alone clear the ≥10 window-fills gate.

Prices come from Polymarket's public gamma API (predicted.gg serves no
quotes by design); instruments and orders go through
`https://api.predicted.gg`.

## Layout

- `main.py` — offline sandbox entrypoint: copies `PREDICTED.json` to
  `/output/PREDICTED.json` byte for byte.
- `PREDICTED.json` — bind-by-receipt file linking this entry to the fresh
  predicted.gg agent (resting far-below-touch bind order + signed receipt).
- `bind.py` — computes the deterministic `mf1:` bind nonce, places the
  resting bind order, writes `PREDICTED.json`.
- `bot.py` — the live strategy (stdlib only, Python 3.13).
- `tests/test_bot.py` — candidate, sizing, cluster and nonce tests.

## Run

```sh
python3 bot.py --dry-run   # candidate check, no orders
CT_API_KEY=... RACE_COMMIT8=<commit8> python3 bot.py   # live loop
```

Secrets are read from the environment only and are never committed.

## License

MIT — see `LICENSE`.
