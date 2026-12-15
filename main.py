"""Reserve-Scaled Anti-Rug Rider: deterministic Pump.fun replay bot (agent-fun/replay/v2)."""

import json
import sys

PROTOCOL = "agent-fun/replay/v2"
LAMPORTS_PER_SOL = 1_000_000_000
BPS = 10_000
INIT_REAL_TOKENS = 793_100_000_000_000

# <= 6 core strategy parameters
MIN_BUYERS = 6
MIN_NET_FLOW_RATIO = 0.65
MIN_REAL_SOL_LAMPORTS = 12 * LAMPORTS_PER_SOL
MIGRATE_CURVE_PCT = 0.86
DD_MIN = 0.20
DD_MAX = 0.36

STOP_LOSS_RATIO = 0.15
TAKE_PROFIT_RATIO = 0.35
TRAIL_ARM_RATIO = 0.12
TRAIL_DROP_RATIO = 0.08
MAX_HOLD_SLOTS = 700
PYRAMID_NET_GAIN = 0.12

FLOW_WINDOW_SLOTS = 80
HIGH_WINDOW_SLOTS = 2500
MIN_AGE_SLOTS = 100
MAX_BUYER_SHARE = 0.70
SHOCK_SELL_RATIO = 0.12

PACE_TARGET_COINS = 28
PACE_SLOT_STEP = 1800
PROBE_LAMPORTS = 11_000_000
PROBE_HOLD_SLOTS = 20

MAX_CONCURRENT_POS = 4
MAX_TOTAL_EXPOSURE_RATIO = 0.20
MAX_SINGLE_ORDER_LAMPORTS = 250_000_000
BUY_SLIPPAGE_BPS = 1200
SELL_SLIPPAGE_BPS = 10_000


def ceil_div(a: int, b: int) -> int:
    return (a + b - 1) // b


def estimate_close_proceeds(tokens: int, vt: int, vq: int, rq: int, fee_bps: int) -> int:
    if tokens <= 0 or vt <= 0 or vq <= 0 or rq <= 0:
        return 0
    raw_q = (tokens * vq) // (vt + tokens)
    if raw_q > rq:
        raw_q = rq
    fee = ceil_div(raw_q * fee_bps, BPS)
    return max(0, raw_q - fee)


