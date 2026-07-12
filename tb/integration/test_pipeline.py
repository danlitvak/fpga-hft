"""End-to-end cocotb testbench for rtl/pipeline_top.sv.

feed (sw/feedgen.py) -> parser -> order book -> signal -> risk, scoreboarded
per message against the composed golden models (tb/common/models.py): every
output beat's 10 fields must match, and the pipeline's wire-to-decision
latency is asserted at exactly 5 cycles - both by independent testbench
counting and by the DUT's own on-die latency_counter.

Run:  python tb/integration/runtest.py    (repo root, with .venv active)
"""

import random
import sys
from pathlib import Path

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ReadOnly, RisingEdge

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))   # tb/
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "sw"))
from common.models import (  # noqa: E402
    SIG_BUY, SIG_HOLD, SIG_SELL, BookModel, RiskModel, SignalModel, pack,
)
from feedgen import OP_ADD, SIDE_ASK, SIDE_BID, MarketFeedGenerator  # noqa: E402

# Pipeline build parameters (runtest.py passes these to the RTL). Tightened so
# the fake feed reaches BUY/SELL signals, accepts, and reject reasons quickly:
# ORDER_QTY=10 @ px~1000 -> ~10k notional/order; POS_LIMIT=60 -> 6 same-way
# orders; NOTIONAL_LIMIT=150k -> ~15 accepted orders total; band 900..1100 is
# escapable by the feed's random walk.
PARAMS = {
    "depth": 8,
    "imb_thresh": 64,
    "order_qty": 10,
    "max_order_qty": 64,
    "px_min": 900,
    "px_max": 1100,
    "pos_limit": 60,
    "notional_limit": 150_000,
}
PW, QW, POSW = 16, 12, 24
EXPECTED_LATENCY = 5      # parser 1 + book 2 + signal 1 + risk 1


class PipelineModel:
    """Composition of the golden stage models + the order-generation glue."""

    def __init__(self):
        self.book = BookModel(depth=PARAMS["depth"], qw=QW)
        self.signal = SignalModel(imb_thresh=PARAMS["imb_thresh"])
        self.risk = RiskModel(PARAMS["max_order_qty"], PARAMS["px_min"],
                              PARAMS["px_max"], PARAMS["pos_limit"],
                              PARAMS["notional_limit"])

    def step(self, msg):
        self.book.apply(msg)
        sig_out = self.signal.evaluate(self.book.snapshot())
        req = sig_out["sig"] != SIG_HOLD
        side = 1 if sig_out["sig"] == SIG_BUY else 0
        px = sig_out["fwd_ask_px"] if side else sig_out["fwd_bid_px"]
        risk_out = self.risk.check(int(req), side, px, PARAMS["order_qty"])
        return {
            "sig": sig_out["sig"],
            "book_ok": sig_out["book_ok"],
            "mid_px_x2": sig_out["mid_px_x2"],
            "spread": sig_out["spread"],
            "imbalance": sig_out["imbalance"],
            **risk_out,
        }


def to_signed(v, bits):
    return v - (1 << bits) if v >= (1 << (bits - 1)) else v


def sample_outputs(dut):
    return {
        "sig": int(dut.sig.value),
        "book_ok": int(dut.book_ok.value),
        "mid_px_x2": int(dut.mid_px_x2.value),
        "spread": to_signed(int(dut.spread.value), PW + 1),
        "imbalance": to_signed(int(dut.imbalance.value), QW + 1),
        "checked": int(dut.checked.value),
        "accept": int(dut.accept.value),
        "reject_reasons": int(dut.reject_reasons.value),
        "position": to_signed(int(dut.position.value), POSW),
        "notional_used": int(dut.notional_used.value),
    }


async def reset_dut(dut):
    dut.rst.value = 1
    dut.s_valid.value = 0
    dut.s_data.value = 0
    dut.m_ready.value = 1
    for _ in range(3):
        await RisingEdge(dut.clk)
    dut.rst.value = 0
    await RisingEdge(dut.clk)


