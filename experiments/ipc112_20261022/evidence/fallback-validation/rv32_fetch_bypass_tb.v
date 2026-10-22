`timescale 1ns/1ps
`include "rv32im_defs.vh"

module rv32_fetch_bypass_tb;
    parameter FE_WIDTH = 4;
    parameter BE_WIDTH = 4;
    parameter USE_SRAM = 1;
    reg clk = 0;
    reg reset = 1;
    reg redirect = 0;
    reg [31:0] redirect_pc = 0;
    reg cache_ready = 0;
    reg cache_valid = 0;
    reg [31:0] cache_pc = 0;
    reg [127:0] cache_line = 0;
    reg cache_error = 0;
    reg [FE_WIDTH-1:0] fetch_ready = 0;
    wire flush;
    wire request_valid;
    wire [31:0] request_pc;
    wire response_ready;
    wire [FE_WIDTH-1:0] fetch_valid;
    wire [FE_WIDTH*32-1:0] fetch_pc;
    wire [FE_WIDTH*32-1:0] fetch_instruction;
    wire [FE_WIDTH*32-1:0] fetch_next;
    wire [FE_WIDTH-1:0] fetch_error;
    wire [3:0] occupancy;
    integer checks = 0;
    integer consumed;
    integer lane;
    integer remaining;
    reg [127:0] line_value;
    reg [FE_WIDTH*32-1:0] held_pc;
    reg [FE_WIDTH*32-1:0] held_instruction;
    reg [FE_WIDTH*32-1:0] held_next;

    rv32_fetch_pipeline #(.FE_WIDTH(FE_WIDTH), .BE_WIDTH(BE_WIDTH),
        .FETCH_LINE_BUFFER_ENTRIES(64), .FETCH_LINE_BUFFER_SRAM(USE_SRAM)) dut (
        .clk_i(clk), .reset_i(reset), .redirect_valid_i(redirect),
        .redirect_pc_i(redirect_pc), .icache_flush_o(flush),
        .icache_request_valid_o(request_valid), .icache_request_ready_i(cache_ready),
        .icache_request_pc_o(request_pc), .icache_response_valid_i(cache_valid),
        .icache_response_ready_o(response_ready), .icache_response_pc_i(cache_pc),
        .icache_response_line_i(cache_line), .icache_response_error_i(cache_error),
        .predictor_update_valid_i({BE_WIDTH{1'b0}}),
        .predictor_update_op_i({(BE_WIDTH*`RV32_OP_WIDTH){1'b0}}),
        .predictor_update_pc_i({(BE_WIDTH*32){1'b0}}),
        .predictor_update_predicted_next_pc_i({(BE_WIDTH*32){1'b0}}),
        .predictor_update_actual_next_pc_i({(BE_WIDTH*32){1'b0}}),
        .predictor_update_actual_taken_i({BE_WIDTH{1'b0}}),
        .conditional_correct_o(), .conditional_total_o(), .jal_correct_o(),
        .jal_total_o(), .jalr_correct_o(), .jalr_total_o(),
        .control_correct_o(), .control_total_o(), .fetch_valid_o(fetch_valid),
        .fetch_ready_i(fetch_ready), .fetch_pc_o(fetch_pc),
        .fetch_instruction_o(fetch_instruction), .fetch_predicted_next_pc_o(fetch_next),
        .fetch_error_o(fetch_error), .fetch_occupancy_o(occupancy)
    );
    always #5 clk = ~clk;
    task tick;
        begin @(posedge clk); #1; end
    endtask
    task check;
        input condition;
        input [8*100-1:0] message;
        begin
            checks = checks + 1;
            if (condition !== 1'b1) begin
                $display("ERROR fetch_bypass FE=%0d BE=%0d SRAM=%0d: %0s",
                    FE_WIDTH, BE_WIDTH, USE_SRAM, message);
                $finish(1);
            end
        end
    endtask
    function [FE_WIDTH-1:0] prefix;
        input integer count;
        integer i;
        begin
            prefix = 0;
            for (i = 0; i < FE_WIDTH; i = i + 1)
                prefix[i] = i < count;
        end
    endfunction
    task initialize;
        begin
            reset = 1; redirect = 0; cache_ready = 0; cache_valid = 0;
            cache_error = 0; fetch_ready = 0; cache_pc = 0;
            tick; tick; reset = 0; #1;
        end
    endtask
    task request_zero;
        begin
            check(request_valid && request_pc == 0, "initial request missing");
            cache_ready = 1; tick; cache_ready = 0; #1;
        end
    endtask
    task offer_line;
        begin
            cache_valid = 1; cache_pc = 0; cache_line = line_value;
            cache_error = 0; #1;
        end
    endtask
    task check_bundle;
        input integer first;
        input integer count;
        integer i;
        begin
            check(fetch_valid == prefix(count), "wrong valid prefix");
            for (i = 0; i < FE_WIDTH; i = i + 1)
                if (i < count) begin
                    check(fetch_pc[i*32 +: 32] == (first+i)*4, "wrong ordered PC");
                    check(fetch_instruction[i*32 +: 32] == line_value[(first+i)*32 +: 32],
                        "wrong ordered instruction");
                    check(fetch_next[i*32 +: 32] == (first+i+1)*4, "wrong next PC");
                    check(!fetch_error[i], "unexpected fetch error");
                end
        end
    endtask

    initial begin
        line_value = {32'h00400093,32'h00300093,32'h00200093,32'h00100093};
        for (consumed = 0; consumed <= FE_WIDTH; consumed = consumed + 1) begin
            initialize;
            request_zero;
            fetch_ready = prefix(consumed);
            offer_line;
            check(response_ready && occupancy == 0, "empty response was not accepted");
            check_bundle(0, FE_WIDTH);
            tick;
            cache_valid = 0; fetch_ready = 0; #1;
            remaining = FE_WIDTH-consumed;
            check(occupancy == remaining, "partial consume occupancy mismatch");
            check_bundle(consumed, remaining);
            held_pc = fetch_pc; held_instruction = fetch_instruction; held_next = fetch_next;
            tick; tick;
            check(fetch_pc == held_pc && fetch_instruction == held_instruction && fetch_next == held_next,
                "unconsumed remainder changed under backpressure");
            fetch_ready = prefix(remaining);
            tick; fetch_ready = 0; #1;
            // A cached sequential line can already be present behind this packet.
            check(occupancy <= FE_WIDTH, "partial consume duplicated queue entries");
        end

        initialize;
        request_zero;
        cache_valid = 1; cache_pc = 32'h100; cache_line = line_value; #1;
        check(fetch_valid == 0 && response_ready, "stale response reached bypass");
        tick;
        offer_line;
        fetch_ready = prefix(FE_WIDTH); #1;
        check_bundle(0, FE_WIDTH);
        redirect = 1; redirect_pc = 32'h200; #1;
        check(fetch_valid == 0 && !response_ready && flush, "redirect did not suppress bypass");
        tick; redirect = 0; fetch_ready = 0; #1;
        check(occupancy == 0 && fetch_valid == 0, "redirect retained response payload");
        tick; cache_valid = 0; #1;

        initialize;
        request_zero;
        cache_valid = 1; cache_pc = 0; cache_line = line_value; cache_error = 1;
        fetch_ready = prefix(1); #1;
        check(fetch_valid == prefix(1) && fetch_error[0] && fetch_instruction[31:0] == 0,
            "fault did not bypass as one precise item");
        tick; cache_valid = 0; cache_error = 0; fetch_ready = 0; #1;
        check(occupancy == 0 && !request_valid, "consumed fault did not stop requests");

        initialize;
        request_zero;
        offer_line;
        tick; cache_valid = 0; #1;
        redirect = 1; redirect_pc = 0; tick; redirect = 0; #1;
        check(!request_valid, "warm target did not use line buffer");
        tick;
        cache_valid = 1; cache_pc = 0; cache_error = 1; cache_line = {128{1'b1}};
        fetch_ready = prefix(FE_WIDTH); #1;
        check(!response_ready, "external response overtook local bypass");
        check_bundle(0, FE_WIDTH);
        tick; cache_valid = 0; cache_error = 0; fetch_ready = 0; #1;
        check(occupancy <= FE_WIDTH && fetch_error == 0, "local bypass lost ownership");

        initialize;
        request_zero;
        cache_valid = 1; cache_pc = 0; cache_line = line_value;
        cache_line[31:0] = 32'h1000006f; fetch_ready = prefix(FE_WIDTH); #1;
        check(fetch_valid == prefix(1) && fetch_next[31:0] == 256,
            "taken control did not truncate bypass packet");
        tick; cache_valid = 0; fetch_ready = 0; #1;
        check(occupancy == 0 && flush, "taken packet left duplicate queue payload");
        $display("PASS fetch_bypass FE=%0d BE=%0d SRAM=%0d checks=%0d",
            FE_WIDTH,BE_WIDTH,USE_SRAM,checks);
        $finish;
    end
    initial begin #20000; $display("ERROR fetch_bypass timeout"); $finish(1); end
endmodule
