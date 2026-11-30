# MobileLLM RTL validation before LibreLane

Goal: validate the looped and unrolled engines through their public ports against an independent fixed-point model. Compile one decoder implementation per geometry and reuse it across unrolled instances, with independent weights and state per instance.

## Checkpoint comparison requirement

The synthesis milestone covers one cache-free forward pass over a supplied token prefix. Compare the checkpoint with caching disabled. Use the same original sequence, positions, and causal mask on both sides. KV cache, external memory integration, and streaming generation are outside this milestone.

The reference RTL is a one-to-one architectural transcription of the pinned MobileLLM-125M checkpoint for direct comparison with that checkpoint. Use the checkpoint implementation and config as the source of truth for block order, dimensions, parameter sharing, position and masking rules, and the weight assignment to each layer.

The model top and decoder-layer wrapper should read like an architecture figure. Use named module instances and signal wiring for the embedding, decoder stack, final norm, and vocabulary head. Inside each decoder layer, make the norm, Q/K/V projections, attention, output projection, residual paths, and SwiGLU FFN visible. Keep arithmetic, tiling, and cycle scheduling inside the corresponding modules.

Compare both sides on identical token IDs and positions. Compare intermediate activations by layer and final logits before token selection. Use a software reference with the same quantization and rounding for bit-exact RTL checks. Measure the INT8 model against the original checkpoint separately to expose quantization error. Treat the current top-level RTL as provisional until the end-to-end comparison passes.

## 1. One production-width layer

Use l0probe to drive a one-row frame through the real layer at H=576, KV=192 and FF=1536. Compare all output bytes with golden_l0bit.py. Hold the expected frame fixed and change only the DUT weight fixture to prove that the comparison rejects bad weights. Keep artifacts and modified weights out of the baked inputs. Measure Verilator translation, C++ compilation and execution separately. This establishes the one-row numerical baseline; the production sequence length and attention across rows are covered below.

## 2. Two unrolled layers, one build variant

Use a Verilator control file to mark layer_etched as a hier_block and build with --hierarchical. Keep geometry and structural parameters common. Audit LAYER, file paths, scales and norms. Load per-instance simulation data at startup without changing the baked synthesis path. Confirm one decoder variant in the generated build graph and two distinct instances. Check the output against an independent L1(L0(x)) golden that detects repeated or swapped weights.

### 2a. Reusable wide-word compute tile

Harden one weight-agnostic signed INT8 dot-product tile and reuse it across fixed-weight projections. The existing 32-lane MAC consumes a 256-bit activation word and a 256-bit weight word per enabled cycle. The caller schedules chunks and feeds back each instance's 32-bit accumulator. Weights belong to separate read-only banks, encoded by ties in silicon. Bank-side word addressing selects the entire word. A 512-bit bank word can feed two MAC cycles. Dynamic activations and KV state have independent storage requirements.

First exercise two independent instances of the actual MAC in a single hierarchical Verilator build. Load distinct bank data outside the compute model, reuse the same activation words, check accumulated outputs against an independent signed scalar reference, and prove the checker rejects repeated bank contents. Check that Verilator emits one MAC library for two instances. Then carry this interface into a real projection and the two-layer chain.

## 3. Real looped controller

Run the same fixture through the loop controller with the real decoder datapath. Verify layer selection and activation feedback with a port-level scoreboard. If cached decode is supported, verify independently indexed state through prefill and decode. Check a second request, reset in flight, and stalls at supported interfaces.

## 4. Production hierarchical build

Increase the real stack from 2 to 4 to 30 stages at production geometry. Use one build job, trace off, and a process-tree memory ceiling. Check generated decoder variant count, all stage connections and tensor bindings, and measure peak memory in translation, compilation and execution. Use a sequential single-layer harness with golden comparisons as a numerical fallback if runtime memory exceeds the ceiling. Record the 30-instance integration result separately.

## 5. Token-to-prediction acceptance

Use identical token-ID stimuli and independent expected outputs for both tops. Exercise embedding, decoder, final norm, head, and argmax. Check logits through the head interface and one ordered completion per accepted request. Use full vocabulary and real layer data for the full-model claim.

## Evidence

Use red → green for one behavior at a time. Record geometry, prompt and tensor hashes, cycle counts, first differing output on failure, and peak RSS. Gate LibreLane on functional evidence for both engines and record any incomplete production integration checks.

## Step 1 evidence — 2026-11-19

