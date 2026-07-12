// -----------------------------------------------------------------------------
// parser.sv — Step 1: binary market-data parser
//
// Splits a packed 38-bit market-data message into typed fields, with a
// valid/ready stream handshake on both sides.
//
// Targets (from the README): 1-cycle REGISTERED latency, 1 message/cycle
// throughput, and NO data loss under output backpressure.
//
// Message packing in s_data (MSB-first):
//   [37:36] msg_type   (2)
//   [35:30] symbol_id  (6)
//   [29:14] price      (16)
//   [13: 2] quantity   (12)
//   [    1] side       (1)
//   [    0] valid      (1)  -> exposed as msg_valid_flag
//
// Contract the testbench (tb/parser/) checks:
//   * A message transfers on a cycle where (s_valid && s_ready).
//   * Outputs are REGISTERED: the parsed fields + m_valid appear one cycle
//     after the input beat is accepted.
//   * Output beat transfers on (m_valid && m_ready).
//   * Backpressure: while (m_valid && !m_ready), hold the outputs and drop
//     s_ready so the upstream message is never lost.
//   * rst is synchronous, active-high.
//
// Implement until the suite is green:  python tb/parser/runtest.py
// -----------------------------------------------------------------------------
module parser (
    input  logic        clk,
    input  logic        rst,

    // input stream: one packed 38-bit message
    input  logic        s_valid,
    output logic        s_ready,
    input  logic [37:0] s_data,

    // output stream: parsed fields
    output logic        m_valid,
    input  logic        m_ready,
    output logic [1:0]  msg_type,
    output logic [5:0]  symbol_id,
    output logic [15:0] price,
    output logic [11:0] quantity,
    output logic        side,
    output logic        msg_valid_flag
);

    // ---- field bit positions (handy for the slicing you'll write) ----
    localparam TYPE_HI = 37, TYPE_LO = 36;
    localparam SYM_HI  = 35, SYM_LO  = 30;
    localparam PX_HI   = 29, PX_LO   = 14;
    localparam QTY_HI  = 13, QTY_LO  = 2;
    localparam SIDE_B  = 1;
    localparam VALID_B = 0;

    // -------------------------------------------------------------------------
    // Single output register stage.
    //
    // s_ready: the output register can take a new message if it is empty
    // (!m_valid) or its current beat is being drained this cycle (m_ready).
    // This is a pass-through ready (combinational m_ready -> s_ready), which
    // sustains 1 msg/cycle with zero bubbles; the cost is one ready-chain
    // combinational path per stage (fine at this pipeline depth).
    // -------------------------------------------------------------------------
    assign s_ready = !m_valid || m_ready;

    always_ff @(posedge clk) begin
        if (rst) begin
            m_valid        <= 1'b0;
            msg_type       <= '0;
            symbol_id      <= '0;
            price          <= '0;
            quantity       <= '0;
            side           <= 1'b0;
            msg_valid_flag <= 1'b0;
        end else begin
            if (s_valid && s_ready) begin
                // Accept: slice the packed word into the output register.
                msg_type       <= s_data[TYPE_HI:TYPE_LO];
                symbol_id      <= s_data[SYM_HI:SYM_LO];
                price          <= s_data[PX_HI:PX_LO];
                quantity       <= s_data[QTY_HI:QTY_LO];
                side           <= s_data[SIDE_B];
                msg_valid_flag <= s_data[VALID_B];
                m_valid        <= 1'b1;
            end else if (m_valid && m_ready) begin
                // Output beat consumed and nothing new accepted: go empty.
                m_valid <= 1'b0;
            end
            // else: hold outputs (backpressure: m_valid && !m_ready drops
            // s_ready, so the upstream word is never lost).
        end
    end

endmodule
