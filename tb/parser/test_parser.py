"""cocotb testbench for rtl/parser.sv (Step 1: binary market-data parser).

Test-driven: this suite encodes the parser's contract as checks. It is RED against
the stubbed rtl/parser.sv and goes GREEN as you implement the module.

Run:  python tb/parser/runtest.py    (repo root, with .venv active)
"""

import random

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import RisingEdge, ReadOnly

# --- message model: (field, width), MSB-first in s_data[37:0] ----------------
FIELDS = [
    ("msg_type", 2),
    ("symbol_id", 6),
    ("price", 16),
    ("quantity", 12),
    ("side", 1),
    ("valid", 1),
]


def pack(d):
    """Pack a {field: value} dict into the 38-bit s_data word (MSB-first)."""
    word = 0
    for name, width in FIELDS:
        word = (word << width) | (d[name] & ((1 << width) - 1))
    return word


def unpack(word):
    """Reference model: split a 38-bit word back into fields."""
    out, shift = {}, 0
    for name, width in reversed(FIELDS):
        out[name] = (word >> shift) & ((1 << width) - 1)
        shift += width
    return out


def rand_fields():
    return {name: random.getrandbits(width) for name, width in FIELDS}


# --- helpers -----------------------------------------------------------------
def sample_outputs(dut):
    return {
        "msg_type": int(dut.msg_type.value),
        "symbol_id": int(dut.symbol_id.value),
        "price": int(dut.price.value),
        "quantity": int(dut.quantity.value),
        "side": int(dut.side.value),
        "valid": int(dut.msg_valid_flag.value),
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


async def input_driver(dut, words):
    """Drive packed words onto the input stream, respecting s_ready."""
    for w in words:
        dut.s_data.value = w
        dut.s_valid.value = 1
        while True:
            await ReadOnly()
            sr = dut.s_ready.value
            accepted = sr.is_resolvable and int(sr) == 1
            await RisingEdge(dut.clk)
            if accepted:
                break
    dut.s_valid.value = 0


async def output_monitor(dut, sink):
    """Record parsed outputs whenever an output beat transfers."""
    while True:
        await ReadOnly()
        mv, mr = dut.m_valid.value, dut.m_ready.value
        if mv.is_resolvable and mr.is_resolvable and int(mv) == 1 and int(mr) == 1:
            sink.append(sample_outputs(dut))
        await RisingEdge(dut.clk)


async def ready_driver(dut, p_ready=0.6):
    """Randomly stall the output stream to exercise backpressure."""
    while True:
        dut.m_ready.value = 1 if random.random() < p_ready else 0
        await RisingEdge(dut.clk)


async def collect(dut, sink, n, budget):
    """Advance up to `budget` cycles until `n` outputs are collected."""
    for _ in range(budget):
        if len(sink) >= n:
            return
        await RisingEdge(dut.clk)


# --- tests -------------------------------------------------------------------
@cocotb.test()
async def test_reset_idle(dut):
    """After reset with no input, the parser must not assert m_valid."""
    cocotb.start_soon(Clock(dut.clk, 10, unit="ns").start())
    await reset_dut(dut)
    await ReadOnly()
    assert int(dut.m_valid.value) == 0, "m_valid must be low after reset with no input"


@cocotb.test()
async def test_directed(dut):
    """Three hand-built messages, exact field-by-field check."""
    cocotb.start_soon(Clock(dut.clk, 10, unit="ns").start())
    await reset_dut(dut)
    dut.m_ready.value = 1

    cases = [
        {"msg_type": 1, "symbol_id": 5,  "price": 0x1234, "quantity": 42,   "side": 1, "valid": 1},
        {"msg_type": 0, "symbol_id": 63, "price": 0xFFFF, "quantity": 4095, "side": 0, "valid": 1},
        {"msg_type": 2, "symbol_id": 0,  "price": 0x0000, "quantity": 0,    "side": 1, "valid": 0},
    ]
    sink = []
    cocotb.start_soon(output_monitor(dut, sink))
    await input_driver(dut, [pack(c) for c in cases])
    await collect(dut, sink, len(cases), budget=50)

    assert len(sink) >= len(cases), (
        f"got {len(sink)}/{len(cases)} parsed messages - is m_valid implemented?")
    for i, c in enumerate(cases):
        assert sink[i] == c, f"case {i}: expected {c}, got {sink[i]}"


@cocotb.test()
async def test_random_throughput(dut):
    """200 random back-to-back messages at 1/cycle; scoreboard every field."""
    cocotb.start_soon(Clock(dut.clk, 10, unit="ns").start())
    await reset_dut(dut)
    dut.m_ready.value = 1

    n = 200
    words = [pack(rand_fields()) for _ in range(n)]
    expected = [unpack(w) for w in words]
    sink = []
    cocotb.start_soon(output_monitor(dut, sink))
    cocotb.start_soon(input_driver(dut, words))
    await collect(dut, sink, n, budget=n + 500)

    assert len(sink) >= n, f"got {len(sink)}/{n} parsed messages"
    for i, (e, g) in enumerate(zip(expected, sink)):
        assert g == e, f"msg {i}: expected {e}, got {g}"


@cocotb.test()
async def test_backpressure(dut):
    """Random m_ready stalls must not drop or corrupt any message."""
    cocotb.start_soon(Clock(dut.clk, 10, unit="ns").start())
    await reset_dut(dut)

    n = 100
    words = [pack(rand_fields()) for _ in range(n)]
    expected = [unpack(w) for w in words]
    sink = []
    cocotb.start_soon(output_monitor(dut, sink))
    cocotb.start_soon(ready_driver(dut, p_ready=0.6))
    cocotb.start_soon(input_driver(dut, words))
    await collect(dut, sink, n, budget=n * 5 + 500)

    assert len(sink) >= n, f"backpressure: got {len(sink)}/{n} - no data should be lost"
    for i, (e, g) in enumerate(zip(expected, sink)):
        assert g == e, f"backpressure msg {i}: expected {e}, got {g}"


@cocotb.test()
async def test_idle_gaps(dut):
    """Idle cycles between messages: no spurious/duplicate output beats."""
    cocotb.start_soon(Clock(dut.clk, 10, unit="ns").start())
    await reset_dut(dut)
    dut.m_ready.value = 1

    n = 50
    cases = [rand_fields() for _ in range(n)]
    sink = []
    cocotb.start_soon(output_monitor(dut, sink))

    for c in cases:
        dut.s_data.value = pack(c)
        dut.s_valid.value = 1
        while True:
            await ReadOnly()
            sr = dut.s_ready.value
            accepted = sr.is_resolvable and int(sr) == 1
            await RisingEdge(dut.clk)
            if accepted:
                break
        dut.s_valid.value = 0
        for _ in range(random.randint(0, 5)):      # random idle gap
            await RisingEdge(dut.clk)

    for _ in range(10):                            # drain, then require EXACT count
        await RisingEdge(dut.clk)
    assert len(sink) == n, f"gaps: {len(sink)} beats for {n} messages (dup or loss)"
    for i, c in enumerate(cases):
        assert sink[i] == c, f"gaps msg {i}: expected {c}, got {sink[i]}"


@cocotb.test()
async def test_reset_midstream(dut):
    """rst asserted mid-stream must clear m_valid and not leak stale beats."""
    cocotb.start_soon(Clock(dut.clk, 10, unit="ns").start())
    await reset_dut(dut)
    dut.m_ready.value = 0                          # park a beat in the output reg

    stale = {"msg_type": 3, "symbol_id": 33, "price": 0xDEAD,
             "quantity": 999, "side": 1, "valid": 1}
    dut.s_data.value = pack(stale)
    dut.s_valid.value = 1
    await RisingEdge(dut.clk)                      # beat accepted (reg was empty)
    dut.s_valid.value = 0
    await ReadOnly()
    assert int(dut.m_valid.value) == 1, "setup: beat should be parked in output reg"

    await RisingEdge(dut.clk)
    dut.rst.value = 1                              # sync reset while m_valid held
    await RisingEdge(dut.clk)
    dut.rst.value = 0
    await ReadOnly()
    assert int(dut.m_valid.value) == 0, "m_valid must clear on synchronous reset"

    # stream one fresh message and make sure only IT comes out
    fresh = {"msg_type": 1, "symbol_id": 2, "price": 0x0042,
             "quantity": 7, "side": 0, "valid": 1}
    sink = []
    await RisingEdge(dut.clk)                      # leave ReadOnly phase first
    cocotb.start_soon(output_monitor(dut, sink))
    dut.m_ready.value = 1
    await input_driver(dut, [pack(fresh)])
    await collect(dut, sink, 1, budget=20)
    assert len(sink) == 1 and sink[0] == fresh, (
        f"after reset expected only {fresh}, got {sink}")


@cocotb.test()
async def test_sustained_throughput(dut):
    """Measure sustained rate: n back-to-back msgs must finish in n+L cycles."""
    cocotb.start_soon(Clock(dut.clk, 10, unit="ns").start())
    await reset_dut(dut)
    dut.m_ready.value = 1

    n = 100
    words = [pack(rand_fields()) for _ in range(n)]
    sink = []
    cocotb.start_soon(output_monitor(dut, sink))

    cycles = 0
    drv = cocotb.start_soon(input_driver(dut, words))
    while len(sink) < n:
        await RisingEdge(dut.clk)
        cycles += 1
        assert cycles < n + 20, f"throughput: {len(sink)}/{n} after {cycles} cycles"
    await drv

    # 1 msg/cycle + 1 cycle pipeline fill (+1 slack for monitor phasing)
    assert cycles <= n + 2, f"sustained: {n} msgs took {cycles} cycles (target {n}+1)"
    dut._log.info(f"Parser throughput: {n} msgs in {cycles} cycles "
                  f"= {n/cycles:.3f} msg/cycle sustained")


@cocotb.test()
async def test_malformed_flag_passthrough(dut):
    """Messages with valid=0 (malformed/heartbeat) still parse, flag low.

    Policy: the parser never drops a frame - it exposes msg_valid_flag and
    downstream stages (order book) discard flagged messages. This test pins
    that policy: flags must arrive in-order and uncorrupted.
    """
    cocotb.start_soon(Clock(dut.clk, 10, unit="ns").start())
    await reset_dut(dut)
    dut.m_ready.value = 1

    n = 60
    cases = []
    for i in range(n):
        c = rand_fields()
        c["valid"] = 0 if i % 3 == 0 else 1        # every 3rd malformed
        cases.append(c)
    sink = []
    cocotb.start_soon(output_monitor(dut, sink))
    await input_driver(dut, [pack(c) for c in cases])
    await collect(dut, sink, n, budget=n + 50)

    assert len(sink) >= n, f"got {len(sink)}/{n}"
    for i, c in enumerate(cases):
        assert sink[i] == c, f"malformed msg {i}: expected {c}, got {sink[i]}"
        assert sink[i]["valid"] == (0 if i % 3 == 0 else 1), \
            f"msg {i}: msg_valid_flag corrupted"


@cocotb.test()
async def test_latency(dut):
    """Measure and log input-accept -> output-valid latency (target: 1 cycle)."""
    cocotb.start_soon(Clock(dut.clk, 10, unit="ns").start())
    await reset_dut(dut)
    dut.m_ready.value = 1

    word = pack({"msg_type": 1, "symbol_id": 7, "price": 0xBEEF,
                 "quantity": 100, "side": 1, "valid": 1})
    dut.s_data.value = word
    dut.s_valid.value = 1
    while True:                                   # wait for the input beat to be accepted
        await ReadOnly()
        accepted = dut.s_ready.value.is_resolvable and int(dut.s_ready.value) == 1
        await RisingEdge(dut.clk)
        if accepted:
            break
    dut.s_valid.value = 0

    cycles = 1
    while True:                                   # count cycles until m_valid
        await ReadOnly()
        mv = dut.m_valid.value
        if mv.is_resolvable and int(mv) == 1:
            break
        await RisingEdge(dut.clk)
        cycles += 1
        assert cycles <= 64, "m_valid never asserted within 64 cycles"

    dut._log.info(f"Parser latency = {cycles} cycle(s) (input-accept -> output-valid)")
