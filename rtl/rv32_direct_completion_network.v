`timescale 1ns/1ps

module rv32_direct_completion_network #(
    parameter BE_WIDTH = 4,
    parameter SOURCE_COUNT = 7,
    parameter PHYS_REGS = 56,
    parameter PHYS_REG_ADDR_WIDTH = 6,
    parameter ROB_TAG_WIDTH = 7
) (
    input  wire                                          clk_i,
    input  wire                                          reset_i,
    input  wire                                          flush_i,
    input  wire                                          recover_i,

    input  wire [SOURCE_COUNT-1:0]                       source_valid_i,
    output wire [SOURCE_COUNT-1:0]                       source_ready_o,
    input  wire [(SOURCE_COUNT*ROB_TAG_WIDTH)-1:0]       source_rob_tag_i,
    input  wire [(SOURCE_COUNT*PHYS_REG_ADDR_WIDTH)-1:0] source_dest_phys_i,
    input  wire [(SOURCE_COUNT*32)-1:0]                  source_value_i,
    input  wire [BE_WIDTH-1:0]                           source_control_valid_i,
    input  wire [BE_WIDTH-1:0]                           source_control_taken_i,
    input  wire [(BE_WIDTH*32)-1:0]                      source_next_pc_i,
    input  wire [SOURCE_COUNT-1:0]                       source_exception_valid_i,
    input  wire [(SOURCE_COUNT*4)-1:0]                   source_exception_cause_i,
    input  wire [(SOURCE_COUNT*32)-1:0]                  source_exception_tval_i,

    output wire [BE_WIDTH-1:0]                           completion_valid_o,
    output wire [(BE_WIDTH*ROB_TAG_WIDTH)-1:0]           completion_tag_o,
    output wire [(BE_WIDTH*32)-1:0]                      completion_value_o,
    output wire [BE_WIDTH-1:0]                           completion_control_valid_o,
    output wire [BE_WIDTH-1:0]                           completion_control_taken_o,
    output wire [(BE_WIDTH*32)-1:0]                      completion_next_pc_o,
    output wire [BE_WIDTH-1:0]                           completion_exception_valid_o,
    output wire [(BE_WIDTH*4)-1:0]                       completion_exception_cause_o,
    output wire [(BE_WIDTH*32)-1:0]                      completion_exception_tval_o,
    input  wire [BE_WIDTH-1:0]                           completion_ready_i,

    output wire [BE_WIDTH-1:0]                           writeback_valid_o,
    output wire [(BE_WIDTH*PHYS_REG_ADDR_WIDTH)-1:0]     writeback_phys_o,
    output wire [(BE_WIDTH*32)-1:0]                      writeback_value_o
);

    // Non-ALU source indices: LSQ (highest), MUL, DIV (lowest).
    localparam integer NA0_INDEX = BE_WIDTH + 2;
    localparam integer NA1_INDEX = BE_WIDTH;
    localparam integer NA2_INDEX = BE_WIDTH + 1;
    localparam integer PAYLOAD_WIDTH = ROB_TAG_WIDTH + 70 + PHYS_REG_ADDR_WIDTH;

    wire direct_enable = !reset_i && !flush_i && !recover_i && (&completion_ready_i);
    reg non_alu_priority_reg;

    wire [BE_WIDTH-1:0] alu_wins;
    wire [BE_WIDTH-1:0] lane_idle;

    wire na_v0 = source_valid_i[NA0_INDEX];
    wire na_v1 = source_valid_i[NA1_INDEX];
    wire na_v2 = source_valid_i[NA2_INDEX];

    wire [PHYS_REG_ADDR_WIDTH-1:0] na0_phys =
        source_dest_phys_i[NA0_INDEX*PHYS_REG_ADDR_WIDTH +: PHYS_REG_ADDR_WIDTH];
    wire [PHYS_REG_ADDR_WIDTH-1:0] na1_phys =
        source_dest_phys_i[NA1_INDEX*PHYS_REG_ADDR_WIDTH +: PHYS_REG_ADDR_WIDTH];
    wire [PHYS_REG_ADDR_WIDTH-1:0] na2_phys =
        source_dest_phys_i[NA2_INDEX*PHYS_REG_ADDR_WIDTH +: PHYS_REG_ADDR_WIDTH];

    wire na0_wb = !source_exception_valid_i[NA0_INDEX] &&
        (na0_phys != {PHYS_REG_ADDR_WIDTH{1'b0}});
    wire na1_wb = !source_exception_valid_i[NA1_INDEX] &&
        (na1_phys != {PHYS_REG_ADDR_WIDTH{1'b0}});
    wire na2_wb = !source_exception_valid_i[NA2_INDEX] &&
        (na2_phys != {PHYS_REG_ADDR_WIDTH{1'b0}});

    wire [PAYLOAD_WIDTH-1:0] na_raw0 = {
        na0_wb, na0_phys,
        source_exception_tval_i[NA0_INDEX*32 +: 32],
        source_exception_cause_i[NA0_INDEX*4 +: 4],
        source_exception_valid_i[NA0_INDEX],
        source_value_i[NA0_INDEX*32 +: 32],
        source_rob_tag_i[NA0_INDEX*ROB_TAG_WIDTH +: ROB_TAG_WIDTH]
    };
    wire [PAYLOAD_WIDTH-1:0] na_raw1 = {
        na1_wb, na1_phys,
        source_exception_tval_i[NA1_INDEX*32 +: 32],
        source_exception_cause_i[NA1_INDEX*4 +: 4],
        source_exception_valid_i[NA1_INDEX],
        source_value_i[NA1_INDEX*32 +: 32],
        source_rob_tag_i[NA1_INDEX*ROB_TAG_WIDTH +: ROB_TAG_WIDTH]
    };
    wire [PAYLOAD_WIDTH-1:0] na_raw2 = {
        na2_wb, na2_phys,
        source_exception_tval_i[NA2_INDEX*32 +: 32],
        source_exception_cause_i[NA2_INDEX*4 +: 4],
        source_exception_valid_i[NA2_INDEX],
        source_value_i[NA2_INDEX*32 +: 32],
        source_rob_tag_i[NA2_INDEX*ROB_TAG_WIDTH +: ROB_TAG_WIDTH]
    };

    wire [BE_WIDTH-1:0] lane_takes_na0;
    wire [BE_WIDTH-1:0] lane_takes_na1;
    wire [BE_WIDTH-1:0] lane_takes_na2;

    genvar dp;
    generate
        for (dp = 0; dp < BE_WIDTH; dp = dp + 1) begin : direct_lane
            wire alu_permitted = (dp == BE_WIDTH - 1) ? !non_alu_priority_reg : 1'b1;
            wire [PHYS_REG_ADDR_WIDTH-1:0] alu_phys =
                source_dest_phys_i[dp*PHYS_REG_ADDR_WIDTH +: PHYS_REG_ADDR_WIDTH];
            wire alu_wb = !source_exception_valid_i[dp] &&
                (alu_phys != {PHYS_REG_ADDR_WIDTH{1'b0}});
            wire [PAYLOAD_WIDTH-1:0] alu_payload = {
                alu_wb, alu_phys,
                source_exception_tval_i[dp*32 +: 32],
                source_exception_cause_i[dp*4 +: 4],
                source_exception_valid_i[dp],
                source_value_i[dp*32 +: 32],
                source_rob_tag_i[dp*ROB_TAG_WIDTH +: ROB_TAG_WIDTH]
            };

            // One-hot idle count among strictly lower lanes 0..dp-1 (at most 3).
            wire prev_idle_eq0;
            wire prev_idle_eq1;
            wire prev_idle_eq2;

            assign alu_wins[dp] = source_valid_i[dp] && alu_permitted;
            assign lane_idle[dp] = !alu_wins[dp];
            assign source_ready_o[dp] = direct_enable && alu_permitted;

            if (dp == 0) begin : prev0
                assign prev_idle_eq0 = 1'b1;
                assign prev_idle_eq1 = 1'b0;
                assign prev_idle_eq2 = 1'b0;
            end else if (dp == 1) begin : prev1
                assign prev_idle_eq0 = !lane_idle[0];
                assign prev_idle_eq1 = lane_idle[0];
                assign prev_idle_eq2 = 1'b0;
            end else if (dp == 2) begin : prev2
                assign prev_idle_eq0 = !lane_idle[0] && !lane_idle[1];
                assign prev_idle_eq1 = lane_idle[0] ^ lane_idle[1];
                assign prev_idle_eq2 = lane_idle[0] && lane_idle[1];
            end else begin : prev3
                assign prev_idle_eq0 = !lane_idle[0] && !lane_idle[1] && !lane_idle[2];
                assign prev_idle_eq1 =
                    ( lane_idle[0] && !lane_idle[1] && !lane_idle[2]) ||
                    (!lane_idle[0] &&  lane_idle[1] && !lane_idle[2]) ||
                    (!lane_idle[0] && !lane_idle[1] &&  lane_idle[2]);
                assign prev_idle_eq2 =
                    ( lane_idle[0] &&  lane_idle[1] && !lane_idle[2]) ||
                    ( lane_idle[0] && !lane_idle[1] &&  lane_idle[2]) ||
                    (!lane_idle[0] &&  lane_idle[1] &&  lane_idle[2]);
            end

            // Direct 1-hot selection among {ALU[dp], NA0, NA1, NA2} in one level.
            wire sel_alu = alu_wins[dp];
            wire sel_na0 = lane_idle[dp] && prev_idle_eq0 && na_v0;
            wire sel_na1 = lane_idle[dp] && na_v1 &&
                ((prev_idle_eq0 && !na_v0) || (prev_idle_eq1 && na_v0));
            wire sel_na2 = lane_idle[dp] && na_v2 &&
                ((prev_idle_eq0 && !na_v0 && !na_v1) ||
                 (prev_idle_eq1 && (na_v0 ^ na_v1)) ||
                 (prev_idle_eq2 && na_v0 && na_v1));

            assign lane_takes_na0[dp] = sel_na0;
            assign lane_takes_na1[dp] = sel_na1;
            assign lane_takes_na2[dp] = sel_na2;

            wire [PAYLOAD_WIDTH-1:0] lane_payload =
                ({PAYLOAD_WIDTH{sel_alu}} & alu_payload) |
                ({PAYLOAD_WIDTH{sel_na0}} & na_raw0) |
                ({PAYLOAD_WIDTH{sel_na1}} & na_raw1) |
                ({PAYLOAD_WIDTH{sel_na2}} & na_raw2);

            wire lane_wb_valid;
            wire [PHYS_REG_ADDR_WIDTH-1:0] lane_phys;
            wire [31:0] lane_exc_tval;
            wire [3:0] lane_exc_cause;
            wire lane_exc_valid;
            wire [31:0] lane_value;
            wire [ROB_TAG_WIDTH-1:0] lane_tag;

            assign {lane_wb_valid, lane_phys, lane_exc_tval, lane_exc_cause,
                lane_exc_valid, lane_value, lane_tag} = lane_payload;

            assign completion_valid_o[dp] = direct_enable &&
                (sel_alu || sel_na0 || sel_na1 || sel_na2);
            assign completion_tag_o[dp*ROB_TAG_WIDTH +: ROB_TAG_WIDTH] = lane_tag;
            assign completion_value_o[dp*32 +: 32] = lane_value;
            assign completion_control_valid_o[dp] = direct_enable &&
                sel_alu && source_control_valid_i[dp];
            assign completion_control_taken_o[dp] = direct_enable &&
                sel_alu && source_control_taken_i[dp];
            assign completion_next_pc_o[dp*32 +: 32] =
                source_next_pc_i[dp*32 +: 32];
            assign completion_exception_valid_o[dp] = completion_valid_o[dp] &&
                lane_exc_valid;
            assign completion_exception_cause_o[dp*4 +: 4] = lane_exc_cause;
            assign completion_exception_tval_o[dp*32 +: 32] = lane_exc_tval;
            assign writeback_valid_o[dp] = direct_enable && lane_wb_valid;
            assign writeback_phys_o[dp*PHYS_REG_ADDR_WIDTH +: PHYS_REG_ADDR_WIDTH] =
                lane_phys;
            assign writeback_value_o[dp*32 +: 32] = lane_value;
        end
    endgenerate

    assign source_ready_o[NA0_INDEX] = direct_enable && (|lane_takes_na0);
    assign source_ready_o[NA1_INDEX] = direct_enable && (|lane_takes_na1);
    assign source_ready_o[NA2_INDEX] = direct_enable && (|lane_takes_na2);

    // Reserve the last lane for non-ALU sources after any cycle they stall.
    always @(posedge clk_i) begin
        if (reset_i || flush_i) begin
            non_alu_priority_reg <= 1'b0;
        end else if (!recover_i) begin
            non_alu_priority_reg <=
                (na_v0 && !(|lane_takes_na0)) ||
                (na_v1 && !(|lane_takes_na1)) ||
                (na_v2 && !(|lane_takes_na2));
        end
    end

    initial begin
        if ((BE_WIDTH != 1) && (BE_WIDTH != 2) && (BE_WIDTH != 4)) begin
            $display("ERROR rv32_direct_completion_network invalid BE_WIDTH=%0d",
                BE_WIDTH);
            $finish(1);
        end
        if (SOURCE_COUNT != BE_WIDTH + 3) begin
            $display("ERROR rv32_direct_completion_network invalid SOURCE_COUNT=%0d",
                SOURCE_COUNT);
            $finish(1);
        end
        if (PHYS_REGS < 32 || (1 << PHYS_REG_ADDR_WIDTH) < PHYS_REGS) begin
            $display("ERROR rv32_direct_completion_network invalid PHYS_REGS=%0d",
                PHYS_REGS);
            $finish(1);
        end
    end

endmodule
