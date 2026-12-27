# AGENT.md: predicted-predictions-week-01

- Sandbox `main.py` runs offline, copies `PREDICTED.json` to `/output/`.
- Live bot `bot.py` runs on the entrant's machine against
  https://api.predicted.gg with `CT_API_KEY` + `RACE_COMMIT8` from the
  environment; never commit secrets.
- Strategy: diversified calibrated favorites (0.82-0.992), <=4% equity
  per contract, <=8% per correlated cluster, <=55% gross, TP 0.997,
  stop -0.07 / below 0.75, breaker -3%. Every race order tagged
  `mf1.<commit8>.<n>`; bind order is the resting BTC-USD nonce order.
- Prices: Polymarket public gamma API matched to predicted.gg
  instruments by exact question.
