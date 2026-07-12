// -----------------------------------------------------------------------------
// pipeline_top.sv — Step 6 (plan): the integrated hot path
//
//   38-bit word ─► parser ─► order_book ─► signal_engine ─► risk_check ─► out
//                   1 cyc      2 cyc          1 cyc           1 cyc
//
// Five-stage streaming pipeline, valid/ready between every stage, 1 msg/cycle
// after fill, fixed 5-cycle wire-to-decision latency (measured on-die by
// latency_counter, destined for the HEX displays in September).
//
// Order generation glue (combinational, between signal and risk): a BUY/SELL
// signal becomes a fixed-size order that aggresses the touch — BUY lifts the
// forwarded best ask, SELL hits the forwarded best bid, qty = ORDER_QTY.
// HOLD beats flow through as order_req=0 so the output stays 1 beat/message.
//
// The signal-stage context (sig, book_ok, mid/spread/imbalance) is re-registered
// in lockstep with risk_check's input accept, so the final output beat carries
// the decision AND the context it was computed from, message-aligned — that is
// what a real system would emit (and what the integration scoreboard checks).
//
// Single-symbol pipeline: parser's symbol_id is left unconnected by design
// (symbol filtering would live in the feed handler; the book is per-symbol).
//
// This module is board-agnostic and fully simulable. The September (in-person)
// work wraps it in a DE10-Lite top: UART feed in, LEDs = sig/accept, HEX =
// latency_cycles, and Quartus gives fmax / LEs for the measurements table.
//
// Verify: python tb/integration/runtest.py
// -----------------------------------------------------------------------------
module pipeline_top #(
    parameter int          DEPTH          = 8,
    parameter int          PW             = 16,
    parameter int          QW             = 12,
    parameter int          IMB_THRESH     = 64,
    parameter int          ORDER_QTY      = 10,     // must be <= MAX_ORDER_QTY
    parameter int          POSW           = 24,
    parameter int          NW             = 48,
    parameter int          CW             = 16,
    parameter int          MAX_ORDER_QTY  = 256,
    parameter logic [15:0] PX_MIN         = 16'd10,
    parameter logic [15:0] PX_MAX         = 16'd60000,
    parameter int          POS_LIMIT      = 1024,
    parameter logic [47:0] NOTIONAL_LIMIT = 48'd10_000_000
) (
    input  logic                   clk,
    input  logic                   rst,

    // input stream: one packed 38-bit market-data message
    input  logic                   s_valid,
    output logic                   s_ready,
    input  logic [37:0]            s_data,

    // output stream: one beat per message — risk decision + aligned context
    output logic                   m_valid,
    input  logic                   m_ready,
    output logic [1:0]             sig,
    output logic                   book_ok,
    output logic [PW:0]            mid_px_x2,
    output logic signed [PW:0]     spread,
    output logic signed [QW:0]     imbalance,
    output logic                   checked,
    output logic                   accept,
    output logic [3:0]             reject_reasons,
    output logic signed [POSW-1:0] position,
    output logic [NW-1:0]          notional_used,

    // on-die latency probe (input-accept -> output-beat, in cycles)
    output logic [CW-1:0]          latency_cycles,
    output logic                   latency_valid
);

    localparam logic [1:0] SIG_HOLD = 2'b00, SIG_BUY = 2'b01;

    // ---- parser -> order book ------------------------------------------------
    logic          p_valid, p_ready;
    logic [1:0]    p_msg_type;
    logic [PW-1:0] p_price;
    logic [QW-1:0] p_quantity;
    logic          p_side, p_flag;

    parser u_parser (
        .clk            (clk),
        .rst            (rst),
        .s_valid        (s_valid),
        .s_ready        (s_ready),
        .s_data         (s_data),
        .m_valid        (p_valid),
        .m_ready        (p_ready),
        .msg_type       (p_msg_type),
        .symbol_id      (),               // single-symbol pipeline (see header)
        .price          (p_price),
        .quantity       (p_quantity),
        .side           (p_side),
        .msg_valid_flag (p_flag)
    );

    // ---- order book -> signal engine ------------------------------------------
    logic          b_valid, b_ready;
    logic          b_bb_v, b_ba_v, b_crossed;
    logic [PW-1:0] b_bb_px, b_ba_px;
    logic [QW-1:0] b_bb_q,  b_ba_q;

    order_book #(
        .DEPTH (DEPTH), .PW (PW), .QW (QW)
    ) u_book (
        .clk            (clk),
        .rst            (rst),
        .s_valid        (p_valid),
        .s_ready        (p_ready),
        .msg_type       (p_msg_type),
        .price          (p_price),
        .quantity       (p_quantity),
        .side           (p_side),
        .msg_valid_flag (p_flag),
        .m_valid        (b_valid),
        .m_ready        (b_ready),
        .best_bid_valid (b_bb_v),
        .best_bid_px    (b_bb_px),
        .best_bid_qty   (b_bb_q),
        .best_ask_valid (b_ba_v),
        .best_ask_px    (b_ba_px),
        .best_ask_qty   (b_ba_q),
        .crossed        (b_crossed),
        .dropped        ()                // per-msg no-change flag, unit-tested
    );

    // ---- signal engine -> order gen -> risk check -----------------------------
    logic                g_valid, g_ready;
    logic [1:0]          g_sig;
    logic [PW:0]         g_mid;
    logic signed [PW:0]  g_spread;
    logic signed [QW:0]  g_imb;
    logic                g_ok;
    logic [PW-1:0]       g_bid_px, g_ask_px;

    signal_engine #(
        .PW (PW), .QW (QW), .IMB_THRESH (IMB_THRESH)
    ) u_signal (
        .clk            (clk),
        .rst            (rst),
        .s_valid        (b_valid),
        .s_ready        (b_ready),
        .best_bid_valid (b_bb_v),
        .best_bid_px    (b_bb_px),
        .best_bid_qty   (b_bb_q),
        .best_ask_valid (b_ba_v),
        .best_ask_px    (b_ba_px),
        .best_ask_qty   (b_ba_q),
        .crossed        (b_crossed),
        .m_valid        (g_valid),
        .m_ready        (g_ready),
        .sig            (g_sig),
        .mid_px_x2      (g_mid),
        .spread         (g_spread),
        .imbalance      (g_imb),
        .book_ok        (g_ok),
        .fwd_bid_px     (g_bid_px),
        .fwd_ask_px     (g_ask_px)
    );

    // order generation glue: aggress the touch with a fixed-size order
    localparam logic [QW-1:0] ORDER_QTY_Q = ORDER_QTY[QW-1:0];

    logic          o_req, o_side;
    logic [PW-1:0] o_px;

    assign o_req  = (g_sig != SIG_HOLD);              // fires only when book_ok
    assign o_side = (g_sig == SIG_BUY);
    assign o_px   = o_side ? g_ask_px : g_bid_px;

    risk_check #(
        .PW (PW), .QW (QW), .POSW (POSW), .NW (NW),
        .MAX_ORDER_QTY  (MAX_ORDER_QTY),
        .PX_MIN         (PX_MIN),
        .PX_MAX         (PX_MAX),
        .POS_LIMIT      (POS_LIMIT),
        .NOTIONAL_LIMIT (NOTIONAL_LIMIT)
    ) u_risk (
        .clk            (clk),
        .rst            (rst),
        .s_valid        (g_valid),
        .s_ready        (g_ready),
        .order_req      (o_req),
        .order_side     (o_side),
        .order_px       (o_px),
        .order_qty      (ORDER_QTY_Q),
        .m_valid        (m_valid),
        .m_ready        (m_ready),
        .checked        (checked),
        .accept         (accept),
        .reject_reasons (reject_reasons),
        .position       (position),
        .notional_used  (notional_used)
    );

    // context align: capture the signal-stage beat exactly when risk accepts it,
    // so these registers update in lockstep with risk's output registers
    always_ff @(posedge clk) begin
        if (rst) begin
            sig       <= SIG_HOLD;
            book_ok   <= 1'b0;
            mid_px_x2 <= '0;
            spread    <= '0;
            imbalance <= '0;
        end else if (g_valid && g_ready) begin
            sig       <= g_sig;
            book_ok   <= g_ok;
            mid_px_x2 <= g_mid;
            spread    <= g_spread;
            imbalance <= g_imb;
        end
    end

    // ---- on-die latency probe --------------------------------------------------
    latency_counter #(.CW (CW)) u_latency (
        .clk            (clk),
        .rst            (rst),
        .in_pulse       (s_valid && s_ready),
        .out_pulse      (m_valid && m_ready),
        .latency_cycles (latency_cycles),
        .latency_valid  (latency_valid),
        .measuring      ()
    );

endmodule
