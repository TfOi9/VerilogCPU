`timescale 1ns/1ps

module rv32_completion_cyclic_select_tb;
    parameter ENTRIES = 7;
    parameter PORTS = 4;
    parameter SLOT_WIDTH = 3;
    localparam DATA_WIDTH = 117;

    reg clk;
    reg reset;
    reg recover;
    reg [ENTRIES-1:0] source_valid;
    reg [ENTRIES-1:0] start;
    reg [PORTS-1:0] locked;
    reg [(PORTS*SLOT_WIDTH)-1:0] locked_slot;
    reg [(ENTRIES*SLOT_WIDTH)-1:0] age;
    reg [(ENTRIES*7)-1:0] source_tag;
    reg [(ENTRIES*32)-1:0] source_value;
    reg [ENTRIES-1:0] source_control;
    reg [ENTRIES-1:0] source_taken;
    reg [(ENTRIES*32)-1:0] source_pc;
    reg [ENTRIES-1:0] source_exception;
    reg [(ENTRIES*4)-1:0] source_cause;
    reg [(ENTRIES*32)-1:0] source_tval;
    wire [(ENTRIES*DATA_WIDTH)-1:0] input_data;
    wire [(PORTS*DATA_WIDTH)-1:0] actual_data;
    wire [PORTS-1:0] actual_valid;
    wire [(PORTS*7)-1:0] actual_tag;
    wire [(PORTS*32)-1:0] actual_value;
    wire [PORTS-1:0] actual_control;
    wire [PORTS-1:0] actual_taken;
    wire [(PORTS*32)-1:0] actual_pc;
    wire [PORTS-1:0] actual_exception;
    wire [(PORTS*4)-1:0] actual_cause;
    wire [(PORTS*32)-1:0] actual_tval;
    wire [PORTS-1:0] reference_valid;
    wire [(PORTS*SLOT_WIDTH)-1:0] reference_slot;
    wire [(PORTS*ENTRIES)-1:0] reference_mask;
    wire [(PORTS*DATA_WIDTH)-1:0] reference_data;
    reg [PORTS-1:0] expected_valid;
    reg [(PORTS*SLOT_WIDTH)-1:0] expected_slot;
    reg [(PORTS*ENTRIES)-1:0] expected_mask;
    reg [(PORTS*DATA_WIDTH)-1:0] expected_data;
    reg [ENTRIES-1:0] used;
    integer test_count;
    integer start_index;
    integer mask_index;
    integer lock_code;
    integer lock_limit;
    integer digit_code;
    integer digit;
    integer lane;
    integer entry;
    integer offset;
    integer source;
    integer selected;
    integer distinct;

    rv32_completion_writeback_network #(
        .BE_WIDTH(PORTS), .SOURCE_COUNT(ENTRIES), .FALLTHROUGH(1)
    ) dut (
        .clk_i(clk), .reset_i(reset), .flush_i(1'b0), .recover_i(recover),
        .source_valid_i(source_valid), .source_ready_o(),
        .source_rob_tag_i(source_tag), .source_value_i(source_value),
        .source_control_valid_i(source_control), .source_control_taken_i(source_taken),
        .source_next_pc_i(source_pc), .source_exception_valid_i(source_exception),
        .source_exception_cause_i(source_cause), .source_exception_tval_i(source_tval),
        .source_lookup_tag_o(), .source_lookup_write_valid_i({ENTRIES{1'b0}}),
        .source_lookup_phys_i({(ENTRIES*6){1'b0}}),
        .completion_valid_o(actual_valid), .completion_tag_o(actual_tag),
        .completion_value_o(actual_value), .completion_control_valid_o(actual_control),
        .completion_control_taken_o(actual_taken), .completion_next_pc_o(actual_pc),
        .completion_exception_valid_o(actual_exception),
        .completion_exception_cause_o(actual_cause), .completion_exception_tval_o(actual_tval),
        .completion_ready_i({PORTS{1'b0}}), .completion_accept_i({PORTS{1'b0}}),
        .completion_writes_rd_i({PORTS{1'b0}}), .completion_phys_i({(PORTS*6){1'b0}}),
        .writeback_valid_o(), .writeback_phys_o(), .writeback_value_o()
    );

    rv32_ranked_select #(
        .ENTRIES(ENTRIES), .PORTS(PORTS), .SLOT_WIDTH(SLOT_WIDTH),
        .AGE_WIDTH(SLOT_WIDTH), .DATA_WIDTH(DATA_WIDTH)
    ) reference (
        .enable_i(!reset && !recover), .valid_i(source_valid), .age_i(age),
        .data_i(input_data), .locked_i(locked), .locked_slot_i(locked_slot),
        .valid_o(reference_valid), .slot_o(reference_slot),
        .mask_o(reference_mask), .data_o(reference_data)
    );

    genvar source_gen, lane_gen;
    generate
        for (source_gen = 0; source_gen < ENTRIES; source_gen = source_gen + 1) begin: pack_source
            assign input_data[source_gen*DATA_WIDTH +: DATA_WIDTH] =
                {7'd0, source_tval[source_gen*32 +: 32], source_cause[source_gen*4 +: 4],
                 source_exception[source_gen], source_pc[source_gen*32 +: 32],
                 source_taken[source_gen], source_control[source_gen],
                 source_value[source_gen*32 +: 32], source_tag[source_gen*7 +: 7]};
        end
        for (lane_gen = 0; lane_gen < PORTS; lane_gen = lane_gen + 1) begin: pack_output
            assign actual_data[lane_gen*DATA_WIDTH +: DATA_WIDTH] =
                {7'd0, actual_tval[lane_gen*32 +: 32], actual_cause[lane_gen*4 +: 4],
                 actual_exception[lane_gen], actual_pc[lane_gen*32 +: 32],
                 actual_taken[lane_gen], actual_control[lane_gen],
                 actual_value[lane_gen*32 +: 32], actual_tag[lane_gen*7 +: 7]};
        end
    endgenerate

    task check_selection;
        begin
            expected_valid = 0;
            expected_slot = 0;
            expected_mask = 0;
            expected_data = 0;
            used = 0;
            for (lane = 0; lane < PORTS; lane = lane + 1)
                if (locked[lane])
                    used[locked_slot[lane*SLOT_WIDTH +: SLOT_WIDTH]] = 1'b1;
            for (lane = 0; lane < PORTS; lane = lane + 1) begin
                selected = -1;
                if (locked[lane])
                    selected = locked_slot[lane*SLOT_WIDTH +: SLOT_WIDTH];
                else
                    for (offset = 0; offset < ENTRIES; offset = offset + 1) begin
                        source = start_index + offset;
                        if (source >= ENTRIES) source = source - ENTRIES;
                        if (selected < 0 && source_valid[source] && !used[source])
                            selected = source;
                    end
                if (!reset && !recover && selected >= 0) begin
                    used[selected] = 1'b1;
                    expected_valid[lane] = 1'b1;
                    expected_slot[lane*SLOT_WIDTH +: SLOT_WIDTH] = selected;
                    expected_mask[lane*ENTRIES+selected] = 1'b1;
                    expected_data[lane*DATA_WIDTH +: DATA_WIDTH] =
                        input_data[selected*DATA_WIDTH +: DATA_WIDTH];
                end
            end
            #1;
            test_count = test_count + 1;
            if (actual_valid !== reference_valid || actual_valid !== expected_valid ||
                    dut.selected_slot !== reference_slot || dut.selected_slot !== expected_slot ||
                    dut.selected_source_lane_reg !== reference_mask ||
                    dut.selected_source_lane_reg !== expected_mask ||
                    actual_data !== reference_data || actual_data !== expected_data) begin
                $display("FAIL cyclic selection entries=%0d ports=%0d start=%0d valid=%h locked=%h slots=%h test=%0d",
                    ENTRIES, PORTS, start_index, source_valid, locked, locked_slot, test_count);
                $finish(1);
            end
        end
    endtask

    initial begin
        clk = 0;
        reset = 1;
        recover = 0;
        source_valid = 0;
        start = 1;
        locked = 0;
        locked_slot = 0;
        age = 0;
        test_count = 0;
        for (entry = 0; entry < ENTRIES; entry = entry + 1) begin
            source_tag[entry*7 +: 7] = entry + 1;
            source_value[entry*32 +: 32] = 32'hcafef000 + entry;
            source_control[entry] = entry[0];
            source_taken[entry] = !entry[0];
            source_pc[entry*32 +: 32] = 32'h80000100 + entry*4;
            source_exception[entry] = entry == ENTRIES-1;
            source_cause[entry*4 +: 4] = entry;
            source_tval[entry*32 +: 32] = 32'habcdef00 + entry;
        end
        #1; clk = 1; #1; clk = 0; reset = 0;
        force dut.round_robin_start_reg = start;
        force dut.stalled_lane = locked;
        force dut.stalled_slot = locked_slot;
        lock_limit = 1;
        for (lane = 0; lane < PORTS; lane = lane + 1)
            lock_limit = lock_limit * (ENTRIES+1);
        for (start_index = 0; start_index < ENTRIES; start_index = start_index + 1) begin
            start = 1 << start_index;
            for (entry = 0; entry < ENTRIES; entry = entry + 1)
                age[entry*SLOT_WIDTH +: SLOT_WIDTH] =
                    entry >= start_index ? entry-start_index : entry+ENTRIES-start_index;
            for (lock_code = 0; lock_code < lock_limit; lock_code = lock_code + 1) begin
                digit_code = lock_code;
                locked = 0;
                locked_slot = 0;
                used = 0;
                distinct = 1;
                for (lane = 0; lane < PORTS; lane = lane + 1) begin
                    digit = digit_code % (ENTRIES+1);
                    digit_code = digit_code / (ENTRIES+1);
                    if (digit != 0) begin
                        locked[lane] = 1'b1;
                        locked_slot[lane*SLOT_WIDTH +: SLOT_WIDTH] = digit-1;
                        if (used[digit-1]) distinct = 0;
                        used[digit-1] = 1'b1;
                    end
                end
                if (distinct) begin
                    for (mask_index = 0; mask_index < (1 << ENTRIES); mask_index = mask_index + 1) begin
                        // Exhaust small configurations and unlocked masks; sample every lock placement otherwise.
                        if (ENTRIES <= 4 || lock_code == 0 || mask_index == 0 ||
                                mask_index == (1 << ENTRIES)-1 ||
                                (mask_index & (mask_index-1)) == 0 ||
                                (((~mask_index) & ((1 << ENTRIES)-1)) &
                                 (((~mask_index) & ((1 << ENTRIES)-1))-1)) == 0 ||
                                mask_index == ((lock_code*13+start_index*29) & ((1 << ENTRIES)-1))) begin
                            source_valid = mask_index;
                            check_selection;
                        end
                    end
                end
            end
            recover = 1;
            check_selection;
            recover = 0;
            reset = 1;
            check_selection;
            reset = 0;
        end
        $display("PASS rv32_completion_cyclic_select_tb entries=%0d ports=%0d checks=%0d",
            ENTRIES, PORTS, test_count);
        $finish;
    end

    initial begin
        #10000000;
        $display("FAIL cyclic selection simulation timeout");
        $finish(1);
    end
endmodule
