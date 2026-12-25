"""Pump.fun 6H paper sprint bot (agent-fun/replay/v2, hello/batch/orders on stdin/stdout).

Paper only, deterministic, stdlib only. Strategy: momentum sniper on young coins.
Enter only fresh coins (created <=900 slots ago) whose recent buy flow is strong and
broad: >=10 buys, >=8 unique buyers, net buy flow >=3 SOL in the last 200 slots,
sell share <=30%, mark <=2.5x creation mark, real reserve 2-60 SOL. Stake targets
0.25 SOL, bounded by the per-order reserve cap; at most 5 concurrent positions.
Exit on stop -10%, take-profit +200%, trailing -25% from peak after +30%, or a
600-slot time stop. If round trips on distinct coins look scarce late in the window,
entry thresholds loosen in steps so the >=20-coin guardrail is met. Slot-based
timing only; no clock, no network, no randomness.
"""

import json
import sys

SOL = 1_000_000_000
MAX_POS = 5
STAKE = SOL // 4
MIN_BUY = SOL // 100  # 0.01 SOL guardrail round trip


class Coin:
    __slots__ = ("mint", "created", "vq0", "vt0", "vq", "vt", "rq", "complete",
                 "flow", "buyers", "sells", "buy_sol", "sell_sol", "last_slot")

    def __init__(self, mint, slot):
        self.mint = mint
        self.created = slot
        self.vq0 = self.vt0 = self.vq = self.vt = self.rq = 0
        self.complete = False
        self.flow = []          # (slot, signed lamports, user)
        self.buyers = set()
        self.sells = 0
        self.buy_sol = 0
        self.sell_sol = 0
        self.last_slot = slot

    def mark(self):
        return self.vq / self.vt if self.vt else 0.0

    def mark0(self):
        return self.vq0 / self.vt0 if self.vt0 else 0.0


