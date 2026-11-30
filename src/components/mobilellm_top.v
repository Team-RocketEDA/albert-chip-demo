// mobilellm_top — L0 wiring, STRUCTURAL ONLY (children + wires, no logic).
// Contract: MobileLLM-125M decoder (L=30/H=576). ids[S] -> EMBED ->
// [layer engine] -> final RMSNorm -> LM HEAD (last-token) -> pred token id.
//
// Two layer-engine variants, one file (UNROLL_STACK):
//   0 = LOOP30 (loop_mem_seq): ONE reusable layer block, time-muxed 30x.
//       Light elaboration (the DUT that passed TOP_VLT). Reuses a single
//       weight set 30x, so it proves protocol/throughput, not per-layer
//       weights. This is the PC-friendly DUT.
//   1 = 30-deep ETCHED STACK (decoder_etched_stack, no loopback): an
//       etched accelerator does not time-multiplex one layer block. Each
//       layer macro carries its own baked weights (see layer_etched.v).
//       Same function with real per-layer weights; ~30x the elaboration.
//
// Both tails (final norm + head) are shared so the variants differ ONLY
// in the layer engine.
// Weight-path override: VERILOG_DEFINES (LibreLane) or -D (hand flow)
// injects an absolute path; default stays repo-root-relative for sim.
`ifndef FN_GN_PATH
`define FN_GN_PATH "weights/bake/final_norm_q88.hex"
`endif
module mobilellm_top #(
  parameter S = 64,
  parameter H = 576,
  parameter V = 32000,
  parameter UNROLL_STACK = 0
)(
  input  wire             clk,
  input  wire             rst_n,
  input  wire             start,
  input  wire [S*16-1:0]  ids_in,
  input  wire             ids_valid,
  output wire [14:0]      pred_out, // predicted token id
  output wire             done
);
  wire [S*H*8-1:0] x0;
  wire             x0_valid;
  wire [S*H*8-1:0] x_mid;
  wire             x_mid_valid;

  embed_top #(.S(S), .H(H)) u_embed (
    .clk(clk), .rst_n(rst_n), .ids_in(ids_in), .ids_valid(ids_valid),
    .ids_ready(), .x0_out(x0), .x0_valid(x0_valid)
  );
  generate
    if (UNROLL_STACK) begin : g_stack
      decoder_etched_stack #(.S(S), .H(H)) u_stack (
        .clk(clk), .rst_n(rst_n), .x_in(x0), .x_valid(x0_valid),
        .x_ready(), .x_out(x_mid), .y_valid(x_mid_valid)
      );
    end else begin : g_loop
      // bfa08bd wiring: single layer engine, loopback x30. Extra ports
      // tied exactly as in the passing run (SW leg idle, no recal).
      wire loop_done;
      loop_mem_seq #(.S(S), .H(H)) u_loop (
        .clk(clk), .rst_n(rst_n), .x_in(x0), .x_in_valid(x0_valid),
        .tag_in(4'b0), .x_in_ready(), .x_out(x_mid),
        .x_out_valid(x_mid_valid),
        .layer_idx(), .layer_done(loop_done),
        .tile_sel(), .fifo_lane_en_ilp(), .fifo_lane_en_olp(),
        .theta_req(), .theta_ack(1'b0), .sw_result_in(18432'b0),
        .recal_trig(1'b0)
      );
    end
  endgenerate
  // model.norm: final RMSNorm (reference arch). s8 in, s8 out at the
  // head-qualified scale (default YQ_SHIFT, same chain as in-stack norms).
  wire [S*H*8-1:0] xN;
  wire             xN_valid;
  rmsnorm_stage #(.S(S), .H(H), .GN_FILE(`FN_GN_PATH)) u_normf (
    .clk(clk), .rst_n(rst_n), .x_in(x_mid),
    .resid_in({S*H*8{1'b0}}), .in_valid(x_mid_valid),
    .in_ready(), .y_out(), .y_valid(),
    .yq_out(xN), .yq_valid(xN_valid)
  );
  lm_head #(.H(H), .V(V)) u_head (
    .clk(clk), .rst_n(rst_n), .x_last_in(xN[S*H*8-1:(S-1)*H*8]),
    .x_valid(xN_valid),
    .pred_out(pred_out), .done(done)
  );
endmodule
