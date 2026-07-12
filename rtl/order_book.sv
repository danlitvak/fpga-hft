// -----------------------------------------------------------------------------
// order_book.sv — Step 3 (plan): mini order book, one symbol, DEPTH price levels
//                 per side, register-file storage + comparator best-of tree.
//
// Consumes parsed messages (parser.sv m-side interface), maintains bid/ask
// price levels, and emits a post-update snapshot of best bid / best ask per
// message, with a valid/ready handshake on both sides.
//
// Targets: 2-cycle REGISTERED latency (accept -> snapshot valid), 1 msg/cycle
// throughput, NO loss under output backpressure (whole-pipeline stall).
//
// Message semantics (msg_type):
//   2'b00 ADD    — qty at price: merge into existing level (saturating qty),
//                  else allocate a free level; book full or qty==0 -> dropped.
//   2'b01 MODIFY — set qty at existing price; qty==0 deletes the level;
//                  price not in book -> dropped.
//   2'b10 DELETE — remove the level at price; price not in book -> dropped.
//   2'b11 RSVD   — no book change, flagged dropped.
// side: 1 = bid (buy), 0 = ask (sell).
// msg_valid_flag == 0 (malformed frame, per parser policy): no book change,
// flagged dropped. `dropped` marks "this message did not change the book".
//
// Single-symbol book: symbol filtering is an upstream (feed handler) concern,
// so there is deliberately no symbol_id port.
//
// Level storage is a register file (not BRAM): at 8 levels/side the match and
// best-of logic wants every entry visible in one cycle; BRAM would serialize.
// Prices within one side are unique by construction (ADD merges on equal px).
//
// crossed = both bests valid && best_bid_px >= best_ask_px. The book stores
// what the feed says (a real feed handler must tolerate transiently crossed
// books) and flags it; acting on it is downstream policy.
//
// Verify: python tb/order_book/runtest.py
// -----------------------------------------------------------------------------
module order_book #(
    parameter int DEPTH = 8,             // price levels per side
    parameter int PW    = 16,            // price width
    parameter int QW    = 12             // quantity width
) (
    input  logic          clk,
    input  logic          rst,

    // input stream: parsed message (parser.sv output fields)
    input  logic          s_valid,
    output logic          s_ready,
    input  logic [1:0]    msg_type,
    input  logic [PW-1:0] price,
    input  logic [QW-1:0] quantity,
    input  logic          side,
    input  logic          msg_valid_flag,

    // output stream: post-update book snapshot, one beat per input message
    output logic          m_valid,
    input  logic          m_ready,
    output logic          best_bid_valid,
    output logic [PW-1:0] best_bid_px,
    output logic [QW-1:0] best_bid_qty,
    output logic          best_ask_valid,
    output logic [PW-1:0] best_ask_px,
    output logic [QW-1:0] best_ask_qty,
    output logic          crossed,
    output logic          dropped          // this msg made no book change
);

    localparam logic [1:0] OP_ADD = 2'b00, OP_MOD = 2'b01, OP_DEL = 2'b10;

    // ---- level register file --------------------------------------------------
    logic [DEPTH-1:0] bid_v, ask_v;
    logic [PW-1:0]    bid_px [DEPTH];
    logic [PW-1:0]    ask_px [DEPTH];
    logic [QW-1:0]    bid_qty [DEPTH];
    logic [QW-1:0]    ask_qty [DEPTH];

    // ---- flow control -----------------------------------------------------
    logic stall, accept;
    assign stall   = m_valid && !m_ready;   // freeze whole pipeline on output hold
    assign s_ready = !stall;
    assign accept  = s_valid && s_ready;

    // ---- stage 0 (comb): match price / find free slot / decide update ------
    logic [DEPTH-1:0]         hit_vec, free_vec;
    logic                     hit;
    logic [$clog2(DEPTH)-1:0] hit_idx, free_idx;
    logic                     free_found;

    always_comb begin
        for (int i = 0; i < DEPTH; i++) begin
            if (side) begin
                hit_vec[i]  = bid_v[i] && (bid_px[i] == price);
                free_vec[i] = !bid_v[i];
            end else begin
                hit_vec[i]  = ask_v[i] && (ask_px[i] == price);
                free_vec[i] = !ask_v[i];
            end
        end
    end

    always_comb begin                     // priority encoders
        hit        = 1'b0; hit_idx  = '0;
        free_found = 1'b0; free_idx = '0;
        for (int i = DEPTH-1; i >= 0; i--) begin
            if (hit_vec[i])  begin hit = 1'b1;        hit_idx  = i[$clog2(DEPTH)-1:0]; end
            if (free_vec[i]) begin free_found = 1'b1; free_idx = i[$clog2(DEPTH)-1:0]; end
        end
    end

    // update decision
    logic                     wr_en;      // write/overwrite a level
    logic                     wr_kill;    // invalidate the level instead
    logic [$clog2(DEPTH)-1:0] wr_idx;
    logic [QW-1:0]            wr_qty;
    logic                     drop_now;
    logic [QW-1:0]            hit_qty;
    logic [QW:0]              qty_sum;    // one bit wider for saturation

    always_comb begin
        hit_qty = side ? bid_qty[hit_idx] : ask_qty[hit_idx];
        qty_sum = {1'b0, hit_qty} + {1'b0, quantity};

        wr_en = 1'b0; wr_kill = 1'b0; wr_idx = '0; wr_qty = '0; drop_now = 1'b1;
        if (msg_valid_flag) begin
            unique case (msg_type)
                OP_ADD: begin
                    if (quantity == '0) begin
                        drop_now = 1'b1;                    // zero-qty add: no-op
                    end else if (hit) begin                 // merge, saturating
                        wr_en  = 1'b1; wr_idx = hit_idx;
                        wr_qty = qty_sum[QW] ? '1 : qty_sum[QW-1:0];
                        drop_now = 1'b0;
                    end else if (free_found) begin          // allocate new level
                        wr_en  = 1'b1; wr_idx = free_idx; wr_qty = quantity;
                        drop_now = 1'b0;
                    end
                    // else: book full at a new price -> dropped
                end
                OP_MOD: begin
                    if (hit) begin
                        if (quantity == '0) wr_kill = 1'b1; // modify-to-zero deletes
                        else begin wr_en = 1'b1; wr_qty = quantity; end
                        wr_idx   = hit_idx;
                        drop_now = 1'b0;
                    end
                end
                OP_DEL: begin
                    if (hit) begin
                        wr_kill  = 1'b1; wr_idx = hit_idx;
                        drop_now = 1'b0;
                    end
                end
                default: ;                                  // RSVD -> dropped
            endcase
        end
    end

    // ---- stage 1 (regfile write at the accept edge) -------------------------
    logic v1, d1;                          // in-flight token + its dropped flag

    always_ff @(posedge clk) begin
        if (rst) begin
            bid_v <= '0;
            ask_v <= '0;
            v1    <= 1'b0;
            d1    <= 1'b0;
        end else if (!stall) begin
            if (accept) begin
                if (side) begin
                    if (wr_en) begin
                        bid_v[wr_idx]   <= 1'b1;
                        bid_px[wr_idx]  <= price;
                        bid_qty[wr_idx] <= wr_qty;
                    end else if (wr_kill) begin
                        bid_v[wr_idx]   <= 1'b0;
                    end
                end else begin
                    if (wr_en) begin
                        ask_v[wr_idx]   <= 1'b1;
                        ask_px[wr_idx]  <= price;
                        ask_qty[wr_idx] <= wr_qty;
                    end else if (wr_kill) begin
                        ask_v[wr_idx]   <= 1'b0;
                    end
                end
            end
            v1 <= accept;
            d1 <= drop_now;
        end
        // stall: hold everything (s_ready is low, nothing can be accepted)
    end

    // ---- stage 2 (comb best-of tree over the regfile, registered out) ------
    logic          bb_v, ba_v;
    logic [PW-1:0] bb_px, ba_px;
    logic [QW-1:0] bb_q,  ba_q;

    always_comb begin
        bb_v = 1'b0; bb_px = '0; bb_q = '0;
        ba_v = 1'b0; ba_px = '0; ba_q = '0;
        for (int i = 0; i < DEPTH; i++) begin
            if (bid_v[i] && (!bb_v || bid_px[i] > bb_px)) begin
                bb_v = 1'b1; bb_px = bid_px[i]; bb_q = bid_qty[i];
            end
            if (ask_v[i] && (!ba_v || ask_px[i] < ba_px)) begin
                ba_v = 1'b1; ba_px = ask_px[i]; ba_q = ask_qty[i];
            end
        end
    end

    always_ff @(posedge clk) begin
        if (rst) begin
            m_valid        <= 1'b0;
            best_bid_valid <= 1'b0;
            best_ask_valid <= 1'b0;
            best_bid_px    <= '0;
            best_bid_qty   <= '0;
            best_ask_px    <= '0;
            best_ask_qty   <= '0;
            crossed        <= 1'b0;
            dropped        <= 1'b0;
        end else if (!stall) begin
            m_valid        <= v1;
            best_bid_valid <= bb_v;
            best_bid_px    <= bb_px;
            best_bid_qty   <= bb_q;
            best_ask_valid <= ba_v;
            best_ask_px    <= ba_px;
            best_ask_qty   <= ba_q;
            crossed        <= bb_v && ba_v && (bb_px >= ba_px);
            dropped        <= d1;
        end
    end

endmodule
