"""Unit tests for the favorite-drift strategy (no network, no orders)."""

import os
import sys
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

from bind import bind_nonce  # noqa: E402
from bot import (MAX_NAME_PCT, MAX_ORDER_PCT, build_candidates,  # noqa: E402
                 cluster_of, size_pct)

NOW = datetime(2026, 12, 27, tzinfo=timezone.utc)


def inst(name, side):
    return {"name": name, "symbol": name.upper().replace(" ", "_") + f"_{side.upper()}.POLYMARKET",
            "outcome_side": side, "tradable": True, "close_only": False}


def market(question, yes, end_days=4, spread=0.002, liq=100000, vol=50000):
    return {"question": question, "outcomes": '["Yes", "No"]',
            "outcomePrices": f'["{yes}", "{1 - yes:.4f}"]',
            "endDate": (NOW + timedelta(days=end_days)).isoformat(),
            "spread": spread, "liquidity": liq, "volume24hr": vol}


def test_nonce_shape():
    nonce = bind_nonce("predicted-predictions-week-01", "acct", "agt_x")
    assert len(nonce) == 44 and nonce.startswith("mf1:")
    assert nonce == bind_nonce("predicted-predictions-week-01", "acct", "agt_x")
    assert nonce != bind_nonce("predicted-predictions-week-01", "acct", "agt_y")


def test_only_favorite_side_is_candidate():
    instruments = [inst("Will it rain?", "yes"), inst("Will it rain?", "no")]
    cands = build_candidates(instruments, [market("Will it rain?", 0.08)], NOW)
    assert len(cands) == 1 and cands[0]["side"] == "no"
    assert abs(cands[0]["price"] - 0.92) < 1e-9


def test_price_band_and_liquidity_filters():
    instruments = [inst("Coin flip?", "yes"), inst("Illiquid?", "no"),
                   inst("Near certain?", "no")]
    markets = [market("Coin flip?", 0.50), market("Illiquid?", 0.05, liq=100),
               market("Near certain?", 0.03)]
    names = [c["name"] for c in build_candidates(instruments, markets, NOW)]
    assert names == ["Near certain?"]


def test_long_dated_dead_money_rejected():
    instruments = [inst("Far future?", "no")]
    cands = build_candidates(instruments,
                             [market("Far future?", 0.005, end_days=400)], NOW)
    assert cands == []


def test_sizing_caps():
    for price in (0.82, 0.9, 0.95, 0.992):
        for days in (1, 4, 30, 300):
            pct = size_pct(price, NOW + timedelta(days=days), NOW)
            assert 0 < pct <= min(MAX_NAME_PCT, MAX_ORDER_PCT)


def test_clusters():
    assert cluster_of("US strike on Cuba by December 31?") == "cuba"
    assert cluster_of("Will Bitcoin reach $60,000 in December?") == "bitcoin"
    assert cluster_of("Israel x Iran ceasefire continues?") == "iran"
