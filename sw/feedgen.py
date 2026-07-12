"""Fake exchange feed generator (Step 8, host side).

Generates plausible-but-adversarial market-data message streams in the
project's 38-bit wire format. Used two ways:

  * imported by the cocotb integration testbench (tb/integration/) as the
    stimulus source for full-pipeline simulation;
  * later (September, on hardware) as the message source for the UART sender
    that drives the real DE10-Lite.

The generator keeps its own rough mirror of the book so the stream contains
realistic structure - adds around a random-walking mid, modifies/deletes of
levels that exist, plus deliberate nastiness at tunable rates: ops on missing
prices, crossing bids/asks, malformed frames (valid=0), reserved opcodes,
zero quantities, and depth overflow. The mirror only shapes the stream; the
golden truth in simulation is tb/common/models.py.

CLI (writes a golden stimulus file):
    python sw/feedgen.py -n 1000 --seed 42 -o feed.hex        # hex words
    python sw/feedgen.py -n 1000 --seed 42 --csv feed.csv     # decoded fields
"""

import argparse
import random

# --- canonical wire format: (field, width), MSB-first in the packed word ------
FIELDS = [
    ("msg_type", 2),
    ("symbol_id", 6),
    ("price", 16),
    ("quantity", 12),
    ("side", 1),
    ("valid", 1),
]
MSG_BITS = sum(w for _, w in FIELDS)   # 38

OP_ADD, OP_MOD, OP_DEL, OP_RSVD = 0, 1, 2, 3
SIDE_BID, SIDE_ASK = 1, 0

PX_MAX_VAL = (1 << 16) - 1
QTY_MAX_VAL = (1 << 12) - 1


def pack(d):
    """Pack a {field: value} dict into the 38-bit wire word (MSB-first)."""
    word = 0
    for name, width in FIELDS:
        word = (word << width) | (d[name] & ((1 << width) - 1))
    return word


def unpack(word):
    """Split a 38-bit wire word back into a {field: value} dict."""
    out, shift = {}, 0
    for name, width in reversed(FIELDS):
        out[name] = (word >> shift) & ((1 << width) - 1)
        shift += width
    return out


