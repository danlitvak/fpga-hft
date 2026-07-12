// Environment smoke test — a throwaway registered adder used only to prove the
// Verilator + cocotb loop works end-to-end on this machine.
//
// Delete this folder (sim/smoke/) once Step 1 (the market-data parser) is underway.
module adder #(
    parameter int W = 8
) (
    input  logic         clk,
    input  logic [W-1:0] a,
    input  logic [W-1:0] b,
    output logic [W:0]   sum   // one bit wider to hold the carry
);
    // Registered output: sum is valid one clock after a/b are presented.
    always_ff @(posedge clk)
        sum <= a + b;
endmodule
