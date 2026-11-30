// Schedule independent decoder passes over a single activation frame.
// decoder_done may remain high until decoder_reset_n is asserted low.
module decoder_loop #(
    parameter FRAME_BITS = 4608,
    parameter LAYERS = 2
)(
    input wire clk, rst_n,
    input wire x_valid,
    input wire [FRAME_BITS-1:0] x_in,
    output wire x_ready,
    output reg y_valid,
    output reg [FRAME_BITS-1:0] y_out,
    output reg [4:0] layer_index,
    output wire decoder_reset_n, decoder_load, decoder_start,
    output reg [FRAME_BITS-1:0] decoder_input,
    input wire decoder_done,
    input wire [FRAME_BITS-1:0] decoder_output
);
    localparam [1:0] IDLE = 0, LOAD = 1, START = 2, WAIT = 3;
    reg [1:0] state;

    initial begin
        if (LAYERS < 1 || LAYERS > 32)
            $error("decoder_loop requires 1 to 32 layers");
    end

    assign x_ready = rst_n && state == IDLE;
    assign decoder_reset_n = rst_n && (state == START || state == WAIT);
    assign decoder_load = rst_n && state == LOAD;
    assign decoder_start = rst_n && state == START;

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            state <= IDLE;
            layer_index <= 0;
            decoder_input <= 0;
            y_out <= 0;
            y_valid <= 0;
        end else begin
            y_valid <= 0;
            case (state)
                IDLE: if (x_valid) begin
                    layer_index <= 0;
                    decoder_input <= x_in;
                    state <= LOAD;
                end
                LOAD: state <= START;
                START: state <= WAIT;
                WAIT: if (decoder_done) begin
                    if (layer_index == 5'(LAYERS - 1)) begin
                        y_out <= decoder_output;
                        y_valid <= 1;
                        state <= IDLE;
                    end else begin
                        layer_index <= layer_index + 5'd1;
                        decoder_input <= decoder_output;
                        state <= LOAD;
                    end
                end
            endcase
        end
    end
endmodule
