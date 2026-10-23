`timescale 1ns/1ps

module rv32_completion_cyclic_sequence_tb;
    // Sparse valid lanes are legal; completion ready must remain uniform.
    parameter ENTRIES = 2;
    parameter VIOLATION = 0;
    localparam PORTS = 4;
    reg clk = 0;
    reg reset = 1;
    reg flush = 0;
    reg recover = 0;
    reg [ENTRIES-1:0] source_valid = 0;
    reg [ENTRIES*7-1:0] source_tag = 0;
    reg [ENTRIES*32-1:0] source_value = 0;
    reg [PORTS-1:0] ready = 0;
    wire [ENTRIES-1:0] actual_ready;
    wire [ENTRIES-1:0] reference_ready;
    wire [PORTS-1:0] actual_valid;
    wire [PORTS-1:0] reference_valid;
    wire [PORTS*7-1:0] actual_tag;
    wire [PORTS*7-1:0] reference_tag;
    wire [PORTS*32-1:0] actual_value;
    wire [PORTS*32-1:0] reference_value;
    wire [PORTS*71-1:0] actual_metadata;
    wire [PORTS*71-1:0] reference_metadata;
    integer checks = 0;
    integer clock_steps = 0;
    integer accepted = 0;
    integer stall_steps = 0;
    integer recover_steps = 0;
    integer flush_steps = 0;
    integer entry;
    integer lane;
    reg initialized = 0;

    rv32_completion_writeback_network #(.BE_WIDTH(PORTS), .SOURCE_COUNT(ENTRIES),
        .FALLTHROUGH(1)) dut (
        .clk_i(clk), .reset_i(reset), .flush_i(flush), .recover_i(recover),
        .source_valid_i(source_valid), .source_ready_o(actual_ready),
        .source_rob_tag_i(source_tag), .source_value_i(source_value),
        .source_control_valid_i({ENTRIES{1'b0}}), .source_control_taken_i({ENTRIES{1'b0}}),
        .source_next_pc_i({(ENTRIES*32){1'b0}}),
        .source_exception_valid_i({ENTRIES{1'b0}}), .source_exception_cause_i({(ENTRIES*4){1'b0}}),
        .source_exception_tval_i({(ENTRIES*32){1'b0}}), .source_lookup_tag_o(),
        .source_lookup_write_valid_i({ENTRIES{1'b0}}), .source_lookup_phys_i({(ENTRIES*6){1'b0}}),
        .completion_valid_o(actual_valid), .completion_tag_o(actual_tag),
        .completion_value_o(actual_value), .completion_control_valid_o(actual_metadata[0 +: 4]),
        .completion_control_taken_o(actual_metadata[4 +: 4]),
        .completion_next_pc_o(actual_metadata[8 +: 128]),
        .completion_exception_valid_o(actual_metadata[136 +: 4]),
        .completion_exception_cause_o(actual_metadata[140 +: 16]),
        .completion_exception_tval_o(actual_metadata[156 +: 128]),
        .completion_ready_i(ready), .completion_accept_i(actual_valid & ready),
        .completion_writes_rd_i(4'b0), .completion_phys_i(24'b0),
        .writeback_valid_o(), .writeback_phys_o(), .writeback_value_o());

    rv32_completion_writeback_reference #(.BE_WIDTH(PORTS), .SOURCE_COUNT(ENTRIES),
        .FALLTHROUGH(1)) reference (
        .clk_i(clk), .reset_i(reset), .flush_i(flush), .recover_i(recover),
        .source_valid_i(source_valid), .source_ready_o(reference_ready),
        .source_rob_tag_i(source_tag), .source_value_i(source_value),
        .source_control_valid_i({ENTRIES{1'b0}}), .source_control_taken_i({ENTRIES{1'b0}}),
        .source_next_pc_i({(ENTRIES*32){1'b0}}),
        .source_exception_valid_i({ENTRIES{1'b0}}), .source_exception_cause_i({(ENTRIES*4){1'b0}}),
        .source_exception_tval_i({(ENTRIES*32){1'b0}}), .source_lookup_tag_o(),
        .source_lookup_write_valid_i({ENTRIES{1'b0}}), .source_lookup_phys_i({(ENTRIES*6){1'b0}}),
        .completion_valid_o(reference_valid), .completion_tag_o(reference_tag),
        .completion_value_o(reference_value), .completion_control_valid_o(reference_metadata[0 +: 4]),
        .completion_control_taken_o(reference_metadata[4 +: 4]),
        .completion_next_pc_o(reference_metadata[8 +: 128]),
        .completion_exception_valid_o(reference_metadata[136 +: 4]),
        .completion_exception_cause_o(reference_metadata[140 +: 16]),
        .completion_exception_tval_o(reference_metadata[156 +: 128]),
        .completion_ready_i(ready), .completion_accept_i(reference_valid & ready),
        .completion_writes_rd_i(4'b0), .completion_phys_i(24'b0),
        .writeback_valid_o(), .writeback_phys_o(), .writeback_value_o());

    always #5 clk = ~clk;
    task check;
        input condition;
        input [8*100-1:0] message;
        begin
            checks = checks + 1;
            if (condition !== 1'b1) begin
                $display("FAIL cyclic sequence entries=%0d step=%0d: %0s", ENTRIES, clock_steps, message);
                $finish(1);
            end
        end
    endtask
    task compare;
        begin
            check(actual_ready === reference_ready && actual_valid === reference_valid &&
                actual_tag === reference_tag && actual_value === reference_value &&
                actual_metadata === reference_metadata, "public outputs differ from ranked network");
            if (initialized)
                check(dut.round_robin_start_reg === reference.round_robin_start_reg &&
                    dut.stalled_lane === reference.stalled_lane,
                    "round robin or lock state differs from ranked network");
        end
    endtask
    task tick;
        begin
            #1; compare;
            if (!reset && !flush && !recover) begin
                for (lane = 0; lane < PORTS; lane = lane + 1)
                    if (actual_valid[lane] && ready[lane]) accepted = accepted + 1;
                if (actual_valid != 0 && ready == 0) stall_steps = stall_steps + 1;
            end
            if (recover) recover_steps = recover_steps + 1;
            if (flush) flush_steps = flush_steps + 1;
            @(posedge clk); #1; initialized = 1; clock_steps = clock_steps + 1; compare;
        end
    endtask

    initial begin
        for (entry = 0; entry < ENTRIES; entry = entry + 1) begin
            source_tag[entry*7 +: 7] = entry + 1;
            source_value[entry*32 +: 32] = 32'h12000000 + entry;
        end
        tick; reset = 0;
        if (VIOLATION != 0) begin
            source_valid = 1; ready = 4'b0010;
            @(posedge clk); #2;
            $display("FAIL cyclic sequence nonuniform ready was accepted");
            $finish(1);
        end
        source_valid[ENTRIES-1] = 1;
        tick;
        check(dut.stalled_lane === 4'b0001 && actual_tag[6:0] == ENTRIES,
            "first sparse completion was not locked");
        source_valid = {ENTRIES{1'b1}};
        tick;
        check(actual_tag[6:0] == ENTRIES, "new source displaced locked lane zero");
        if (ENTRIES == 2)
            check(actual_valid === 4'b0011 && actual_tag[13:7] == 1,
                "new source did not occupy the free lane");
        recover = 1; tick; tick;
        check(actual_valid === 0 && actual_ready === 0, "recover exposed traffic");
        recover = 0; #1;
        check(actual_tag[6:0] == ENTRIES, "recover did not preserve held completion");
        ready = 4'b1111; tick;
        check(dut.stalled_lane === 0, "accepted completions remained locked");
        if (ENTRIES == 2)
            check(dut.round_robin_start_reg === 2'b10,
                "last accepted lane did not update circular start");
        source_valid = 0; tick;
        check(actual_valid === 0, "fallthrough completions were replayed");

        // Exercise repeated sparse completions, then cancel a held packet.
        source_valid = {ENTRIES{1'b1}}; ready = 4'b1111; tick;
        source_valid = 0; tick;
        source_valid = {ENTRIES{1'b1}}; ready = 0; tick;
        flush = 1; source_valid = 0; tick; flush = 0; tick;
        check(actual_valid === 0 && dut.stalled_lane === 0 && dut.round_robin_start_reg == 1,
            "flush did not clear held completions and circular start");
        source_valid[0] = 1; ready = 0; tick;
        reset = 1; source_valid = 0; tick; reset = 0; tick;
        check(actual_valid === 0 && dut.stalled_lane === 0 && dut.round_robin_start_reg == 1,
            "warm reset retained held state");
        source_valid[0] = 1; ready = 4'b1111; tick;
        source_valid = 0; tick;
        check(actual_valid === 0, "post-reset completion did not drain");
        check(accepted >= 3 && stall_steps >= 3 && recover_steps == 2 && flush_steps == 1,
            "required sequential scenarios were not covered");
        $display("PASS rv32_completion_cyclic_sequence_tb entries=%0d clocks=%0d checks=%0d accepted=%0d stalled=%0d recover=%0d flush=%0d",
            ENTRIES, clock_steps, checks, accepted, stall_steps, recover_steps, flush_steps);
        $finish;
    end
    initial begin #10000; $display("FAIL cyclic sequence timeout"); $finish(1); end
endmodule