class MarketFeedGenerator:
    """Seeded, deterministic stream of market-data messages."""

    def __init__(self, seed=42, depth=8, px_start=1000, walk=3, symbol=5,
                 p_malformed=0.03, p_rsvd=0.02, p_miss=0.10, p_cross=0.05,
                 p_uncross=0.7, p_gap=0.35, max_gap=6):
        self.rng = random.Random(seed)
        self.depth = depth
        self.mid = px_start
        self.walk = walk
        self.symbol = symbol
        self.p_malformed = p_malformed
        self.p_rsvd = p_rsvd
        self.p_miss = p_miss
        self.p_cross = p_cross
        self.p_uncross = p_uncross
        self.p_gap = p_gap
        self.max_gap = max_gap
        # rough mirror {side: {px: qty}} - stream shaping only, NOT the oracle
        self.mirror = {SIDE_BID: {}, SIDE_ASK: {}}

    def _mirror_apply(self, m):
        if not m["valid"] or m["msg_type"] == OP_RSVD:
            return
        book = self.mirror[m["side"]]
        op, px, qty = m["msg_type"], m["price"], m["quantity"]
        if op == OP_ADD and qty > 0:
            if px in book:
                book[px] = min(book[px] + qty, QTY_MAX_VAL)
            elif len(book) < self.depth:
                book[px] = qty
        elif op == OP_MOD and px in book:
            if qty == 0:
                del book[px]
            else:
                book[px] = qty
        elif op == OP_DEL and px in book:
            del book[px]

    def _msg(self, op, px, qty, side, valid=1):
        return {
            "msg_type": op,
            "symbol_id": self.symbol,
            "price": max(0, min(px, PX_MAX_VAL)),
            "quantity": max(0, min(qty, QTY_MAX_VAL)),
            "side": side,
            "valid": valid,
            # idle-cycle hint for pacing-aware testbenches (not packed)
            "gap": (self.rng.randint(1, self.max_gap)
                    if self.rng.random() < self.p_gap else 0),
        }

    def _rand_qty(self):
        r = self.rng.random()
        if r < 0.03:
            return 0                                   # zero-qty edge case
        if r < 0.08:
            return self.rng.randint(3800, QTY_MAX_VAL)  # near saturation
        return self.rng.randint(1, 400)

    def _crossing_level(self):
        """If the mirror book is crossed, return (side, px) of a level whose
        removal moves it toward uncrossing; else None."""
        bids, asks = self.mirror[SIDE_BID], self.mirror[SIDE_ASK]
        if not bids or not asks or max(bids) < min(asks):
            return None
        return ((SIDE_BID, max(bids)) if self.rng.random() < 0.5
                else (SIDE_ASK, min(asks)))

    def next_message(self):
        rng = self.rng
        self.mid = max(16, min(65500, self.mid + rng.randint(-self.walk, self.walk)))

        # crossed books resolve fast in real feeds: usually delete the
        # offending level next, so crossed episodes are short and transient
        crossing = self._crossing_level()
        if crossing and rng.random() < self.p_uncross:
            m = self._msg(OP_DEL, crossing[1], 0, crossing[0])
        elif rng.random() < self.p_rsvd:
            m = self._msg(OP_RSVD, self.mid, self._rand_qty(),
                          rng.choice([SIDE_BID, SIDE_ASK]))
        else:
            side = rng.choice([SIDE_BID, SIDE_ASK])
            book = self.mirror[side]
            r = rng.random()
            if r < 0.55 or not book:                   # ADD around a real spread
                off = rng.randint(0, 5)
                if rng.random() < self.p_cross:        # aggress across the mid
                    px = self.mid + (rng.randint(1, 4) if side == SIDE_BID
                                     else -rng.randint(1, 4))
                elif side == SIDE_BID:                 # passive: stay off the touch
                    px = self.mid - 1 - off
                else:
                    px = self.mid + 1 + off
                m = self._msg(OP_ADD, px, self._rand_qty(), side)
            else:                                      # MODIFY / DELETE
                op = OP_MOD if rng.random() < 0.6 else OP_DEL
                if rng.random() < self.p_miss:         # op on a missing price
                    px = self.mid + rng.randint(20, 60)
                else:
                    px = rng.choice(sorted(book))
                m = self._msg(op, px, self._rand_qty(), side)

        if rng.random() < self.p_malformed:
            m["valid"] = 0
        self._mirror_apply(m)
        return m

    def messages(self, n):
        return [self.next_message() for _ in range(n)]

    def words(self, n):
        return [pack(m) for m in self.messages(n)]


def main():
    ap = argparse.ArgumentParser(description="Fake exchange feed generator")
    ap.add_argument("-n", type=int, default=1000, help="number of messages")
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("-o", metavar="FILE", help="write packed words, hex, one/line")
    ap.add_argument("--csv", metavar="FILE", help="write decoded fields as CSV")
    args = ap.parse_args()

    gen = MarketFeedGenerator(seed=args.seed)
    msgs = gen.messages(args.n)

    if args.o:
        with open(args.o, "w", encoding="ascii") as f:
            for m in msgs:
                f.write(f"{pack(m):010x}\n")
        print(f"wrote {args.n} packed words -> {args.o}")
    if args.csv:
        cols = [name for name, _ in FIELDS] + ["gap"]
        with open(args.csv, "w", encoding="ascii") as f:
            f.write(",".join(cols) + "\n")
            for m in msgs:
                f.write(",".join(str(m[c]) for c in cols) + "\n")
        print(f"wrote {args.n} decoded messages -> {args.csv}")
    if not args.o and not args.csv:
        ops = [m["msg_type"] for m in msgs]
        print(f"{args.n} msgs (seed {args.seed}): "
              f"ADD {ops.count(OP_ADD)}, MOD {ops.count(OP_MOD)}, "
              f"DEL {ops.count(OP_DEL)}, RSVD {ops.count(OP_RSVD)}, "
              f"malformed {sum(1 for m in msgs if not m['valid'])}")


if __name__ == "__main__":
    main()
