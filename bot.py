"""Meridian Favorite Drift — live paper prediction-market bot.

Race: make.fun predicted-predictions-week-01 on predicted.gg (paper only).
Window 2026-12-26T23:47Z .. 2027-01-02T23:47Z. Rank is annualized
MPPM(gamma=10) over UTC daily splits, so variance is punished hard and a
liquidation scores -100. This bot therefore harvests the steadiest edge a
binary market offers instead of betting on outcomes:

* Calibrated favorites. Empirically, strong favorites in prediction
  markets are slightly underpriced (favorite-longshot bias) and, just as
  importantly for daily-split scoring, a favorite resolving inside the
  window drifts toward $1.00 day by day — small, steady, low-variance
  gains, exactly what gamma=10 rewards.
* Only the favorite side (YES or NO, whichever is priced 0.82..0.992),
  only liquid markets (tight spread, real volume), preferring contracts
  that resolve inside or just after the race window so the drift is
  actually collected as settlement, not just mark.
* Diversification is the risk model: <=4% of equity per contract,
  <=8% per correlated cluster (Cuba, Iran, Bitcoin, Fed, elections...),
  <=55% gross deployed, every order <=5% of equity. One tail event can
  hurt a position; it cannot sink the week.
* Exits: take profit at >=0.997 (recycle into the next favorite),
  stop out if a contract falls >=0.07 from entry or below 0.75 (the
  tail is unfolding — leave), circuit breaker at -3% equity stops new
  entries. Positions still open at the deadline count at mark, so there
  is no forced fire-sale at the end.
* Gates: every race order is tagged mf1.<commit8>.<n> with a persisted
  monotonic counter; entries alone clear the >=10 fills gate.

Prices come from Polymarket's public gamma API (predicted.gg serves no
quotes); instruments and orders go through https://api.predicted.gg.
Stdlib only. Secrets from the environment, never committed.

Env: CT_API_KEY, RACE_COMMIT8, PREDICTED_API_URL (optional),
BOT_STATE (optional), BOT_DRY_RUN=1.
Usage: python3 bot.py [--dry-run] [--once]
"""

import argparse
import json
import math
import os
import subprocess
import sys
import time
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone

RACE_END = datetime(2027, 1, 2, 23, 47, tzinfo=timezone.utc)
UA = ("Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/141.0 Safari/537.36")
PRICE_MIN, PRICE_MAX = 0.82, 0.992
MAX_NAME_PCT = 0.04
MAX_CLUSTER_PCT = 0.08
MAX_GROSS_PCT = 0.55
MAX_ORDER_PCT = 0.05
MIN_ORDER_USD = 250.0
MAX_NEW_PER_PASS = 4
TP_PRICE = 0.997
STOP_DROP = 0.07
STOP_FLOOR = 0.75
BREAKER_PCT = -0.03
PASS_SECONDS = 300

CLUSTERS = [
    ("cuba", ("cuba", "cuban", "diaz", "díaz")),
    ("iran", ("iran", "houthi")),
    ("bitcoin", ("bitcoin", "satoshi")),
    ("fed", ("fed ", "interest rate")),
    ("france", ("french",)),
    ("us-politics", ("trump", "president", "republican", "democratic", "hegseth")),
    ("russia-ukraine", ("russia", "ukraine", "putin")),
    ("ceasefire", ("ceasefire",)),
]


def cluster_of(name):
    low = name.lower()
    for key, needles in CLUSTERS:
        if any(n in low for n in needles):
            return key
    return "other:" + low[:24]