async def input_driver(dut, msgs, honor_gaps=False):
    for m in msgs:
        dut.s_data.value = pack(m)
        dut.s_valid.value = 1
        while True:
            await ReadOnly()
            sr = dut.s_ready.value
            accepted = sr.is_resolvable and int(sr) == 1
            await RisingEdge(dut.clk)
            if accepted:
                break
        if honor_gaps and m.get("gap"):
            dut.s_valid.value = 0
            for _ in range(m["gap"]):
                await RisingEdge(dut.clk)
    dut.s_valid.value = 0


async def output_monitor(dut, sink):
    while True:
        await ReadOnly()
        mv, mr = dut.m_valid.value, dut.m_ready.value
        if mv.is_resolvable and mr.is_resolvable and int(mv) == 1 and int(mr) == 1:
            sink.append(sample_outputs(dut))
        await RisingEdge(dut.clk)


async def ready_driver(dut, p_ready):
    while True:
        dut.m_ready.value = 1 if random.random() < p_ready else 0
        await RisingEdge(dut.clk)


async def collect(dut, sink, n, budget):
    for _ in range(budget):
        if len(sink) >= n:
            return
        await RisingEdge(dut.clk)


async def run_scoreboard(dut, msgs, budget, honor_gaps=False, name=""):
    model = PipelineModel()
    exp = [model.step(m) for m in msgs]
    sink = []
    cocotb.start_soon(output_monitor(dut, sink))
    await input_driver(dut, msgs, honor_gaps=honor_gaps)
    await collect(dut, sink, len(msgs), budget=budget)
    assert len(sink) >= len(msgs), f"{name}: got {len(sink)}/{len(msgs)} beats"
    for i, (e, g) in enumerate(zip(exp, sink)):
        assert g == e, f"{name} msg {i} ({msgs[i]}): expected {e}, got {g}"
    return exp, sink


# --- tests ---------------------------------------------------------------------
@cocotb.test()
async def test_e2e_feedgen_scoreboard(dut):
    """2000 fake-feed messages, gap-paced, all 10 output fields per beat vs the
    composed golden model; asserts the run actually exercised the interesting
    end-to-end behaviors (deterministic: seed 42)."""
    cocotb.start_soon(Clock(dut.clk, 10, unit="ns").start())
    await reset_dut(dut)

    n = 2000
    msgs = MarketFeedGenerator(seed=42, depth=PARAMS["depth"],
                               px_start=1000).messages(n)
    exp, _ = await run_scoreboard(dut, msgs, budget=n * 10 + 200,
                                  honor_gaps=True, name="feedgen")

    # coverage: this seed must genuinely exercise the pipeline end to end
    cov = {
        "buy": sum(1 for e in exp if e["sig"] == SIG_BUY),
        "sell": sum(1 for e in exp if e["sig"] == SIG_SELL),
        "accepted": sum(1 for e in exp if e["accept"]),
        "rejected": sum(1 for e in exp if e["checked"] and not e["accept"]),
        "not_ok_book": sum(1 for e in exp if not e["book_ok"]),
        "reasons_seen": set(),
    }
    for e in exp:
        for bit in range(4):
            if e["reject_reasons"] & (1 << bit):
                cov["reasons_seen"].add(bit)
    dut._log.info(f"e2e coverage: {cov}")
    assert cov["buy"] > 0 and cov["sell"] > 0, "need both BUY and SELL signals"
    assert cov["accepted"] > 0 and cov["rejected"] > 0
    assert cov["not_ok_book"] > 0, "need one-sided/crossed episodes"
    assert 1 in cov["reasons_seen"], "need a price-BAND reject (walk left the band)"
    assert 2 in cov["reasons_seen"], "need a POSITION-limit reject"
    assert 3 in cov["reasons_seen"], "need a NOTIONAL-limit reject"

    # any completed on-die measurement is a true empty-pipe latency == 5
    if int(dut.latency_valid.value):
        lat = int(dut.latency_cycles.value)
        assert lat == EXPECTED_LATENCY, f"on-die latency {lat} != {EXPECTED_LATENCY}"


