// -----------------------------------------------------------------------------
// parser.sv — Step 1: binary market-data parser   (YOU implement the body)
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

    // =========================================================================
    // TODO(you): implement the parser.
    //   1. s_ready  : accept input unless the output register is full & stalled
    //                 (i.e. m_valid && !m_ready).
    //   2. on an accepted input beat: register the sliced fields, set m_valid.
    //   3. clear m_valid when the output beat is accepted (m_valid && m_ready).
    //   4. honor rst (synchronous, active-high): outputs idle, m_valid = 0.
    //
    // The stub below only keeps the module legal so the testbench compiles and
    // runs RED. Replace it.
    // =========================================================================
    assign s_ready        = 1'b1;
    assign m_valid        = 1'b0;
    assign msg_type       = 2'b0;
    assign symbol_id      = 6'b0;
    assign price          = 16'b0;
    assign quantity       = 12'b0;
    assign side           = 1'b0;
    assign msg_valid_flag = 1'b0;

endmodule