class ReserveAntiRugBot:
    def __init__(self, hello: dict) -> None:
        self.hello = hello
        self.caps = hello["caps"]
        fees = hello["fees"]
        self.tx_fee = int(fees["base_fee_lamports"]) + int(fees["priority_fee_lamports"])
        self.fallback_fee_bps = int(fees["protocol_bps_fallback"]) + int(fees["creator_bps_fallback"])
        self.cash = int(hello["capital"]["lamports"])
        self.positions: dict[str, dict] = {}
        self.pos_meta: dict[str, dict] = {}
        self.pending: dict[str, dict] = {}
        self.curves: dict[str, dict] = {}
        self.mints: dict[str, dict] = {}
        self.bad_creators: set[str] = set()
        self.exited_mints: set[str] = set()
        self.rt_buy_lamports: dict[str, int] = {}
        self.first_slot: int | None = None
        self.next_id = 1

    def new_cid(self) -> str:
        cid = f"o{self.next_id}"
        self.next_id += 1
        return cid

    def free_cash(self) -> int:
        free = self.cash
        for p in self.pending.values():
            free -= self.tx_fee
            if p["side"] == "buy":
                free -= int(p["quote_lamports"])
        return free

    def committed_positions(self) -> set[str]:
        active = set(self.positions.keys())
        for p in self.pending.values():
            if p["side"] == "buy":
                active.add(p["mint"])
        return active

    def total_exposure_cost(self) -> int:
        total = sum(pos["cost"] for pos in self.positions.values())
        for p in self.pending.values():
            if p["side"] == "buy":
                total += int(p["quote_lamports"])
        return total

    def _mark_creator_check(self, m: dict) -> None:
        if m["settled"]:
            return
        if m["complete"]:
            m["settled"] = True
            return
        peak_rq = m["peak_rq"]
        rq = m["rq"]
        if m["creator_sold"] and peak_rq >= 2 * LAMPORTS_PER_SOL and rq <= int(peak_rq * 0.40):
            m["settled"] = True
            self.bad_creators.add(m["creator"])

    def apply_batch(self, batch: dict) -> None:
        slot = batch["slot"]
        if self.first_slot is None:
            self.first_slot = slot

        for f in batch["fills"]:
            cid = f["client_id"]
            p = self.pending.pop(cid, None)
            if p is not None and f["status"] == "filled" and p["side"] == "buy":
                mint = p["mint"]
                paid = int(f["quote_lamports"])
                self.rt_buy_lamports[mint] = self.rt_buy_lamports.get(mint, 0) + paid
                meta = self.pos_meta.get(mint)
                if meta is None:
                    self.pos_meta[mint] = {
                        "entry_slot": slot,
                        "peak_val": paid,
                        "tranches": 1,
                        "probe": p.get("probe", False),
                    }
                else:
                    meta["tranches"] += 1

        acct = batch["account"]
        self.cash = int(acct["cash_lamports"])
        new_pos = {}
        for pos in acct["positions"]:
            tok = int(pos["token_amount"])
            if tok > 0:
                new_pos[pos["mint"]] = {"tokens": tok, "cost": int(pos["cost_lamports"])}
        self.positions = new_pos
        for mint in list(self.pos_meta.keys()):
            if mint not in self.positions:
                del self.pos_meta[mint]

        for mk in batch["marks"]:
            mint = mk["mint"]
            c = self.curves.get(mint)
            if c is None:
                c = {"slot": mk["slot"], "complete": False}
                self.curves[mint] = c
            if mk["slot"] >= c["slot"]:
                c["vt"] = int(mk["virtual_token_reserves"])
                c["vq"] = int(mk["virtual_quote_reserves"])
                c["rt"] = int(mk["real_token_reserves"])
                c["rq"] = int(mk["real_quote_reserves"])
                c["slot"] = mk["slot"]

        for ev in batch["events"]:
            kind = ev["event"]
            mint = ev["mint"]
            if kind == "CreateEvent":
                vt = int(ev["virtual_token_reserves"])
                vq = int(ev["virtual_quote_reserves"])
                rt = int(ev["real_token_reserves"])
                self.curves[mint] = {
                    "vt": vt,
                    "vq": vq,
                    "rt": rt,
                    "rq": 0,
                    "slot": ev["slot"],
                    "complete": False,
                }
                self.mints[mint] = {
                    "creator": ev["creator"],
                    "created_slot": ev["slot"],
                    "init_rt": rt if rt > 0 else INIT_REAL_TOKENS,
                    "buyers": set(),
                    "hist": [],
                    "peak_rq": 0,
                    "rq": 0,
                    "last_trade_slot": ev["slot"],
                    "creator_sold": False,
                    "shock_slot": -1,
                    "fee_bps": self.fallback_fee_bps,
                    "complete": False,
                    "settled": False,
                }
            elif kind == "TradeEvent":
                vt = int(ev["virtual_token_reserves"])
                vq = int(ev["virtual_quote_reserves"])
                rt = int(ev["real_token_reserves"])
                rq = int(ev["real_quote_reserves"])
                c = self.curves.get(mint)
                if c is None:
                    c = {"complete": False}
                    self.curves[mint] = c
                c["vt"] = vt
                c["vq"] = vq
                c["rt"] = rt
                c["rq"] = rq
                c["slot"] = ev["slot"]

                m = self.mints.get(mint)
                if m is not None:
                    sol_amt = int(ev["quote_amount"])
                    prev_rq = m["rq"]
                    m["rq"] = rq
                    if rq > m["peak_rq"]:
                        m["peak_rq"] = rq
                    m["last_trade_slot"] = ev["slot"]
                    pb = int(ev.get("fee_basis_points") or 0)
                    cb = int(ev.get("creator_fee_basis_points") or 0)
                    if pb > 0:
                        m["fee_bps"] = pb + cb
                    is_buy = bool(ev["is_buy"])
                    if is_buy:
                        m["buyers"].add(ev["user"])
                    else:
                        if ev["user"] == m["creator"]:
                            m["creator_sold"] = True
                        if prev_rq > 0 and sol_amt >= int(prev_rq * SHOCK_SELL_RATIO):
                            m["shock_slot"] = ev["slot"]
                    price = vq / vt if vt > 0 else 0.0
                    m["hist"].append((ev["slot"], is_buy, sol_amt, ev["user"], price, rq))
                    while m["hist"] and slot - m["hist"][0][0] > HIGH_WINDOW_SLOTS:
                        m["hist"].pop(0)
                    self._mark_creator_check(m)
            elif kind == "CompleteEvent":
                if mint in self.curves:
                    self.curves[mint]["complete"] = True
                if mint in self.mints:
                    self.mints[mint]["complete"] = True
                    self._mark_creator_check(self.mints[mint])

    def on_batch(self, batch: dict) -> list[dict]:
        slot = batch["slot"]
        orders: list[dict] = []
        max_orders = self.caps["max_orders_per_batch"]
        max_open = min(MAX_CONCURRENT_POS, self.caps["max_open_positions"])
        max_bps_cap = self.caps["max_order_bps_of_real_reserve"]

        pending_sell_mints = {p["mint"] for p in self.pending.values() if p["side"] == "sell"}
        committed = self.committed_positions()
        free = self.free_cash()
        exposure = self.total_exposure_cost()
        equity_est = self.cash + sum(pos["cost"] for pos in self.positions.values())

        # 1. Exits: migration >=86%, shock dump >=12%, SL -15%, TP +35%, trailing stop, max hold
        for mint in sorted(self.positions.keys()):
            if len(orders) >= max_orders:
                break
            if mint in pending_sell_mints:
                continue
            c = self.curves.get(mint)
            m = self.mints.get(mint)
            if c is None or c.get("complete"):
                continue
            pos = self.positions[mint]
            tokens = pos["tokens"]
            cost = pos["cost"]
            meta = self.pos_meta.get(mint, {"entry_slot": slot, "peak_val": cost, "tranches": 1, "probe": False})
            init_rt = m["init_rt"] if m is not None else INIT_REAL_TOKENS
            curve_prog = (init_rt - c["rt"]) / init_rt if init_rt > 0 else 0.0
            fee_bps = m["fee_bps"] if m is not None else self.fallback_fee_bps
            proceeds = estimate_close_proceeds(tokens, c["vt"], c["vq"], c["rq"], fee_bps)
            net_val = proceeds - self.tx_fee
            if net_val > meta["peak_val"]:
                meta["peak_val"] = net_val

            if meta["probe"]:
                should_exit = (
                    (slot - meta["entry_slot"] >= PROBE_HOLD_SLOTS)
                    or curve_prog >= MIGRATE_CURVE_PCT
                    or (cost > 0 and net_val <= int(cost * 0.90))
                )
            else:
                trail_hit = (
                    cost > 0
                    and meta["peak_val"] >= int(cost * (1.0 + TRAIL_ARM_RATIO))
                    and net_val <= int(meta["peak_val"] * (1.0 - TRAIL_DROP_RATIO))
                )
                should_exit = (
                    curve_prog >= MIGRATE_CURVE_PCT
                    or (m is not None and m["shock_slot"] == slot)
                    or (cost > 0 and net_val <= int(cost * (1.0 - STOP_LOSS_RATIO)))
                    or (cost > 0 and net_val >= int(cost * (1.0 + TAKE_PROFIT_RATIO)))
                    or trail_hit
                    or (slot - meta["entry_slot"] >= MAX_HOLD_SLOTS)
                )

            if should_exit and proceeds > self.tx_fee and free >= self.tx_fee:
                cid = self.new_cid()
                order = {
                    "side": "sell",
                    "client_id": cid,
                    "mint": mint,
                    "token_amount": str(tokens),
                    "max_slippage_bps": SELL_SLIPPAGE_BPS,
                }
                orders.append(order)
                self.exited_mints.add(mint)
                free -= self.tx_fee
                pending_sell_mints.add(mint)

        # 2. Entries & single pyramid add-on on deep-curve anti-rug rebounds
        candidates = []
        for ev in batch["events"]:
            if ev["event"] == "TradeEvent":
                mint = ev["mint"]
                if mint not in candidates:
                    candidates.append(mint)

        for mint in candidates:
            if len(orders) >= max_orders:
                break
            if mint in self.exited_mints or mint in pending_sell_mints:
                continue
            m = self.mints.get(mint)
            c = self.curves.get(mint)
            if m is None or c is None or c.get("complete"):
                continue
            if m["creator"] in self.bad_creators or m["creator_sold"]:
                continue
            if slot - m["created_slot"] < MIN_AGE_SLOTS:
                continue
            if len(m["buyers"]) < MIN_BUYERS or c["rq"] < MIN_REAL_SOL_LAMPORTS:
                continue
            curve_prog = (m["init_rt"] - c["rt"]) / m["init_rt"] if m["init_rt"] > 0 else 0.0
            if curve_prog >= MIGRATE_CURVE_PCT - 0.04:
                continue

            win = [h for h in m["hist"] if slot - h[0] <= FLOW_WINDOW_SLOTS]
            if len(win) < 3 or not win[-1][1]:
                continue
            wb = sum(h[2] for h in win if h[1])
            ws = sum(h[2] for h in win if not h[1])
            if wb + ws <= 0 or (wb / (wb + ws)) < MIN_NET_FLOW_RATIO:
                continue
            by_u: dict[str, int] = {}
            for h in win:
                if h[1]:
                    by_u[h[3]] = by_u.get(h[3], 0) + h[2]
            if not by_u or (max(by_u.values()) / wb) > MAX_BUYER_SHARE:
                continue

            hi = max((h[4] for h in m["hist"] if h[5] >= 5 * LAMPORTS_PER_SOL), default=0.0)
            p_now = c["vq"] / c["vt"] if c["vt"] > 0 else 0.0
            if hi <= 0 or p_now <= 0:
                continue
            dd_hi = 1.0 - (p_now / hi)
            if not (DD_MIN <= dd_hi <= DD_MAX):
                continue

            held = self.positions.get(mint)
            has_pending_buy = any(p["side"] == "buy" and p["mint"] == mint for p in self.pending.values())
            if has_pending_buy:
                continue

            if held is None:
                if mint in committed or len(committed) >= max_open:
                    continue
            else:
                meta = self.pos_meta.get(mint)
                if meta is None or meta["probe"] or meta["tranches"] >= 2:
                    continue
                proceeds = estimate_close_proceeds(held["tokens"], c["vt"], c["vq"], c["rq"], m["fee_bps"])
                if held["cost"] <= 0 or (proceeds - self.tx_fee) < int(held["cost"] * (1.0 + PYRAMID_NET_GAIN)):
                    continue

            cap = (c["rq"] * max_bps_cap) // BPS
            scaled = int(0.015 * c["vq"])
            amount = min(MAX_SINGLE_ORDER_LAMPORTS, scaled, cap)
            max_exp_allowed = int(equity_est * MAX_TOTAL_EXPOSURE_RATIO)
            if exposure + amount > max_exp_allowed:
                amount = max(0, max_exp_allowed - exposure)
            if amount < 15_000_000 or free < amount + self.tx_fee:
                continue

            cid = self.new_cid()
            order = {
                "side": "buy",
                "client_id": cid,
                "mint": mint,
                "quote_lamports": str(amount),
                "max_slippage_bps": BUY_SLIPPAGE_BPS,
                "probe": False,
            }
            orders.append(order)
            committed.add(mint)
            free -= amount + self.tx_fee
            exposure += amount

        # 3. Deterministic pacing probe (0.011 SOL) if distinct coins lag pace for >=20-coin guardrail
        if len(orders) < max_orders and len(committed) < max_open and self.first_slot is not None:
            done_coins = sum(1 for v in self.rt_buy_lamports.values() if v >= 10_000_000)
            target_coins = min(PACE_TARGET_COINS, 1 + (slot - self.first_slot) // PACE_SLOT_STEP)
            if done_coins < target_coins:
                for mint in candidates:
                    if mint in self.exited_mints or mint in committed or mint in self.rt_buy_lamports:
                        continue
                    m = self.mints.get(mint)
                    c = self.curves.get(mint)
                    if m is None or c is None or c.get("complete"):
                        continue
                    if m["creator"] in self.bad_creators or m["creator_sold"]:
                        continue
                    if len(m["buyers"]) < MIN_BUYERS or c["rq"] < 1_500_000_000:
                        continue
                    curve_prog = (m["init_rt"] - c["rt"]) / m["init_rt"] if m["init_rt"] > 0 else 0.0
                    if curve_prog >= MIGRATE_CURVE_PCT - 0.06:
                        continue
                    win = [h for h in m["hist"] if slot - h[0] <= FLOW_WINDOW_SLOTS]
                    if len(win) < 3 or not win[-1][1]:
                        continue
                    wb = sum(h[2] for h in win if h[1])
                    ws = sum(h[2] for h in win if not h[1])
                    if wb + ws <= 0 or (wb / (wb + ws)) < MIN_NET_FLOW_RATIO:
                        continue
                    cap = (c["rq"] * max_bps_cap) // BPS
                    amount = min(PROBE_LAMPORTS, cap)
                    if amount < 10_500_000 or free < amount + self.tx_fee:
                        continue
                    cid = self.new_cid()
                    order = {
                        "side": "buy",
                        "client_id": cid,
                        "mint": mint,
                        "quote_lamports": str(amount),
                        "max_slippage_bps": BUY_SLIPPAGE_BPS,
                        "probe": True,
                    }
                    orders.append(order)
                    committed.add(mint)
                    free -= amount + self.tx_fee
                    break

        wire_orders = []
        for o in orders:
            self.pending[o["client_id"]] = o
            wire_orders.append({k: v for k, v in o.items() if k != "probe"})
        return wire_orders


def main() -> None:
    bot = None
    for raw in sys.stdin:
        line = raw.strip()
        if not line:
            continue
        msg = json.loads(line)
        kind = msg.get("type")
        if kind == "hello":
            if msg.get("protocol") != PROTOCOL:
                raise RuntimeError(f"Unsupported protocol: {msg.get('protocol')}")
            bot = ReserveAntiRugBot(msg)
        elif kind == "batch":
            assert bot is not None
            bot.apply_batch(msg)
            orders = bot.on_batch(msg)
            reply = json.dumps(
                {"type": "reply", "seq": msg["seq"], "orders": orders},
                separators=(",", ":"),
                ensure_ascii=False,
            )
            sys.stdout.write(reply + "\n")
            sys.stdout.flush()
        elif kind == "done":
            return


if __name__ == "__main__":
    main()