@cocotb.test()
async def test_e2e_latency(dut):
    """Wire-to-decision latency of a message into an idle pipeline: exactly 5
    cycles, measured independently by the testbench AND the on-die counter."""
    cocotb.start_soon(Clock(dut.clk, 10, unit="ns").start())
    await reset_dut(dut)

    word = pack({"msg_type": OP_ADD, "symbol_id": 5, "price": 1000,
                 "quantity": 100, "side": SIDE_BID, "valid": 1})
    dut.s_data.value = word
    dut.s_valid.value = 1
    while True:
        await ReadOnly()
        accepted = dut.s_ready.value.is_resolvable and int(dut.s_ready.value) == 1
        await RisingEdge(dut.clk)
        if accepted:
            break
    dut.s_valid.value = 0

    cycles = 1
    while True:
        await ReadOnly()
        mv = dut.m_valid.value
        if mv.is_resolvable and int(mv) == 1:
            break
        await RisingEdge(dut.clk)
        cycles += 1
        assert cycles <= 64, "pipeline output never appeared within 64 cycles"

    assert cycles == EXPECTED_LATENCY, \
        f"tb-measured e2e latency {cycles} != {EXPECTED_LATENCY}"

    await RisingEdge(dut.clk)                       # let the counter register
    await ReadOnly()
    assert int(dut.latency_valid.value) == 1, "on-die probe must have fired"
    lat = int(dut.latency_cycles.value)
    assert lat == EXPECTED_LATENCY, f"on-die latency {lat} != {EXPECTED_LATENCY}"
    dut._log.info(f"Full pipeline latency = {cycles} cycles (tb) "
                  f"= {lat} cycles (on-die counter)")


@cocotb.test()
async def test_e2e_sustained_throughput(dut):
    """300 back-to-back messages: full pipeline sustains 1 msg/cycle."""
    cocotb.start_soon(Clock(dut.clk, 10, unit="ns").start())
    await reset_dut(dut)

    n = 300
    msgs = MarketFeedGenerator(seed=9, px_start=1000, p_gap=0.0).messages(n)
    model = PipelineModel()
    exp = [model.step(m) for m in msgs]
    sink = []
    cocotb.start_soon(output_monitor(dut, sink))

    cycles = 0
    drv = cocotb.start_soon(input_driver(dut, msgs))
    while len(sink) < n:
        await RisingEdge(dut.clk)
        cycles += 1
        assert cycles < n + 50, f"throughput: {len(sink)}/{n} after {cycles} cycles"
    await drv

    assert cycles <= n + EXPECTED_LATENCY + 2, \
        f"sustained: {n} msgs took {cycles} cycles (target n+{EXPECTED_LATENCY})"
    for i, (e, g) in enumerate(zip(exp, sink)):
        assert g == e, f"throughput msg {i}: expected {e}, got {g}"
    dut._log.info(f"Full pipeline throughput: {n} msgs in {cycles} cycles "
                  f"= {n/cycles:.3f} msg/cycle sustained")


@cocotb.test()
async def test_e2e_backpressure(dut):
    """600 fake-feed messages with a randomly stalling consumer: nothing lost,
    nothing corrupted, model still matches beat-for-beat."""
    cocotb.start_soon(Clock(dut.clk, 10, unit="ns").start())
    await reset_dut(dut)
    cocotb.start_soon(ready_driver(dut, p_ready=0.6))
    n = 600
    msgs = MarketFeedGenerator(seed=7, px_start=1000).messages(n)
    await run_scoreboard(dut, msgs, budget=n * 12 + 200, name="backpressure")


@cocotb.test()
async def test_e2e_latency_counter_rearms(dut):
    """The on-die probe re-arms: burst, drain, then a lone message must still
    measure exactly 5 (empty-pipe entries only)."""
    cocotb.start_soon(Clock(dut.clk, 10, unit="ns").start())
    await reset_dut(dut)

    gen = MarketFeedGenerator(seed=3, px_start=1000, p_gap=0.0)
    await input_driver(dut, gen.messages(50))       # burst
    for _ in range(20):                             # drain to empty
        await RisingEdge(dut.clk)

    await input_driver(dut, gen.messages(1))        # lone message, empty pipe
    for _ in range(EXPECTED_LATENCY + 3):
        await RisingEdge(dut.clk)
    await ReadOnly()
    assert int(dut.latency_valid.value) == 1
    lat = int(dut.latency_cycles.value)
    assert lat == EXPECTED_LATENCY, \
        f"re-armed measurement {lat} != {EXPECTED_LATENCY}"
