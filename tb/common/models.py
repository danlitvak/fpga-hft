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
