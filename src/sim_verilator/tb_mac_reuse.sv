module tb_mac_reuse (
  input  wire         clk, rst_n, ce,
  input  wire [255:0] activation, weight_a, weight_b,
  input  wire [31:0]  prior_a, prior_b,
  output wire [31:0]  result_a, result_b
);
  mac_array u_a (
    .clk(clk), .rst_n(rst_n), .ce(ce), .clr(1'b0),
    .avec(activation), .bvec(weight_a), .acc_in(prior_a), .acc_out(result_a)
  );
  mac_array u_b (
    .clk(clk), .rst_n(rst_n), .ce(ce), .clr(1'b0),
    .avec(activation), .bvec(weight_b), .acc_in(prior_b), .acc_out(result_b)
  );
endmodule
