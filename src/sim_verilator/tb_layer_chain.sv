// Single-frame chain through actual calibrated decoder layers.
module tb_l0probe (
    input wire clk, rst_n, x_valid,
    input wire [4607:0] x_row,
    output wire [4607:0] x_out,
    output wire y_valid
);
    wire [4607:0] intermediate;
    wire intermediate_valid;
    layer0_etched #(.S(1)) first (
        .clk(clk), .rst_n(rst_n), .x_in(x_row), .x_valid(x_valid),
        .x_ready(), .x_out(intermediate), .y_valid(intermediate_valid)
    );
    layer1_etched #(.S(1)) second (
        .clk(clk), .rst_n(rst_n), .x_in(intermediate), .x_valid(intermediate_valid),
        .x_ready(), .x_out(x_out), .y_valid(y_valid)
    );
endmodule
