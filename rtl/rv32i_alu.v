`timescale 1ns/1ps
`include "rv32im_defs.vh"

module rv32i_alu #(
    parameter ROB_TAG_WIDTH = 7,
    parameter GATE_RESPONSE_DATA = 1
) (
    input  wire                     clk_i,
    input  wire                     reset_i,
    input  wire                     flush_i,

    input  wire                     request_valid_i,
    output wire                     request_ready_o,
    input  wire [`RV32_OP_WIDTH-1:0] request_op_i,
    input  wire [31:0]              request_lhs_i,
    input  wire [31:0]              request_rhs_i,
    input  wire [31:0]              request_pc_i,
    input  wire [31:0]              request_immediate_i,
    input  wire [ROB_TAG_WIDTH-1:0] request_rob_tag_i,

    output wire                     response_valid_o,
    input  wire                     response_ready_i,
    output wire [31:0]              response_value_o,
    output wire [ROB_TAG_WIDTH-1:0] response_rob_tag_o,
    output wire                     response_control_valid_o,
    output wire                     response_control_taken_o,
    output wire [31:0]              response_next_pc_o
);

    reg                     response_valid_reg;
    reg [31:0]              response_value_reg;
    reg [ROB_TAG_WIDTH-1:0] response_rob_tag_reg;
    reg                     response_control_valid_reg;
    reg                     response_control_taken_reg;
    reg [31:0]              response_taken_target_reg;
    reg [31:0]              response_fallthrough_reg;

    reg [31:0] fast_result_value;
    reg        use_add_sum;
    reg        use_lt_signed;
    reg        use_lt_unsigned;
    reg        result_control_valid;
    reg        result_control_taken;
    wire [31:0] result_taken_target;

    wire response_fire;
    wire alu_is_sub;
    wire [31:0] alu_add_a;
    wire [31:0] alu_add_b_raw;
    wire [32:0] alu_add_res;
    wire alu_add_cout;
    wire [31:0] alu_add_sum;
    wire alu_lt_unsigned;
    wire alu_lt_signed;
    wire alu_eq;
    wire [31:0] target_base;
    wire [31:0] target_sum;
    wire [31:0] pc_plus_4;

    function [32:0] fast_add32;
        input [31:0] a;
        input [31:0] b;
        input cin;
        reg [31:0] p_xor, p0, g0, p1, g1, p2, g2, p3, g3, p4, g4, g5;
        begin
            p_xor = a ^ b;
            p0 = {p_xor[31:1], 1'b0};
            g0 = {(a[31:1] & b[31:1]), (a[0] & b[0]) | (p_xor[0] & cin)};
            g1 = g0 | (p0 & {g0[30:0], 1'b0});
            p1 = p0 & {p0[30:0], 1'b0};
            g2 = g1 | (p1 & {g1[29:0], 2'b00});
            p2 = p1 & {p1[29:0], 2'b00};
            g3 = g2 | (p2 & {g2[27:0], 4'b0000});
            p3 = p2 & {p2[27:0], 4'b0000};
            g4 = g3 | (p3 & {g3[23:0], 8'd0});
            p4 = p3 & {p3[23:0], 8'd0};
            g5 = g4 | (p4 & {g4[15:0], 16'd0});
            fast_add32 = {g5[31], p_xor ^ {g5[30:0], cin}};
        end
    endfunction

    assign alu_is_sub =
        (request_op_i == `RV32_OP_SUB) ||
        (request_op_i == `RV32_OP_SLT) ||
        (request_op_i == `RV32_OP_SLTU) ||
        (request_op_i == `RV32_OP_SLTI) ||
        (request_op_i == `RV32_OP_SLTIU) ||
        (request_op_i == `RV32_OP_BLT) ||
        (request_op_i == `RV32_OP_BGE) ||
        (request_op_i == `RV32_OP_BLTU) ||
        (request_op_i == `RV32_OP_BGEU);
    assign alu_add_a = (request_op_i == `RV32_OP_AUIPC) ?
        request_pc_i : request_lhs_i;
    assign alu_add_b_raw =
        (request_op_i == `RV32_OP_AUIPC || request_op_i == `RV32_OP_ADDI ||
         request_op_i == `RV32_OP_SLTI || request_op_i == `RV32_OP_SLTIU) ?
        request_immediate_i : request_rhs_i;
    assign alu_add_res = fast_add32(alu_add_a,
        alu_is_sub ? ~alu_add_b_raw : alu_add_b_raw, alu_is_sub);
    assign alu_add_cout = alu_add_res[32];
    assign alu_add_sum = alu_add_res[31:0];
    assign alu_lt_unsigned = !alu_add_cout;
    assign alu_lt_signed = (alu_add_a[31] != alu_add_b_raw[31]) ?
        alu_add_a[31] : alu_add_sum[31];
    assign alu_eq = (request_lhs_i == request_rhs_i);

    assign target_base = (request_op_i == `RV32_OP_JALR) ?
        request_lhs_i : request_pc_i;
    /* verilator lint_off WIDTHTRUNC */
    assign target_sum = fast_add32(target_base, request_immediate_i, 1'b0);
    assign pc_plus_4 = fast_add32(request_pc_i, 32'd4, 1'b0);
    /* verilator lint_on WIDTHTRUNC */
    assign result_taken_target = (request_op_i == `RV32_OP_JALR) ?
        (target_sum & 32'hfffffffe) : target_sum;

    assign request_ready_o = !reset_i && !flush_i &&
        (!response_valid_reg || response_ready_i);
    assign response_fire = response_valid_reg && response_ready_i;

    assign response_valid_o = !reset_i && !flush_i && response_valid_reg;
    assign response_value_o = ((GATE_RESPONSE_DATA == 0) ||
        (!reset_i && !flush_i && response_valid_reg)) ?
        response_value_reg : 32'd0;
    assign response_rob_tag_o = ((GATE_RESPONSE_DATA == 0) ||
        (!reset_i && !flush_i && response_valid_reg)) ?
        response_rob_tag_reg : {ROB_TAG_WIDTH{1'b0}};
    assign response_control_valid_o = (!reset_i && !flush_i && response_valid_reg) ?
        response_control_valid_reg : 1'b0;
    assign response_control_taken_o = (!reset_i && !flush_i && response_valid_reg) ?
        response_control_taken_reg : 1'b0;
    assign response_next_pc_o =
        (!reset_i && !flush_i && response_valid_reg && response_control_valid_reg) ?
        (response_control_taken_reg ? response_taken_target_reg : response_fallthrough_reg) :
        32'd0;

    wire [31:0] result_value =
        use_add_sum ? alu_add_sum :
        use_lt_signed ? {31'd0, alu_lt_signed} :
        use_lt_unsigned ? {31'd0, alu_lt_unsigned} :
        fast_result_value;

    always @* begin
        fast_result_value = 32'd0;
        use_add_sum = 1'b0;
        use_lt_signed = 1'b0;
        use_lt_unsigned = 1'b0;
        result_control_valid = 1'b0;
        result_control_taken = 1'b0;

        case (request_op_i)
            `RV32_OP_LUI: begin
                fast_result_value = request_immediate_i;
            end

            `RV32_OP_AUIPC: begin
                use_add_sum = 1'b1;
            end

            `RV32_OP_JAL: begin
                fast_result_value = pc_plus_4;
                result_control_valid = 1'b1;
                result_control_taken = 1'b1;
            end

            `RV32_OP_JALR: begin
                fast_result_value = pc_plus_4;
                result_control_valid = 1'b1;
                result_control_taken = 1'b1;
            end

            `RV32_OP_BEQ: begin
                result_control_valid = 1'b1;
                result_control_taken = alu_eq;
            end

            `RV32_OP_BNE: begin
                result_control_valid = 1'b1;
                result_control_taken = !alu_eq;
            end

            `RV32_OP_BLT: begin
                result_control_valid = 1'b1;
                result_control_taken = alu_lt_signed;
            end

            `RV32_OP_BGE: begin
                result_control_valid = 1'b1;
                result_control_taken = !alu_lt_signed;
            end

            `RV32_OP_BLTU: begin
                result_control_valid = 1'b1;
                result_control_taken = alu_lt_unsigned;
            end

            `RV32_OP_BGEU: begin
                result_control_valid = 1'b1;
                result_control_taken = !alu_lt_unsigned;
            end

            `RV32_OP_ADDI: begin
                use_add_sum = 1'b1;
            end

            `RV32_OP_SLTI: begin
                use_lt_signed = 1'b1;
            end

            `RV32_OP_SLTIU: begin
                use_lt_unsigned = 1'b1;
            end

            `RV32_OP_XORI: begin
                fast_result_value = request_lhs_i ^ request_immediate_i;
            end

            `RV32_OP_ORI: begin
                fast_result_value = request_lhs_i | request_immediate_i;
            end

            `RV32_OP_ANDI: begin
                fast_result_value = request_lhs_i & request_immediate_i;
            end

            `RV32_OP_SLLI: begin
                fast_result_value = request_lhs_i << request_immediate_i[4:0];
            end

            `RV32_OP_SRLI: begin
                fast_result_value = request_lhs_i >> request_immediate_i[4:0];
            end

            `RV32_OP_SRAI: begin
                fast_result_value = $signed(request_lhs_i) >>>
                    request_immediate_i[4:0];
            end

            `RV32_OP_ADD: begin
                use_add_sum = 1'b1;
            end

            `RV32_OP_SUB: begin
                use_add_sum = 1'b1;
            end

            `RV32_OP_SLL: begin
                fast_result_value = request_lhs_i << request_rhs_i[4:0];
            end

            `RV32_OP_SLT: begin
                use_lt_signed = 1'b1;
            end

            `RV32_OP_SLTU: begin
                use_lt_unsigned = 1'b1;
            end

            `RV32_OP_XOR: begin
                fast_result_value = request_lhs_i ^ request_rhs_i;
            end

            `RV32_OP_SRL: begin
                fast_result_value = request_lhs_i >> request_rhs_i[4:0];
            end

            `RV32_OP_SRA: begin
                fast_result_value = $signed(request_lhs_i) >>> request_rhs_i[4:0];
            end

            `RV32_OP_OR: begin
                fast_result_value = request_lhs_i | request_rhs_i;
            end

            `RV32_OP_AND: begin
                fast_result_value = request_lhs_i & request_rhs_i;
            end

            default: begin
                fast_result_value = 32'd0;
                result_control_valid = 1'b0;
                result_control_taken = 1'b0;
            end
        endcase
    end

    always @(posedge clk_i) begin
        if (reset_i || flush_i) begin
            response_valid_reg <= 1'b0;
        end else if (request_ready_o) begin
            // Decouple payload flops from request_valid_i and late taken_target mux.
            response_valid_reg <= request_valid_i;
            response_value_reg <= result_value;
            response_rob_tag_reg <= request_rob_tag_i;
            response_control_valid_reg <= result_control_valid;
            response_control_taken_reg <= result_control_taken;
            response_taken_target_reg <= result_taken_target;
            response_fallthrough_reg <= pc_plus_4;
        end else if (response_fire) begin
            response_valid_reg <= 1'b0;
        end
    end

endmodule
