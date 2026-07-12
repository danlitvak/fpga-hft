"""Golden reference models for the pipeline stages.

Single source of truth for message packing and stage semantics, shared by the
per-DUT testbenches (tb/*/test_*.py) and the integration testbench. Each model
mirrors its RTL module's documented contract, message for message.
"""

# --- message format: (field, width), MSB-first in the packed 38-bit word ------
FIELDS = [
    ("msg_type", 2),
    ("symbol_id", 6),
    ("price", 16),
    ("quantity", 12),
    ("side", 1),
    ("valid", 1),
]
MSG_BITS = sum(w for _, w in FIELDS)

OP_ADD, OP_MOD, OP_DEL, OP_RSVD = 0, 1, 2, 3
SIDE_BID, SIDE_ASK = 1, 0
SIG_HOLD, SIG_BUY, SIG_SELL = 0, 1, 2


def pack(d):
    """Pack a {field: value} dict into the 38-bit s_data word (MSB-first)."""
    word = 0
    for name, width in FIELDS:
        word = (word << width) | (d[name] & ((1 << width) - 1))
    return word


def unpack(word):
    """Split a 38-bit word back into a {field: value} dict."""
    out, shift = {}, 0
    for name, width in reversed(FIELDS):
        out[name] = (word >> shift) & ((1 << width) - 1)
        shift += width
    return out


class BookModel:
    """Mirror of rtl/order_book.sv: DEPTH levels/side, ADD/MOD/DEL semantics."""

    def __init__(self, depth=8, qw=12):
        self.depth = depth
        self.qmax = (1 << qw) - 1
        self.bids = {}  # price -> qty
        self.asks = {}

    def apply(self, msg):
        """Apply one parsed message. Returns dropped (True = no book change)."""
        if not msg["valid"]:
            return True
        book = self.bids if msg["side"] == SIDE_BID else self.asks
        op, px, qty = msg["msg_type"], msg["price"], msg["quantity"]
        if op == OP_ADD:
            if qty == 0:
                return True
            if px in book:
                book[px] = min(book[px] + qty, self.qmax)
                return False
            if len(book) >= self.depth:
                return True
            book[px] = qty
            return False
        if op == OP_MOD:
            if px not in book:
                return True
            if qty == 0:
                del book[px]
            else:
                book[px] = qty
            return False
        if op == OP_DEL:
            if px not in book:
                return True
            del book[px]
            return False
        return True  # OP_RSVD

    def snapshot(self):
        """Expected output beat: best bid/ask + crossed, matching RTL ports."""
        bb = max(self.bids) if self.bids else None
        ba = min(self.asks) if self.asks else None
        return {
            "best_bid_valid": int(bb is not None),
            "best_bid_px": bb if bb is not None else 0,
            "best_bid_qty": self.bids[bb] if bb is not None else 0,
            "best_ask_valid": int(ba is not None),
            "best_ask_px": ba if ba is not None else 0,
            "best_ask_qty": self.asks[ba] if ba is not None else 0,
            "crossed": int(bb is not None and ba is not None and bb >= ba),
        }


RJ_SIZE, RJ_BAND, RJ_POS, RJ_NOTIONAL = 1, 2, 4, 8  # reject_reasons bits


class RiskModel:
    """Mirror of rtl/risk_check.sv: stateful pre-trade limit gate."""

    def __init__(self, max_order_qty, px_min, px_max, pos_limit, notional_limit):
        self.max_order_qty = max_order_qty
        self.px_min = px_min
        self.px_max = px_max
        self.pos_limit = pos_limit
        self.notional_limit = notional_limit
        self.position = 0        # signed shares; buy +, sell -
        self.notional_used = 0   # cumulative px*qty of ACCEPTED orders

    def check(self, req, side=0, px=0, qty=0):
        """One input beat. req=0 beats pass through untouched.

        Returns the expected output beat {checked, accept, reject_reasons,
        position, notional_used} with post-decision state.
        """
        if not req:
            return {"checked": 0, "accept": 0, "reject_reasons": 0,
                    "position": self.position,
                    "notional_used": self.notional_used}
        reasons = 0
        if qty == 0 or qty > self.max_order_qty:
            reasons |= RJ_SIZE
        if px < self.px_min or px > self.px_max:
            reasons |= RJ_BAND
        new_pos = self.position + (qty if side else -qty)
        if abs(new_pos) > self.pos_limit:
            reasons |= RJ_POS
        if self.notional_used + px * qty > self.notional_limit:
            reasons |= RJ_NOTIONAL
        accept = reasons == 0
        if accept:
            self.position = new_pos
            self.notional_used += px * qty
        return {"checked": 1, "accept": int(accept), "reject_reasons": reasons,
                "position": self.position, "notional_used": self.notional_used}


class SignalModel:
    """Mirror of rtl/signal_engine.sv: fixed-point decision math + signal."""

    def __init__(self, imb_thresh=64):
        self.thresh = imb_thresh

    def evaluate(self, snap):
        """Evaluate one book snapshot beat -> expected signal-stage outputs.

        (Plain method, unrelated to Python's builtin eval - no code execution.)
        """
        both = snap["best_bid_valid"] and snap["best_ask_valid"]
        ok = bool(both and not snap["crossed"])
        if both:
            mid2 = snap["best_bid_px"] + snap["best_ask_px"]   # half-tick units
            spread = snap["best_ask_px"] - snap["best_bid_px"]
            imb = snap["best_bid_qty"] - snap["best_ask_qty"]
        else:
            mid2 = spread = imb = 0
        if ok and imb > self.thresh:
            sig = SIG_BUY
        elif ok and imb < -self.thresh:
            sig = SIG_SELL
        else:
            sig = SIG_HOLD
        return {
            "sig": sig,
            "mid_px_x2": mid2,
            "spread": spread,
            "imbalance": imb,
            "book_ok": int(ok),
            "fwd_bid_px": snap["best_bid_px"],
            "fwd_ask_px": snap["best_ask_px"],
        }