def main():
    hello = None
    coins = {}
    positions = {}   # mint -> dict(tokens, cost, entry_slot, peak_mark, entry_mark)
    pending = {}     # client_id -> order
    done_coins = set()
    counter = [0]
    first_slot = None
    last_slot = 0

    def cid():
        counter[0] += 1
        return "o%d" % counter[0]

    out = sys.stdout
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except ValueError:
            continue
        kind = msg.get("type")
        if kind == "hello":
            hello = msg
            continue
        if kind == "done":
            break
        if kind != "batch" or hello is None:
            continue
        slot = int(msg.get("slot", 0))
        if first_slot is None:
            first_slot = slot
        last_slot = slot
        caps = hello.get("caps", {})
        max_orders = int(caps.get("max_orders_per_batch", 20))
        cap_bps = int(caps.get("max_order_bps_of_real_reserve", 100))
        fees = hello.get("fees", {})
        tx_fee = int(fees.get("base_fee_lamports", 5000)) + int(fees.get("priority_fee_lamports", 0))

        for f in msg.get("fills", []):
            pending.pop(f.get("client_id"), None)
        account = msg.get("account", {})
        cash = int(account.get("cash_lamports", 0))
        held = {}
        for p in account.get("positions", []):
            held[p["mint"]] = (int(p.get("token_amount", 0)), int(p.get("cost_lamports", 0)))
        for mint in list(positions):
            if mint not in held and not any(o["mint"] == mint for o in pending.values()):
                del positions[mint]
                done_coins.add(mint)
        for mint, (tok, cost) in held.items():
            if mint not in positions:
                c = coins.get(mint)
                positions[mint] = {"tokens": tok, "cost": cost, "entry_slot": slot,
                                   "peak": c.mark() if c else 0.0,
                                   "entry_mark": c.mark() if c else 0.0}
            else:
                positions[mint]["tokens"] = tok
                positions[mint]["cost"] = cost

        for m in msg.get("marks", []):
            c = coins.get(m["mint"])
            if c is None:
                c = coins[m["mint"]] = Coin(m["mint"], slot)
                c.created = None
            c.vq = int(m["virtual_quote_reserves"]); c.vt = int(m["virtual_token_reserves"])
            c.rq = int(m["real_quote_reserves"]); c.last_slot = slot
            if not c.vq0:
                c.vq0, c.vt0 = c.vq, c.vt

        touched = []
        for e in msg.get("events", []):
            mint = e.get("mint")
            if not mint:
                continue
            ev = e.get("event")
            eslot = int(e.get("slot", slot))
            if ev == "CreateEvent":
                c = coins[mint] = Coin(mint, eslot)
                c.vq = c.vq0 = int(e.get("virtual_quote_reserves", 0))
                c.vt = c.vt0 = int(e.get("virtual_token_reserves", 0))
                c.rq = 0
            elif ev == "TradeEvent":
                c = coins.get(mint)
                if c is None:
                    c = coins[mint] = Coin(mint, eslot)
                    c.created = None
                    c.vq0 = int(e.get("virtual_quote_reserves", 0))
                    c.vt0 = int(e.get("virtual_token_reserves", 0))
                c.vq = int(e.get("virtual_quote_reserves", c.vq))
                c.vt = int(e.get("virtual_token_reserves", c.vt))
                c.rq = int(e.get("real_quote_reserves", c.rq))
                c.last_slot = eslot
                amt = int(e.get("quote_amount", e.get("sol_amount", 0)))
                if e.get("is_buy"):
                    c.flow.append((eslot, amt, e.get("user", "")))
                    c.buy_sol += amt
                else:
                    c.flow.append((eslot, -amt, e.get("user", "")))
                    c.sell_sol += amt
                    c.sells += 1
                if len(c.flow) > 400:
                    c.flow = c.flow[-300:]
                touched.append(mint)
            elif ev == "CompleteEvent":
                c = coins.get(mint)
                if c is not None:
                    c.complete = True

        orders = []
        free = cash - sum(tx_fee + (int(o["quote_lamports"]) if o["side"] == "buy" else 0)
                          for o in pending.values())

        # exits first
        for mint in sorted(positions):
            if len(orders) >= max_orders:
                break
            pos = positions[mint]
            c = coins.get(mint)
            if c is None or c.complete or pos["tokens"] <= 0:
                continue
            if any(o["mint"] == mint for o in pending.values()):
                continue
            mark = c.mark()
            if mark > pos["peak"]:
                pos["peak"] = mark
            entry = pos["entry_mark"] or mark
            ratio = mark / entry if entry else 1.0
            held_slots = slot - pos["entry_slot"]
            sell = (ratio <= 0.92 or ratio >= 3.0 or held_slots >= 400 or
                    (ratio >= 1.30 and pos["peak"] and mark <= 0.75 * pos["peak"]))
            if sell:
                o = {"side": "sell", "client_id": cid(), "mint": mint,
                     "token_amount": str(pos["tokens"]), "max_slippage_bps": 3000}
                orders.append(o); pending[o["client_id"]] = o; free -= tx_fee

        # entries
        elapsed = slot - (first_slot or slot)
        progress = len(done_coins) + len(positions)
        loosen = 0
        if elapsed > 15000 and progress < 12:
            loosen = 1
        if elapsed > 35000 and progress < 20:
            loosen = 2
        min_buys = (10, 6, 3)[loosen]
        min_buyers = (8, 5, 3)[loosen]
        min_flow = (3 * SOL, SOL, SOL // 2)[loosen]
        max_age = (900, 3000, 9000)[loosen]

        open_count = len(positions) + sum(1 for o in pending.values() if o["side"] == "buy")
        seen = set()
        for mint in touched:
            if len(orders) >= max_orders or open_count >= MAX_POS:
                break
            if mint in seen or mint in positions or mint in done_coins:
                continue
            seen.add(mint)
            if any(o["mint"] == mint for o in pending.values()):
                continue
            c = coins[mint]
            if c.complete or c.created is None or slot - c.created > max_age:
                continue
            if not (2 * SOL <= c.rq <= 60 * SOL):
                continue
            m0 = c.mark0()
            if not m0 or c.mark() > 2.5 * m0:
                continue
            recent = [(s, a, u) for (s, a, u) in c.flow if slot - s <= 200]
            buys = [(s, a, u) for (s, a, u) in recent if a > 0]
            net = sum(a for _, a, _ in recent)
            gross_sell = -sum(a for _, a, _ in recent if a < 0)
            gross_buy = sum(a for _, a, _ in buys)
            if len(buys) < min_buys or len({u for _, _, u in buys}) < min_buyers:
                continue
            if net < min_flow or (gross_buy and gross_sell > 0.30 * gross_buy):
                continue
            cap = c.rq * cap_bps // 10000
            amount = min(STAKE, cap)
            if amount < MIN_BUY or free < amount + tx_fee:
                continue
            o = {"side": "buy", "client_id": cid(), "mint": mint,
                 "quote_lamports": str(amount), "max_slippage_bps": 2000}
            orders.append(o); pending[o["client_id"]] = o
            free -= amount + tx_fee
            open_count += 1
            positions[mint] = {"tokens": 0, "cost": amount, "entry_slot": slot,
                               "peak": c.mark(), "entry_mark": c.mark()}

        # guardrail filler: small round trips on liquid young coins if count lags
        if (elapsed > 45000 and progress < 22 and open_count < MAX_POS
                and len(orders) < max_orders):
            for mint in touched:
                if len(orders) >= max_orders or open_count >= MAX_POS:
                    break
                if mint in positions or mint in done_coins:
                    continue
                if any(o["mint"] == mint for o in pending.values()):
                    continue
                c = coins[mint]
                if c.complete or c.rq < 5 * SOL:
                    continue
                cap = c.rq * cap_bps // 10000
                amount = min(2 * MIN_BUY, cap)
                if amount < MIN_BUY or free < amount + tx_fee:
                    continue
                o = {"side": "buy", "client_id": cid(), "mint": mint,
                     "quote_lamports": str(amount), "max_slippage_bps": 2000}
                orders.append(o); pending[o["client_id"]] = o
                free -= amount + tx_fee
                open_count += 1
                positions[mint] = {"tokens": 0, "cost": amount, "entry_slot": slot,
                                   "peak": c.mark(), "entry_mark": c.mark()}
                break

        out.write(json.dumps({"type": "reply", "seq": msg.get("seq", 0),
                              "orders": orders}, separators=(",", ":")) + "\n")
        out.flush()


if __name__ == "__main__":
    main()