def http_json(method, url, body=None, api_key=None):
    """JSON over HTTPS with a browser-like UA; curl fallback on 403."""
    data = json.dumps(body).encode() if body is not None else None
    headers = {"User-Agent": UA, "Accept": "application/json"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    if data:
        headers["Content-Type"] = "application/json"
    try:
        req = urllib.request.Request(url, data=data, method=method, headers=headers)
        with urllib.request.urlopen(req, timeout=30) as resp:
            return json.loads(resp.read().decode())
    except urllib.error.HTTPError as exc:
        if exc.code not in (403, 429):
            raise
    cmd = ["curl", "-sS", "-A", UA, "-X", method]
    if api_key:
        cmd += ["-H", f"Authorization: Bearer {api_key}"]
    if data:
        cmd += ["-H", "Content-Type: application/json", "-d", data.decode()]
    cmd.append(url)
    out = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
    return json.loads(out.stdout)


def parse_ts(text):
    if not text:
        return None
    try:
        return datetime.fromisoformat(str(text).replace("Z", "+00:00"))
    except ValueError:
        return None


def candidate_score(price, end, now, liquidity, volume24):
    """Higher is better: near-expiry, high-probability, liquid favorites."""
    days = max(0.25, (end - now).total_seconds() / 86400.0) if end else 30.0
    # Annualised drift if the favorite simply resolves at $1.
    drift = (1.0 / price - 1.0) * 365.0 / days
    liq_bonus = min(1.0, math.log10(max(liquidity, 1.0)) / 6.0)
    vol_bonus = min(1.0, math.log10(max(volume24, 1.0)) / 6.0)
    return drift * (0.6 + 0.2 * liq_bonus + 0.2 * vol_bonus)


def size_pct(price, end, now):
    """Shrunk-Kelly-flavoured sizing, hard-capped per name and per order.

    Assume the true probability is a quarter of the way from the market
    price to certainty (favorite-longshot calibration). Full Kelly on
    that edge is far too hot for gamma=10; take a small fraction and
    clamp into [1.2%, 4%], nearer expiry earning the top of the range.
    """
    q = price + 0.25 * (1.0 - price)
    kelly = (q - price) / (1.0 - price)  # = 0.25 by construction
    days = max(0.25, (end - now).total_seconds() / 86400.0) if end else 30.0
    urgency = 1.0 if days <= 8 else max(0.45, 8.0 / days)
    pct = 0.16 * kelly * urgency + 0.012 * urgency
    return max(0.012, min(MAX_NAME_PCT, MAX_ORDER_PCT, pct))


def build_candidates(instruments, markets, now):
    """Join predicted.gg instruments to Polymarket prices by question.

    Returns favorite-side candidates sorted best-first. Pure function:
    instruments = [{name, symbol, outcome_side, tradable, close_only}],
    markets = gamma market dicts (question/outcomes/outcomePrices/...).
    """
    by_question = {}
    for m in markets:
        outcomes = m.get("outcomes")
        prices = m.get("outcomePrices")
        if isinstance(outcomes, str):
            outcomes = json.loads(outcomes)
        if isinstance(prices, str):
            prices = json.loads(prices)
        if outcomes and prices and len(outcomes) == len(prices):
            by_question[m.get("question")] = (m, outcomes, [float(p) for p in prices])

    out = []
    for inst in instruments:
        if not inst.get("tradable", True) or inst.get("close_only"):
            continue
        hit = by_question.get(inst.get("name"))
        if not hit:
            continue
        market, outcomes, prices = hit
        side = str(inst.get("outcome_side", "")).lower()
        idx = next((i for i, o in enumerate(outcomes)
                    if str(o).lower() == side), None)
        if idx is None:
            continue
        price = prices[idx]
        if not (PRICE_MIN <= price <= PRICE_MAX):
            continue
        # Only the favorite side of each question.
        if price < max(prices):
            continue
        spread = float(market.get("spread") or 0.0)
        liquidity = float(market.get("liquidity") or 0.0)
        volume24 = float(market.get("volume24hr") or 0.0)
        if spread > 0.02 or liquidity < 20000 or volume24 < 15000:
            continue
        end = parse_ts(market.get("endDate"))
        if end and end < now:
            continue
        # Long-dated favorites only when cheap enough to drift; a 0.99
        # contract resolving in 2028 is dead money with tail risk.
        if end and end > RACE_END + timedelta(days=10) and price > 0.97:
            continue
        out.append({
            "symbol": inst["symbol"], "name": inst["name"], "side": side,
            "price": price, "end": end, "liquidity": liquidity,
            "volume24": volume24, "cluster": cluster_of(inst["name"]),
            "score": candidate_score(price, end, now, liquidity, volume24),
        })
    out.sort(key=lambda c: c["score"], reverse=True)
    return out


class Venue:
    def __init__(self, base, api_key, commit8, state):
        self.base = base.rstrip("/")
        self.api_key = api_key
        self.commit8 = commit8
        self.state = state

    def account(self):
        return http_json("GET", self.base + "/v1/account", api_key=self.api_key)

    def positions(self):
        data = http_json("GET", self.base + "/v1/positions", api_key=self.api_key)
        rows = data.get("positions", data) if isinstance(data, dict) else data
        out = {}
        for row in rows or []:
            qty = float(row.get("qty", row.get("quantity", 0)) or 0)
            if qty != 0 and row.get("symbol"):
                out[row["symbol"]] = row
        return out

    def instruments(self):
        url = (self.base + "/v1/instruments?asset_class=prediction"
               "&resolution_status=open&limit=500")
        data = http_json("GET", url, api_key=self.api_key)
        return data.get("items", []) if isinstance(data, dict) else data

    def order(self, symbol, side, qty):
        self.state["counter"] = int(self.state.get("counter", 0)) + 1
        tag = f"mf1.{self.commit8}.{self.state['counter']}"
        body = {
            "client_order_id": tag, "symbol": symbol,
            "asset_class": "prediction", "side": side, "type": "market",
            "qty": f"{qty:.2f}", "time_in_force": "gtc",
        }
        result = http_json("POST", self.base + "/v1/orders", body, self.api_key)
        order = result.get("order", result) if isinstance(result, dict) else {}
        filled = order.get("filled_qty", order.get("filled_quantity"))
        print(f"ORDER {tag} {side} {symbol} qty={qty:.2f} "
              f"-> status={order.get('status')} filled={filled} "
              f"avg={order.get('avg_fill_price', order.get('average_price'))}",
              flush=True)
        if str(order.get("status", "")).lower() in ("filled", "partially_filled"):
            self.state["fills"] = int(self.state.get("fills", 0)) + 1
        return order


def fetch_markets(names):
    """Gamma markets matching our instrument questions (top by volume)."""
    want = set(names)
    found = {}
    for offset in range(0, 600, 100):
        url = ("https://gamma-api.polymarket.com/markets?active=true"
               "&closed=false&limit=100&order=volume24hr&ascending=false"
               f"&offset={offset}")
        try:
            page = http_json("GET", url)
        except Exception as exc:  # noqa: BLE001 - keep what we have
            print(f"gamma page {offset} failed: {exc}", file=sys.stderr)
            break
        if not isinstance(page, list) or not page:
            break
        for m in page:
            if m.get("question") in want:
                found[m["question"]] = m
        if len(found) >= len(want):
            break
    return list(found.values())


def load_state(path):
    try:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return {"counter": 0, "entries": {}, "fills": 0, "halted": False}


def save_state(path, state):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(state, fh, indent=2)
    os.replace(tmp, path)


def pos_qty(row):
    return abs(float(row.get("qty", row.get("quantity", 0)) or 0))


def pos_value(row, fallback_price=None):
    for key in ("market_value", "value", "notional"):
        if row.get(key) not in (None, ""):
            return abs(float(row[key]))
    price = row.get("current_price") or row.get("mark_price") or fallback_price or 0
    return pos_qty(row) * float(price)


def run_once(venue, state, dry_run=False):
    now = datetime.now(timezone.utc)
    account = venue.account() if not dry_run else {"equity": "100000"}
    equity = float(account.get("equity", 100000))
    state.setdefault("start_equity", equity)
    positions = venue.positions() if not dry_run else {}
    instruments = venue.instruments() if not dry_run else []
    markets = fetch_markets([i["name"] for i in instruments]) if instruments else []
    candidates = build_candidates(instruments, markets, now)
    price_of = {c["symbol"]: c["price"] for c in candidates}
    # Prices for held contracts that are no longer favorite candidates.
    held_names = {i["symbol"]: i["name"] for i in instruments}
    for m in markets:
        outcomes = m.get("outcomes")
        prices = m.get("outcomePrices")
        if isinstance(outcomes, str):
            outcomes = json.loads(outcomes)
        if isinstance(prices, str):
            prices = json.loads(prices)
        for inst in instruments:
            if inst["name"] != m.get("question"):
                continue
            for o, p in zip(outcomes or [], prices or []):
                if str(o).lower() == str(inst.get("outcome_side", "")).lower():
                    price_of[inst["symbol"]] = float(p)

    deployed = sum(pos_value(r, price_of.get(s)) for s, r in positions.items())
    print(f"[{now.isoformat()}] equity={equity:.2f} deployed={deployed:.2f} "
          f"positions={len(positions)} candidates={len(candidates)} "
          f"fills={state.get('fills', 0)} halted={state.get('halted')}", flush=True)
    for c in candidates[:8]:
        print(f"  cand {c['price']:.3f} score={c['score']:.2f} "
              f"end={c['end']} {c['symbol']}", flush=True)

    if equity <= state["start_equity"] * (1 + BREAKER_PCT):
        state["halted"] = True

    # Exits first: take profit, stop the unfolding tail.
    for symbol, row in list(positions.items()):
        price = price_of.get(symbol)
        entry = state.get("entries", {}).get(symbol, {})
        entry_price = entry.get("price")
        if price is None:
            continue
        reason = None
        if price >= TP_PRICE:
            reason = "take-profit"
        elif price < STOP_FLOOR or (entry_price and price <= entry_price - STOP_DROP):
            reason = "stop"
        elif state.get("halted") and price < 0.90:
            reason = "breaker"
        if reason and not dry_run:
            print(f"EXIT {reason} {symbol} price={price:.3f} entry={entry_price}",
                  flush=True)
            venue.order(symbol, "sell", pos_qty(row))
            state.get("entries", {}).pop(symbol, None)
            positions.pop(symbol, None)

    if state.get("halted") or dry_run:
        return

    cluster_used = {}
    for symbol, row in positions.items():
        cl = cluster_of(held_names.get(symbol, symbol))
        cluster_used[cl] = cluster_used.get(cl, 0.0) + pos_value(row, price_of.get(symbol))
    gross_room = equity * MAX_GROSS_PCT - deployed
    placed = 0
    for cand in candidates:
        if placed >= MAX_NEW_PER_PASS or gross_room < MIN_ORDER_USD:
            break
        if cand["symbol"] in positions:
            continue
        pct = size_pct(cand["price"], cand["end"], now)
        usd = min(equity * pct, gross_room,
                  equity * MAX_CLUSTER_PCT - cluster_used.get(cand["cluster"], 0.0))
        if usd < MIN_ORDER_USD:
            continue
        qty = math.floor(usd / cand["price"] * 100) / 100.0
        if qty < 5:
            continue
        print(f"ENTER {cand['symbol']} price={cand['price']:.3f} "
              f"usd={usd:.0f} qty={qty:.2f} cluster={cand['cluster']}", flush=True)
        venue.order(cand["symbol"], "buy", qty)
        state.setdefault("entries", {})[cand["symbol"]] = {
            "price": cand["price"], "qty": qty, "name": cand["name"],
            "at": now.isoformat(),
        }
        cluster_used[cand["cluster"]] = cluster_used.get(cand["cluster"], 0.0) + usd
        gross_room -= usd
        placed += 1


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--once", action="store_true")
    args = ap.parse_args()
    dry = args.dry_run or os.environ.get("BOT_DRY_RUN") == "1"
    state_path = os.environ.get(
        "BOT_STATE", os.path.expanduser("~/.meridian-favorite-drift-state.json"))
    state = load_state(state_path)
    venue = Venue(os.environ.get("PREDICTED_API_URL", "https://api.predicted.gg"),
                  os.environ.get("CT_API_KEY", ""),
                  os.environ.get("RACE_COMMIT8", "00000000"), state)
    while True:
        try:
            run_once(venue, state, dry_run=dry)
        except Exception as exc:  # noqa: BLE001 - a pass must never kill the bot
            print(f"pass failed: {exc!r}", file=sys.stderr, flush=True)
        save_state(state_path, state)
        if args.once or dry or datetime.now(timezone.utc) >= RACE_END:
            break
        time.sleep(PASS_SECONDS)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
