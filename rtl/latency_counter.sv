// -----------------------------------------------------------------------------
// latency_counter.sv — Step 5 (plan): cycles from input-valid to output-valid
//
// Free-running counter + one in-flight measurement. Arms only when a message
// enters an EMPTY pipeline (tracked with an in-flight credit counter:
// +in_pulse, -out_pulse), captures the elapsed cycles on that message's
// out_pulse, then waits for the next empty-pipe entry. This guarantees every
// completed measurement is a true wire-to-decision latency — arming mid-stream
// would time the wrong message's exit (out_pulses belong to older messages).
//
// `latency_cycles` holds the most recent measurement (destined for the HEX
// displays on the DE10-Lite in September); `latency_valid` goes high after
// the first completed measurement and stays high.
//
// Wrap-safe: the subtraction is modulo 2^CW, correct while the true latency
// is < 2^CW cycles.
//
// Verified end-to-end in tb/integration/ (asserted == 5 for the full pipeline
// and == the testbench's independently counted value).
// -----------------------------------------------------------------------------
module latency_counter #(
    parameter int CW = 16
) (
    input  logic          clk,
    input  logic          rst,
    input  logic          in_pulse,        // e.g. upstream s_valid && s_ready
    input  logic          out_pulse,       // e.g. downstream m_valid && m_ready
    output logic [CW-1:0] latency_cycles,
    output logic          latency_valid,
    output logic          measuring
);

    logic [CW-1:0] ctr, start;
    logic [7:0]    inflight;   // messages in the pipe (bounded by stage count)

    always_ff @(posedge clk) begin
        if (rst) begin
            ctr            <= '0;
            start          <= '0;
            inflight       <= '0;
            latency_cycles <= '0;
            latency_valid  <= 1'b0;
            measuring      <= 1'b0;
        end else begin
            ctr      <= ctr + 1'b1;
            inflight <= inflight + {7'b0, in_pulse} - {7'b0, out_pulse};
            if (!measuring && in_pulse && inflight == '0) begin
                start     <= ctr;             // first message into an empty pipe
                measuring <= 1'b1;
            end else if (measuring && out_pulse) begin
                latency_cycles <= ctr - start;
                latency_valid  <= 1'b1;
                measuring      <= 1'b0;
            end
        end
    end

endmodule