Fresh Verilator 5.053 build, one compiler job, trace off. Token ID 1, S=1, H=576, KV=192, FF=1536. Translation peaked at 151588 KiB (1.67 s), C++ compilation at 676952 KiB (51.33 s), and execution at 8968 KiB (6.27 s). The probe emitted 576 bytes after 2185081 cycles. An isolated fixture with the down-projection matrix zeroed changed 512 output bytes. First difference at lane 0 was 0xf4 to 0xfd. This is a sensitivity check against the fresh RTL output. The independent golden remains required. golden_l0bit.py was absent from the checkout and Git history.

Step 1 correctness closed for the one-row baseline. The independent integer oracle is src/sim_verilator/golden_l0bit.py. The current RTL initially differed in 528 lanes for token 1. Aligning the FFN activation and weight SRAM reads resolved that test, and token 2 exposed an incorrect Q30 sqrt(2) constant in RMSNorm. The final fresh build matched all 576 lanes for tokens 1 and 2. The zeroed down-projection fixture was rejected. Fresh serial build peak RSS was 678716 KiB. Multi-row attention remains a later gate.

## Step 2a evidence

`make -C src/sim_verilator mac-reuse-check` produced one hierarchical MAC library for two instances. Both instances matched an independent signed scalar reference after each of three 256-bit weight words. Giving the second instance the first bank’s words failed at word 0. The combined build and test took 7.84 s with 312304 KiB peak RSS. Bank words are driven by the test harness in this slice. Real addressed banks, a projection consumer, and the two-layer chain follow.

## Step 2b evidence

The opt-in packed gate/up path consumes one 256-bit activation word and one 256-bit word per weight bank per enabled MAC cycle. At H=576, each gate/up dot streams 18 words. The default byte-file path remains available. Use make -C src/sim_verilator l0widecheck with the layer-0 bake and generated wrapper present. Tokens 1 and 2 each matched all 576 layer output bytes at 1327435 cycles, down from 2185081 in the earlier narrow baseline. A one-word rotation within each gate weight row was rejected at 512 lanes. The simulation uses read-only SRAM-shaped weight models. Physical tie-cell bank implementation and hierarchical integration into a two-layer stack remain open.

## Step 2c evidence

Run make -C src/sim_verilator layer-chain-check. Real calibrated layers 0 and 1 ran in sequence at S=1, H=576 with packed FFN gate/up banks, and the final 576 bytes matched the independent chained oracle. Repeating the layer-0 gate bank at layer 1 is the negative control. The hierarchical build verifies one compiled MAC archive across both layers. Decoder wrappers still have separate weight and scale parameters, so this establishes MAC reuse and two-layer numerical correctness. Whole-decoder compile-once reuse remains open.

## Step 2d evidence — compile-once decoder

Run `make -C src/sim_verilator decoder-reuse-check`. The test compiles a single hierarchical layer_etched archive at S=1 and H=576. Both instances use the same elaboration parameters. A startup load pulse and layer-index port select separate baked images, and explicit input ports carry calibration coefficients. Packed gate/up feeds remain enabled. All 576 final bytes for token 1 matched the independent two-layer oracle after 2654871 cycles. Giving stage 1 stage 0’s gate image triggered 498 mismatches. The build and both simulations took 106.87 s at 488012 KiB peak RSS. The runtime loader is enabled only with RTL_RUNTIME_LAYER. Multi-row behavior and integration of the real loop controller remain open.

## Step 3 evidence — looped decoder

Run `make -C src/sim_verilator decoder-loop-check`. The decoder_loop controller sequences real layers 0 and 1 through one decoder instance. It retains the activation frame, changes the layer index and calibration inputs, and reloads the selected weights while resetting the decoder between passes. The one-row output matched all 576 bytes of the independent oracle after 2654876 cycles. Reusing layer 0’s gate bank in layer 1 caused 498 mismatches. Serial build and both simulations took 82.81 s at 487448 KiB peak RSS. This is a fresh-state regression. Multi-request, cached decoding, and mobilellm_top integration are separate gates.

## Backlog — systolic array

Evaluate a small INT8 systolic core for prompt prefill or batched decode after the wide FFN down path is measured. Compare against replicated 32-lane MACs using the same matrix and bit-exact reference. Measure latency, throughput, utilization, weight-bank bandwidth, and physical area and routing. Keep the existing MAC as the single-token baseline.
