// -----------------------------------------------------------------------------
// signal_engine.sv — Steps 2+4 (plan): fixed-point price calc + imbalance signal
//
// Consumes order-book snapshot beats (order_book.sv m-side interface) and, in
// one registered pipeline stage, computes the decision quantities and the
// trading signal:
//
//   mid_px_x2 = bid_px + ask_px      midprice in HALF-TICK units (Q15.1 fixed
//                                    point). Keeping the x2 sum avoids both the
//                                    >>1 truncation error and any overflow:
//                                    16b + 16b fits exactly in 17b.
//   spread    = ask_px - bid_px      signed 17b; negative <=> crossed book.
//   imbalance = bid_qty - ask_qty    signed 13b (qty at best, per the plan).
//
//   sig = BUY  (01) if book_ok && imbalance >  IMB_THRESH
//         SELL (10) if book_ok && imbalance < -IMB_THRESH
//         HOLD (00) otherwise
//
//   book_ok = both bests valid && !crossed. One-sided or crossed books never
//   generate a signal (HOLD), and their decision quantities read as 0 when a
//   side is missing (two-sided quantities are undefined otherwise).
//
// best bid/ask prices are forwarded (registered) so the downstream stage can
// price orders off the same snapshot the signal was computed from.
//
// Targets: 1-cycle REGISTERED latency, 1 msg/cycle, no loss on backpressure.
//
// Verify: python tb/signal_engine/runtest.py
// -----------------------------------------------------------------------------
module signal_engine #(
    parameter int PW         = 16,      // price width
    parameter int QW         = 12,      // quantity width
    parameter int IMB_THRESH = 64       // |imbalance| must EXCEED this to fire
) (
    input  logic                 clk,
    input  logic                 rst,

    // input stream: book snapshot (order_book.sv output fields)
    input  logic                 s_valid,
    output logic                 s_ready,
    input  logic                 best_bid_valid,
    input  logic [PW-1:0]        best_bid_px,
    input  logic [QW-1:0]        best_bid_qty,
    input  logic                 best_ask_valid,
    input  logic [PW-1:0]        best_ask_px,
    input  logic [QW-1:0]        best_ask_qty,
    input  logic                 crossed,

    // output stream: signal + decision quantities
    output logic                 m_valid,
    input  logic                 m_ready,
    output logic [1:0]           sig,
    output logic [PW:0]          mid_px_x2,     // Q15.1: price in half-ticks
    output logic signed [PW:0]   spread,
    output logic signed [QW:0]   imbalance,
    output logic                 book_ok,
    output logic [PW-1:0]        fwd_bid_px,    // snapshot pass-through
    output logic [PW-1:0]        fwd_ask_px
);

    localparam logic [1:0] SIG_HOLD = 2'b00, SIG_BUY = 2'b01, SIG_SELL = 2'b10;

    assign s_ready = !m_valid || m_ready;   // pass-through ready (as parser.sv)

    // ---- combinational decision math ----------------------------------------
    logic                both_sides, ok_c;
    logic [PW:0]         mid_c;
    logic signed [PW:0]  spread_c;
    logic signed [QW:0]  imb_c;
    logic [1:0]          sig_c;

    always_comb begin
        both_sides = best_bid_valid && best_ask_valid;
        ok_c       = both_sides && !crossed;

        if (both_sides) begin
            mid_c    = {1'b0, best_bid_px} + {1'b0, best_ask_px};
            spread_c = $signed({1'b0, best_ask_px}) - $signed({1'b0, best_bid_px});
            imb_c    = $signed({1'b0, best_bid_qty}) - $signed({1'b0, best_ask_qty});
        end else begin
            mid_c    = '0;
            spread_c = '0;
            imb_c    = '0;
        end

        if (ok_c && imb_c > IMB_THRESH)
            sig_c = SIG_BUY;
        else if (ok_c && imb_c < -IMB_THRESH)
            sig_c = SIG_SELL;
        else
            sig_c = SIG_HOLD;
    end

    // ---- single output register stage ---------------------------------------
    always_ff @(posedge clk) begin
        if (rst) begin
            m_valid    <= 1'b0;
            sig        <= SIG_HOLD;
            mid_px_x2  <= '0;
            spread     <= '0;
            imbalance  <= '0;
            book_ok    <= 1'b0;
            fwd_bid_px <= '0;
            fwd_ask_px <= '0;
        end else begin
            if (s_valid && s_ready) begin
                m_valid    <= 1'b1;
                sig        <= sig_c;
                mid_px_x2  <= mid_c;
                spread     <= spread_c;
                imbalance  <= imb_c;
                book_ok    <= ok_c;
                fwd_bid_px <= best_bid_px;
                fwd_ask_px <= best_ask_px;
            end else if (m_valid && m_ready) begin
                m_valid <= 1'b0;
            end
        end
    end

endmodule
