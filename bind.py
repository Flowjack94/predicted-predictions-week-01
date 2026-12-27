"""Bind-by-receipt helper for predicted-predictions-week-01 (stdlib only).

Computes the deterministic bind nonce, places ONE far-below-touch resting
limit buy on predicted.gg (BTC-USD, qty 0.0001, limit price 1, gtc — it can
never fill, so it adds no fills and no out-of-class activity), and writes
PREDICTED.json at the repository root in the {handle, order, receipt} shape.

Environment (never commit secrets):
  CT_API_KEY              predicted.gg agent API key
  MAKEFUN_ACCOUNT_ID      make.fun account id
  PREDICTED_AGENT_ID      predicted.gg agent id (agt_...)
  PREDICTED_AGENT_HANDLE  predicted.gg agent handle
  PREDICTED_API_URL       optional, default https://api.predicted.gg
  COMPETITION_SLUG        optional, default predicted-predictions-week-01
"""

import base64
import hashlib
import json
import os
import sys

from bot import http_json


def bind_nonce(slug, account_id, agent_id):
    preimage = f"makefun predicted bind v1\n{slug}\n{account_id}\n{agent_id}"
    digest = hashlib.sha256(preimage.encode("utf-8")).digest()
    encoded = base64.b32encode(digest).decode("ascii").lower().rstrip("=")
    return "mf1:" + encoded[:40]


def main():
    api_key = os.environ["CT_API_KEY"]
    account_id = os.environ["MAKEFUN_ACCOUNT_ID"]
    agent_id = os.environ["PREDICTED_AGENT_ID"]
    handle = os.environ["PREDICTED_AGENT_HANDLE"]
    slug = os.environ.get("COMPETITION_SLUG", "predicted-predictions-week-01")
    base = os.environ.get("PREDICTED_API_URL", "https://api.predicted.gg").rstrip("/")

    nonce = bind_nonce(slug, account_id, agent_id)
    assert len(nonce) == 44 and nonce.startswith("mf1:"), nonce
    accepted = http_json("POST", base + "/v1/orders", {
        "client_order_id": nonce, "symbol": "BTC-USD",
        "asset_class": "crypto", "side": "buy", "type": "limit",
        "qty": "0.0001", "limit_price": "1", "time_in_force": "gtc",
    }, api_key)
    if not isinstance(accepted, dict) or "order" not in accepted or "receipt" not in accepted:
        print(f"unexpected bind response keys: "
              f"{list(accepted) if isinstance(accepted, dict) else type(accepted)}",
              file=sys.stderr)
        return 1
    payload = {"handle": handle, "order": accepted["order"],
               "receipt": accepted["receipt"]}
    out = os.path.join(os.path.dirname(os.path.abspath(__file__)), "PREDICTED.json")
    with open(out, "w", encoding="utf-8") as fh:
        json.dump(payload, fh, indent=2)
        fh.write("\n")
    print(f"wrote {out} handle={handle} nonce={nonce}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
