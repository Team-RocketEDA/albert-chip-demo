// tb_top_loop.sv — Verilator bench for the LOOP30 DUT (UNROLL_STACK=0).
//
// Same port list as tb_top.sv, so the same C++ driver (tb_top.cpp) runs
// both. Taps mirror the bfa08bd passing run: layer_done fires once per
// frame at l==29; tap_x30 observes the post-final-norm head input so the
// subset-logit oracle checks exactly what the head consumed.
//
// What this DUT proves: pipeline protocol + throughput on a PC-friendly
// build (one reusable layer block, light elaboration). It does NOT prove
// per-layer weights: the loop engine reuses a single weight set 30x
// (protocol stub: +1 frame step stands in for the layer math). Real
// tokens need tb_top (30-stack) or a weight-muxed loop (BACKLOG).
`timescale 1ns / 1ps
module tb_top_loop (
  input  wire            clk,
  input  wire            rst_n,
  input  wire            start,
  input  wire [64*16-1:0] ids_in,
  input  wire            ids_valid,
  output wire [14:0]     pred_out,
  output wire            done,
  output wire            tap_ids_ready,
  output wire            tap_x0_valid,
  output wire [64*576*8-1:0] tap_x0,
  output wire            tap_layer_done,
  output wire [64*576*8-1:0] tap_x30
);
  mobilellm_top #(.S(64), .H(576), .V(32000), .UNROLL_STACK(0)) u_dut (
    .clk(clk), .rst_n(rst_n), .start(start),
    .ids_in(ids_in), .ids_valid(ids_valid),
    .pred_out(pred_out), .done(done)
  );
  assign tap_ids_ready  = u_dut.u_embed.ids_ready;
  assign tap_x0_valid   = u_dut.u_embed.x0_valid;
  assign tap_x0         = u_dut.u_embed.x0_out;
  assign tap_layer_done = u_dut.g_loop.u_loop.layer_done;
  assign tap_x30        = u_dut.u_normf.yq_out;
endmodule
