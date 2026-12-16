`timescale 1ns/1ps
`include "rv32im_defs.vh"

module rv32m_divider #(
    parameter ROB_TAG_WIDTH = 7
) (
    input  wire                     clk_i,
    input  wire                     reset_i,
    input  wire                     flush_i,

    input  wire                     request_valid_i,
    output wire                     request_ready_o,
    input  wire [`RV32_OP_WIDTH-1:0] request_op_i,
    input  wire [31:0]              request_lhs_i,
    input  wire [31:0]              request_rhs_i,
    input  wire [ROB_TAG_WIDTH-1:0] request_rob_tag_i,

    output wire                     response_valid_o,
    input  wire                     response_ready_i,
    output wire [31:0]              response_value_o,
    output wire [ROB_TAG_WIDTH-1:0] response_rob_tag_o
);

    reg                     busy_reg;
    /* verilator lint_off UNUSEDSIGNAL */
    reg [32:0]              remainder_reg;
    /* verilator lint_on UNUSEDSIGNAL */
    reg [31:0]              quotient_reg;
    reg [31:0]              divisor_reg;
    reg [5:0]               iteration_count_reg;
    reg                     quotient_negative_reg;
    reg                     remainder_negative_reg;
    reg                     select_remainder_reg;
    reg                     divide_by_zero_reg;
    reg                     operation_valid_reg;
    reg [ROB_TAG_WIDTH-1:0] request_rob_tag_reg;

    reg                     response_valid_reg;
    reg [31:0]              response_value_reg;
    reg [ROB_TAG_WIDTH-1:0] response_rob_tag_reg;

    wire request_operation_valid;
    wire request_signed;
    wire request_select_remainder;
    wire [31:0] request_lhs_magnitude;
    wire [31:0] request_rhs_magnitude;
    wire request_first_subtract;
    wire [32:0] request_first_remainder;
    wire [31:0] request_first_quotient;

    wire [32:0] iteration_trial;
    wire [32:0] iteration_diff;
    wire iteration_subtract;
    wire [32:0] iteration_remainder;
    wire [31:0] iteration_quotient;
    wire [31:0] signed_quotient;
    wire [31:0] signed_remainder;
    wire [31:0] iteration_result;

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

    assign request_operation_valid =
        (request_op_i == `RV32_OP_DIV) ||
        (request_op_i == `RV32_OP_DIVU) ||
        (request_op_i == `RV32_OP_REM) ||
        (request_op_i == `RV32_OP_REMU);
    assign request_signed =
        (request_op_i == `RV32_OP_DIV) ||
        (request_op_i == `RV32_OP_REM);
    assign request_select_remainder =
        (request_op_i == `RV32_OP_REM) ||
        (request_op_i == `RV32_OP_REMU);

    /* verilator lint_off UNUSEDSIGNAL */
    wire [32:0] request_lhs_neg = fast_add32(~request_lhs_i, 32'd0, 1'b1);
    wire [32:0] request_rhs_neg = fast_add32(~request_rhs_i, 32'd0, 1'b1);
    /* verilator lint_on UNUSEDSIGNAL */
    assign request_lhs_magnitude = request_signed && request_lhs_i[31] ?
        request_lhs_neg[31:0] : request_lhs_i;
    assign request_rhs_magnitude = request_signed && request_rhs_i[31] ?
        request_rhs_neg[31:0] : request_rhs_i;

    // First trial is 0 or 1, so compare/subtract reduces to checking rhs <= 1.
    wire request_rhs_hi_zero = (request_rhs_magnitude[31:1] == 31'd0);
    assign request_first_subtract = request_rhs_hi_zero &&
        (!request_rhs_magnitude[0] || request_lhs_magnitude[31]);
    assign request_first_remainder = {32'd0,
        request_lhs_magnitude[31] && !(request_rhs_hi_zero && request_rhs_magnitude[0])};
    assign request_first_quotient =
        {request_lhs_magnitude[30:0], request_first_subtract};

    assign iteration_trial =
        {remainder_reg[31:0], quotient_reg[31]};
    assign iteration_diff = fast_add32(iteration_trial[31:0], ~divisor_reg, 1'b1);
    assign iteration_subtract = iteration_trial[32] || iteration_diff[32];
    assign iteration_remainder = iteration_subtract ?
        {1'b0, iteration_diff[31:0]} : iteration_trial;
    assign iteration_quotient =
        {quotient_reg[30:0], iteration_subtract};

    /* verilator lint_off UNUSEDSIGNAL */
    wire [32:0] signed_quotient_neg = fast_add32(~iteration_quotient, 32'd0, 1'b1);
    wire [32:0] signed_remainder_neg = fast_add32(~iteration_remainder[31:0], 32'd0, 1'b1);
    /* verilator lint_on UNUSEDSIGNAL */
    assign signed_quotient = quotient_negative_reg ?
        signed_quotient_neg[31:0] : iteration_quotient;
    assign signed_remainder = remainder_negative_reg ?
        signed_remainder_neg[31:0] : iteration_remainder[31:0];
    assign iteration_result = !operation_valid_reg ? 32'd0 :
        (select_remainder_reg ? signed_remainder :
        (divide_by_zero_reg ? 32'hffffffff : signed_quotient));

    assign request_ready_o = !reset_i && !flush_i && !busy_reg &&
        (!response_valid_reg || response_ready_i);

    assign response_valid_o =
        !reset_i && !flush_i && response_valid_reg;
    assign response_value_o = (!reset_i && !flush_i) ?
        response_value_reg : 32'd0;
    assign response_rob_tag_o = (!reset_i && !flush_i) ?
        response_rob_tag_reg : {ROB_TAG_WIDTH{1'b0}};

    always @(posedge clk_i) begin
        if (reset_i) begin
            busy_reg <= 1'b0;
            remainder_reg <= 33'd0;
            quotient_reg <= 32'd0;
            divisor_reg <= 32'd0;
            iteration_count_reg <= 6'd0;
            quotient_negative_reg <= 1'b0;
            remainder_negative_reg <= 1'b0;
            select_remainder_reg <= 1'b0;
            divide_by_zero_reg <= 1'b0;
            operation_valid_reg <= 1'b0;
            request_rob_tag_reg <= {ROB_TAG_WIDTH{1'b0}};
            response_valid_reg <= 1'b0;
            response_value_reg <= 32'd0;
            response_rob_tag_reg <= {ROB_TAG_WIDTH{1'b0}};
        end else if (flush_i) begin
            busy_reg <= 1'b0;
            remainder_reg <= 33'd0;
            quotient_reg <= 32'd0;
            divisor_reg <= 32'd0;
            iteration_count_reg <= 6'd0;
            quotient_negative_reg <= 1'b0;
            remainder_negative_reg <= 1'b0;
            select_remainder_reg <= 1'b0;
            divide_by_zero_reg <= 1'b0;
            operation_valid_reg <= 1'b0;
            request_rob_tag_reg <= {ROB_TAG_WIDTH{1'b0}};
            response_valid_reg <= 1'b0;
            response_value_reg <= 32'd0;
            response_rob_tag_reg <= {ROB_TAG_WIDTH{1'b0}};
        end else begin
            if (response_valid_reg && response_ready_i) begin
                response_valid_reg <= 1'b0;
                response_value_reg <= 32'd0;
                response_rob_tag_reg <= {ROB_TAG_WIDTH{1'b0}};
            end

            if (request_ready_o) begin
                // Decouple idle payload flops from request_valid_i fanout.
                if (request_valid_i)
                    busy_reg <= 1'b1;
                remainder_reg <= request_first_remainder;
                quotient_reg <= request_first_quotient;
                divisor_reg <= request_rhs_magnitude;
                iteration_count_reg <= 6'd1;
                quotient_negative_reg <= request_signed &&
                    (request_lhs_i[31] ^ request_rhs_i[31]);
                remainder_negative_reg <=
                    request_signed && request_lhs_i[31];
                select_remainder_reg <= request_select_remainder;
                divide_by_zero_reg <= request_rhs_magnitude == 32'd0;
                operation_valid_reg <= request_operation_valid;
                request_rob_tag_reg <= request_rob_tag_i;
            end else if (busy_reg) begin
                remainder_reg <= iteration_remainder;
                quotient_reg <= iteration_quotient;
                if (iteration_count_reg == 6'd31) begin
                    busy_reg <= 1'b0;
                    iteration_count_reg <= 6'd0;
                    response_valid_reg <= 1'b1;
                    response_value_reg <= iteration_result;
                    response_rob_tag_reg <= request_rob_tag_reg;
                end else begin
                    iteration_count_reg <= iteration_count_reg + 6'd1;
                end
            end
        end
    end

endmodule
