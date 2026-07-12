// -----------------------------------------------------------------------------
// risk_check.sv — Step 7 (plan, sim subset): stateful pre-trade risk gate
//
// Gates order requests behind four parallel hardware checks, with stateful
// position tracking, in one registered pipeline stage:
//
//   SIZE     — 0 < qty <= MAX_ORDER_QTY
//   BAND     — PX_MIN <= px <= PX_MAX
//   POSITION — |position ± qty| <= POS_LIMIT   (signed; buy adds, sell subtracts)
//   NOTIONAL — notional_used + px*qty <= NOTIONAL_LIMIT (cumulative accepted
//              notional — the sim-feasible stand-in for the plan's "daily loss
//              limit"; a true P&L gate needs marked-to-market state, deferred)
//
// accept = order_req && ALL checks pass. State (position, notional_used)
// updates ONLY on accepted orders, at the same edge the decision registers —
// so a back-to-back order stream is checked against post-previous-order state
// at full rate (1 order/cycle, no stale-state hazard).
//
// Beats with order_req=0 (book updates that produced no signal) pass through
// with checked=0 so the pipeline keeps one beat per message end-to-end.
//
// All four checks evaluate in parallel; reject_reasons reports every failing
// check, not just the first (interview-grade observability, and it falls out
// of the hardware for free — they're parallel guards, not a priority chain).
//
// Sizing: position is signed POSW-bit and bounded by the accept invariant to
// |pos| <= POS_LIMIT, so POS_LIMIT must be < 2^(POSW-1) - 2^QW. px*qty fits
// PW+QW bits; notional_used accumulates in NW bits (NOTIONAL_LIMIT < 2^NW).
//
// Targets: 1-cycle REGISTERED latency, 1 order/cycle, no loss on backpressure.
//
// Verify: python tb/risk_check/runtest.py
// -----------------------------------------------------------------------------
module risk_check #(
    parameter int          PW             = 16,
    parameter int          QW             = 12,
    parameter int          POSW           = 24,          // signed position width
    parameter int          NW             = 48,          // notional accumulator width
    parameter int          MAX_ORDER_QTY  = 256,
    parameter logic [15:0] PX_MIN         = 16'd10,
    parameter logic [15:0] PX_MAX         = 16'd60000,
    parameter int          POS_LIMIT      = 1024,
    parameter logic [47:0] NOTIONAL_LIMIT = 48'd10_000_000
) (
    input  logic                   clk,
    input  logic                   rst,

    // input stream: one beat per pipeline message; order fields matter only
    // when order_req is high
    input  logic                   s_valid,
    output logic                   s_ready,
    input  logic                   order_req,
    input  logic                   order_side,      // 1 = buy, 0 = sell
    input  logic [PW-1:0]          order_px,
    input  logic [QW-1:0]          order_qty,

    // output stream: decision + exposed risk state
    output logic                   m_valid,
    input  logic                   m_ready,
    output logic                   checked,         // this beat carried an order
    output logic                   accept,
    output logic [3:0]             reject_reasons,  // {NOTIONAL, POS, BAND, SIZE}
    output logic signed [POSW-1:0] position,
    output logic [NW-1:0]          notional_used
);

    localparam int RJ_SIZE = 0, RJ_BAND = 1, RJ_POS = 2, RJ_NOTIONAL = 3;

    assign s_ready = !m_valid || m_ready;   // pass-through ready (as parser.sv)

    // ---- parallel checks (combinational, against CURRENT registered state) --
    logic                    size_ok, band_ok, pos_ok, notional_ok, accept_c;
    logic signed [POSW:0]    new_pos;               // one bit wider than position
    logic        [POSW:0]    new_pos_abs;
    logic        [PW+QW-1:0] order_notional;
    logic        [NW:0]      notional_next;         // one bit wider than accumulator

    always_comb begin
        size_ok = (order_qty != '0) && (order_qty <= MAX_ORDER_QTY);
        band_ok = (order_px >= PX_MIN) && (order_px <= PX_MAX);

        new_pos = order_side
            ? ($signed({position[POSW-1], position}) + $signed({{(POSW-QW+1){1'b0}}, order_qty}))
            : ($signed({position[POSW-1], position}) - $signed({{(POSW-QW+1){1'b0}}, order_qty}));
        new_pos_abs = new_pos[POSW] ? (~new_pos + 1'b1) : new_pos;
        pos_ok      = new_pos_abs <= POS_LIMIT;

        order_notional = order_px * order_qty;
        notional_next  = {1'b0, notional_used} + {{(NW-PW-QW+1){1'b0}}, order_notional};
        notional_ok    = notional_next <= {1'b0, NOTIONAL_LIMIT};

        accept_c = order_req && size_ok && band_ok && pos_ok && notional_ok;
    end

    // ---- single registered stage: decision out + state update, same edge ----
    always_ff @(posedge clk) begin
        if (rst) begin
            m_valid        <= 1'b0;
            checked        <= 1'b0;
            accept         <= 1'b0;
            reject_reasons <= '0;
            position       <= '0;
            notional_used  <= '0;
        end else begin
            if (s_valid && s_ready) begin
                m_valid <= 1'b1;
                checked <= order_req;
                accept  <= accept_c;
                reject_reasons[RJ_SIZE]     <= order_req && !size_ok;
                reject_reasons[RJ_BAND]     <= order_req && !band_ok;
                reject_reasons[RJ_POS]      <= order_req && !pos_ok;
                reject_reasons[RJ_NOTIONAL] <= order_req && !notional_ok;
                if (accept_c) begin
                    position      <= new_pos[POSW-1:0];
                    notional_used <= notional_next[NW-1:0];
                end
            end else if (m_valid && m_ready) begin
                m_valid <= 1'b0;
            end
        end
    end

endmodule
