`timescale 1ns/1ps

module rv32_store_hint_way_tb;
    parameter WAYS = 2;
    parameter OVERLAP_ONLY = 0;
    parameter LATE_CONFIRM = 0;
    wire confirm_valid;
    wire [1:0] confirm_id;
    wire [6:0] confirm_tag;
    reg expected_write [0:3];
    integer confirmations = 0;
    parameter HINTS = 8;
    parameter MSHRS = 2;
    localparam MEMORY_ID_WIDTH = MSHRS > 2 ? 2 : 1;
    wire [MEMORY_ID_WIDTH-1:0] mem_id;
    reg [MEMORY_ID_WIDTH-1:0] read_id = 0;
    reg [MEMORY_ID_WIDTH-1:0] write_id = 0;
    parameter NONBLOCKING = 1;
    parameter SETS = 8;
    localparam STRIDE = SETS*16;
    integer phase = 0;
    integer probes = 0;
    integer older_conflicts = 0;
    integer max_mshrs = 0;
    integer active_mshrs;
    integer mshr_scan;
    reg clk = 0;
    reg reset = 1;
    reg req_valid = 0;
    reg req_write = 0;
    reg [31:0] req_address = 0;
    reg [31:0] req_data = 0;
    reg [3:0] req_mask = 0;
    reg [1:0] req_id = 0;
    wire req_ready;
    wire irrevocable;
    wire resp_valid;
    reg resp_ready = 1;
    wire [31:0] resp_data;
    wire resp_error;
    wire [1:0] resp_id;
    wire [6:0] resp_tag;
    wire mem_valid;
    wire mem_ready;
    wire mem_write;
    wire [31:0] mem_address;
    wire [127:0] mem_data;
    wire [15:0] mem_mask;
    wire mem_resp_valid;
    wire mem_resp_ready;
    wire mem_resp_write;
    wire mem_resp_error;
    wire [127:0] mem_resp_data;
    reg hold_read_response = 0;
    reg read_pending = 0;
    reg write_pending = 0;
    reg read_error = 0;
    reg write_error = 0;
    reg inject_read_error = 0;
    reg inject_write_error = 0;
    reg [127:0] read_data;
    integer read_due;
    integer write_due;
    reg backing_valid [0:127];
    reg [27:0] backing_address [0:127];
    reg [127:0] backing_data [0:127];
    reg reference_valid [0:511];
    reg [29:0] reference_address [0:511];
    reg [31:0] reference_data [0:511];
    reg pending [0:3];
    reg [31:0] expected_data [0:3];
    reg expected_error [0:3];
    reg expected_posted [0:3];
    integer overlap_events = 0;
    integer overlap_slot_events = 0;
    wire overlap_slot_matches;
    integer cycle = 0;
    integer checks = 0;
    integer grants = 0;
    integer next_id = 0;
    integer last_grant = 0;
    integer memory_slot;
    integer reference_slot;
    integer scan;
    integer lane;
    integer step;
    integer wait_count;
    integer last_response_cycle;
    reg held = 0;
    reg [31:0] held_data;
    reg held_error;
    reg [1:0] held_id;
    reg [31:0] value;

    always #5 clk = ~clk;
    rv32_l1_data_cache #(
        .CACHE_SIZE_BYTES(SETS*WAYS*16), .NUM_SETS(SETS), .NUM_WAYS(WAYS),
        .LATE_STORE_CONFIRM(LATE_CONFIRM), .STORE_HINTS(HINTS),
        .MSHR_ENTRIES(MSHRS), .NONBLOCKING(NONBLOCKING)
    ) cache (
        .memory_request_id_o(mem_id),
        .memory_response_id_i(mem_resp_write ? write_id : read_id),
        .prefetch_enable_i(1'b0), .idle_o(),
        .clk_i(clk), .reset_i(reset), .request_valid_i(req_valid),
        .request_ready_o(req_ready), .store_confirm_valid_o(confirm_valid), .store_confirm_id_o(confirm_id),
        .store_confirm_rob_tag_o(confirm_tag),
        .aux_response_valid_i(1'b0), .aux_response_ready_o(),
        .aux_response_id_i(2'd0), .aux_response_rob_tag_i(7'd0),
        .aux_response_error_i(1'b0),
        .request_irrevocable_o(irrevocable),
        .request_write_i(req_write), .request_rob_tag_i({5'd0, req_id}),
        .request_id_i(req_id), .request_address_i(req_address),
        .request_write_data_i(req_data), .request_byte_enable_i(req_mask),
        .response_valid_o(resp_valid), .response_ready_i(resp_ready),
        .response_read_data_o(resp_data), .response_error_o(resp_error),
        .response_id_o(resp_id), .response_rob_tag_o(resp_tag),
        .memory_request_valid_o(mem_valid), .memory_request_ready_i(mem_ready),
        .memory_request_write_o(mem_write), .memory_request_address_o(mem_address),
        .memory_request_write_data_o(mem_data), .memory_request_byte_enable_o(mem_mask),
        .memory_response_valid_i(mem_resp_valid), .memory_response_ready_o(mem_resp_ready),
        .memory_response_write_i(mem_resp_write), .memory_response_read_data_i(mem_resp_data),
        .memory_response_error_i(mem_resp_error), .hit_event_o(), .miss_event_o()
    );
    assign mem_ready = mem_write ? !write_pending : !read_pending;
    assign mem_resp_write = write_pending && cycle >= write_due;
    assign mem_resp_valid = mem_resp_write ||
        (read_pending && !hold_read_response && cycle >= read_due);
    assign mem_resp_error = mem_resp_write ? write_error : read_error;
    assign mem_resp_data = mem_resp_write ? 128'd0 : read_data;

    generate
        if (HINTS > 0) begin : overlap_hint_observer
            assign overlap_slot_matches =
                cache.legacy_hints.hint_valid[cache.legacy_hints.hint_next] &&
                cache.legacy_hints.hint_line[cache.legacy_hints.hint_next] == 0 &&
                cache.legacy_hints.hint_way[cache.legacy_hints.hint_next] == cache.s2_way;
        end else begin : overlap_no_hints
            assign overlap_slot_matches = 1'b0;
        end
    endgenerate

    // Observe reachable state; stimulus changes only cache interface inputs.
    always @(posedge clk) begin
        if (!reset && OVERLAP_ONLY && cache.m_allocate && cache.refill_install) begin
            if (cache.s2_set == cache.miss_index)
                fail("overlap did not use distinct sets");
            overlap_events = overlap_events + 1;
            if (overlap_slot_matches === 1'b1)
                overlap_slot_events = overlap_slot_events + 1;
            $display("COVER Store hint overlap allocate_set=%0d refill_set=%0d victim_way=%0d slot_match=%0d",
                cache.s2_set, cache.miss_index, cache.s2_way, overlap_slot_matches);
        end
    end

    task fail;
        input [8*100-1:0] reason;
        begin
            $display("FAIL Store hint way ways=%0d hints=%0d mshrs=%0d cycle=%0d phase=%0d address=%h: %0s",
                WAYS, HINTS, MSHRS, cycle, phase, req_address, reason);
            $stop;
        end
    endtask
    function [31:0] initial_word;
        input [31:0] address;
        begin initial_word = 32'h91a30000 ^ address; end
    endfunction
    function [31:0] reference_word;
        input [31:0] address;
        integer index;
        begin
            reference_word = initial_word(address);
            for (index = 0; index < 512; index = index + 1)
                if (reference_valid[index] && reference_address[index] == address[31:2])
                    reference_word = reference_data[index];
        end
    endfunction

    always @(posedge clk) begin
        cycle = cycle + 1;
        if (!reset) begin
            if (held && (!resp_valid || resp_data !== held_data ||
                    resp_error !== held_error || resp_id !== held_id))
                fail("response changed under backpressure");
            held = resp_valid && !resp_ready;
            held_data = resp_data; held_error = resp_error; held_id = resp_id;
            if (confirm_valid) begin
                if (!pending[confirm_id] || !expected_write[confirm_id] ||
                        expected_error[confirm_id] || expected_posted[confirm_id])
                    fail("invalid or duplicate Store confirmation");
                if (confirm_tag !== {5'd0, confirm_id})
                    fail("Store confirmation identity mismatch");
                expected_posted[confirm_id] = 1;
                confirmations = confirmations + 1;
            end
            if (resp_valid && resp_ready) begin
                if (!pending[resp_id] || resp_tag !== {5'd0, resp_id})
                    fail("response identity mismatch");
                if (resp_error !== expected_error[resp_id] || resp_data !== expected_data[resp_id])
                    fail("response value or error mismatch");
                if (expected_posted[resp_id] && resp_error)
                    fail("irrevocable request failed");
                pending[resp_id] = 0;
                checks = checks + 1;
                last_response_cycle = cycle;
            end
            active_mshrs = 0;
            for (mshr_scan = 0; mshr_scan < MSHRS; mshr_scan = mshr_scan + 1)
                if (cache.m_valid[mshr_scan]) active_mshrs = active_mshrs + 1;
            if (active_mshrs > max_mshrs) max_mshrs = active_mshrs;
            if (req_valid && req_ready) begin
                if (req_write && cache.hint_match && cache.older_conflict) begin
                    older_conflicts = older_conflicts + 1;
                    if (irrevocable) fail("older replacement bypassed proof exclusion");
                end
                if (pending[req_id]) fail("live ID reused");
                pending[req_id] = 1;
                expected_write[req_id] = req_write;
                expected_posted[req_id] = irrevocable;
                grants = grants + irrevocable;
                if (!req_write && irrevocable) fail("load received a Store grant");
                expected_data[req_id] = req_write || expected_error[req_id] ?
                    32'd0 : reference_word(req_address);
                if (req_write && !expected_error[req_id]) begin
                    reference_slot = -1;
                    for (scan = 0; scan < 512; scan = scan + 1)
                        if (reference_valid[scan] && reference_address[scan] == req_address[31:2])
                            reference_slot = scan;
                    if (reference_slot < 0)
                        for (scan = 511; scan >= 0; scan = scan - 1)
                            if (!reference_valid[scan]) reference_slot = scan;
                    if (reference_slot < 0) fail("reference capacity exhausted");
                    value = reference_word(req_address);
                    for (lane = 0; lane < 4; lane = lane + 1)
                        if (req_mask[lane]) value[lane*8 +: 8] = req_data[lane*8 +: 8];
                    reference_valid[reference_slot] = 1;
                    reference_address[reference_slot] = req_address[31:2];
                    reference_data[reference_slot] = value;
                end
            end
            if (mem_resp_valid && mem_resp_ready) begin
                if (mem_resp_write) write_pending = 0;
                else read_pending = 0;
            end
            if (mem_valid && mem_ready) begin
                memory_slot = -1;
                for (scan = 0; scan < 128; scan = scan + 1)
                    if (backing_valid[scan] && backing_address[scan] == mem_address[31:4])
                        memory_slot = scan;
                if (memory_slot < 0) begin
                    for (scan = 127; scan >= 0; scan = scan - 1)
                        if (!backing_valid[scan]) memory_slot = scan;
                    if (memory_slot < 0) fail("backing capacity exhausted");
                    backing_valid[memory_slot] = 1;
                    backing_address[memory_slot] = mem_address[31:4];
                    for (lane = 0; lane < 4; lane = lane + 1)
                        backing_data[memory_slot][lane*32 +: 32] = initial_word(mem_address+lane*4);
                end
                if (mem_write) begin
                    write_pending = 1; write_due = cycle + 4; write_id = mem_id;
                    write_error = inject_write_error; inject_write_error = 0;
                    if (!write_error)
                        for (lane = 0; lane < 16; lane = lane + 1)
                            if (mem_mask[lane])
                                backing_data[memory_slot][lane*8 +: 8] = mem_data[lane*8 +: 8];
                end else begin
                    read_pending = 1; read_due = cycle + 7; read_id = mem_id;
                    read_error = inject_read_error; inject_read_error = 0;
                    read_data = backing_data[memory_slot];
                end
            end
        end
        if (cycle > 10000) fail("watchdog");
    end
    task drain;
        begin
            wait_count = 0;
            while (pending[0] || pending[1] || pending[2] || pending[3]) begin
                @(negedge clk); wait_count = wait_count + 1;
                if (wait_count > 500) fail("drain timeout");
            end
            repeat (2) @(negedge clk);
        end
    endtask
    task send;
        input write_request;
        input [31:0] address;
        input [31:0] data;
        input [3:0] mask;
        input error;
        input integer grant;
        begin
            @(negedge clk);
            req_id = next_id[1:0]; next_id = (next_id+1)%4;
            if (pending[req_id]) fail("send reused a live ID");
            req_valid = 1; req_write = write_request;
            req_address = address; req_data = data; req_mask = mask;
            expected_error[req_id] = error;
            wait_count = 0;
            #1;
            while (!req_ready) begin
                @(negedge clk); #1; wait_count = wait_count + 1;
                if (wait_count > 500) fail("request timeout");
            end
            last_grant = irrevocable;
            if (grant >= 0 && irrevocable !== (grant != 0)) fail("unexpected residency proof");
            @(posedge clk); @(negedge clk); req_valid = 0;
        end
    endtask
    task probe;
        input [31:0] address;
        input integer grant;
        begin
            @(negedge clk);
            req_valid = 0; req_write = 1; req_address = address;
            #1;
            if (!req_ready) fail("idle proof probe not ready");
            if (irrevocable !== (grant != 0)) fail("unexpected idle residency proof");
            probes = probes + 1;
        end
    endtask
    task run_overlap;
        begin
            if (WAYS != 2 || HINTS != 8 || MSHRS < 2 || NONBLOCKING != 1 || SETS != 8)
                fail("unsupported overlap configuration");
            phase = 9;
            // Put the victim in slot 0 and the surviving way in slot 2.
            send(0, 0, 0, 0, 0, 0); drain;
            send(0, 16, 0, 0, 0, 0); drain;
            send(0, STRIDE, 0, 0, 0, 0); drain;
            for (step = 2; step <= 6; step = step + 1) begin
                send(0, step*16, 0, 0, 0, 0); drain;
            end
            probe(0, 1);
            probe(STRIDE, 1);

            // Delay an unasserted response while another request enters S2.
            hold_read_response = 1;
            send(0, 7*16, 0, 0, 0, 0);
            wait_count = 0;
            while (!read_pending || cycle < read_due) begin
                @(negedge clk); wait_count = wait_count + 1;
                if (wait_count > 500) fail("overlap memory wait timeout");
            end
            send(0, 2*STRIDE, 0, 0, 0, 0);
            repeat (2) @(negedge clk);
            #1;
            if (!cache.m_allocate || overlap_slot_matches !== 1'b1)
                fail("overlap victim slot was not reached through requests");
            hold_read_response = 0;
            #1;
            if (!cache.m_allocate || !cache.refill_install)
                fail("overlap controls were not simultaneous");
            drain;
            if (overlap_events != 1 || overlap_slot_events != 1)
                fail("missing insertion and revocation slot collision");
            // The next refill uses slot 1, leaving the other way in slot 2.
            probe(7*16, 1);
            probe(0, 0);
            probe(STRIDE, 1);
            probe(2*STRIDE, 1);
            send(1, 7*16, 32'h12344321, 5, 0, 1); drain;
            send(1, STRIDE, 32'h56788765, 10, 0, 1); drain;
            send(0, 7*16, 0, 0, 0, 0); drain;
            send(0, STRIDE, 0, 0, 0, 0); drain;
            $display("PASS Store hint overlap mshrs=%0d overlaps=%0d slot_collisions=%0d checks=%0d probes=%0d grants=%0d",
                MSHRS, overlap_events, overlap_slot_events, checks, probes, grants);
        end
    endtask

    initial begin
        for (scan = 0; scan < 128; scan = scan + 1) backing_valid[scan] = 0;
        for (scan = 0; scan < 512; scan = scan + 1) reference_valid[scan] = 0;
        for (scan = 0; scan < 4; scan = scan + 1) pending[scan] = 0;
        repeat (3) @(negedge clk); reset = 0;
        if (OVERLAP_ONLY) begin
            run_overlap;
            $finish;
        end
        phase = 1;
        // Check all refilled ways without refreshing any evicted hint.
        for (step = 0; step < WAYS; step = step + 1) begin
            send(0, step*STRIDE, 0, 0, 0, 0); drain;
        end
        for (step = 0; step < WAYS; step = step + 1)
            probe(step*STRIDE, HINTS > 0 && step >= WAYS-HINTS);
        phase = 2;
        // A successful replacement revokes only the selected victim.
        send(0, WAYS*STRIDE, 0, 0, 0, 0); drain;
        probe(0, 0);
        probe(WAYS*STRIDE, HINTS > 0);
        if (WAYS == 2) begin
            probe(STRIDE, HINTS > 1);
            // A hit can restore a hint with the nonzero physical way identity.
            send(1, STRIDE, 32'h3210abcd, 10, 0, HINTS > 1); drain;
            probe(STRIDE, HINTS > 0);
            inject_read_error = 1;
            send(0, (WAYS+1)*STRIDE, 0, 0, 1, 0); drain;
            probe(STRIDE, 0);
            probe(WAYS*STRIDE, HINTS > 1);
            send(0, (WAYS+1)*STRIDE, 0, 0, 0, 0); drain;
        end
        phase = 3;
        // An older same-set request blocks proof before it allocates an MSHR.
        for (step = 0; step < WAYS; step = step + 1) begin
            send(0, step*STRIDE+16, 0, 0, 0, 0); drain;
        end
        send(0, WAYS*STRIDE+16, 0, 0, 0, 0);
        send(1, (WAYS-1)*STRIDE+16, 32'hfedcab98, 5, 0, 0); drain;
        send(0, (WAYS-1)*STRIDE+16, 0, 0, 0, 0); drain;
        if (HINTS > 0 && older_conflicts == 0) fail("missing older conflict coverage");
        phase = 4;
        // Refill errors cannot create proof or revoke an unaffected way.
        for (step = 0; step < WAYS; step = step + 1) begin
            send(0, step*STRIDE+32, 0, 0, 0, 0); drain;
        end
        inject_read_error = 1;
        send(0, WAYS*STRIDE+32, 0, 0, 1, 0); drain;
        probe(32, 0);
        probe(WAYS*STRIDE+32, 0);
        if (WAYS == 2) probe(STRIDE+32, HINTS > 0);
        inject_read_error = 1;
        send(1, WAYS*STRIDE+32, 32'h55556666, 15, 1, 0); drain;
        if (WAYS == 2) begin
            send(1, STRIDE+32, 32'habcd7531, 12, 0, HINTS > 0); drain;
            send(0, STRIDE+32, 0, 0, 0, 0); drain;
        end
        phase = 5;
        // A failed dirty writeback leaves no proof for its attempted replacement.
        for (step = 0; step < WAYS; step = step + 1) begin
            send(0, step*STRIDE+48, 0, 0, 0, 0); drain;
        end
        send(1, 48, 32'h12345678, 15, 0, HINTS >= WAYS); drain;
        inject_write_error = 1;
        send(0, WAYS*STRIDE+48, 0, 0, 1, 0); drain;
        probe(48, 0);
        probe(WAYS*STRIDE+48, 0);
        if (WAYS == 2) probe(STRIDE+48, HINTS > 1);
        send(1, 48, 32'h76543210, 3, 0, 0); drain;
        send(0, 48, 0, 0, 0, 0); drain;
        send(0, WAYS*STRIDE+48, 0, 0, 0, 0); drain;
        probe(48, 0);
        phase = 6;
        // Distinct-set misses exercise reservations and memory response identities.
        for (step = 0; step < 4; step = step + 1)
            send(0, 32'h00100040+step*16, 0, 0, 0, 0);
        drain;
        for (step = 0; step < 4; step = step + 1) begin
            send(1, 32'h00100040+step*16, 32'hab000000+step, 15, 0, -1); drain;
            send(0, 32'h00100040+step*16, 0, 0, 0, 0); drain;
        end
        if (MSHRS > 1 && max_mshrs < 2) fail("missing concurrent MSHR coverage");
        phase = 7;
        // Preserve byte writes, response ownership, and payload under backpressure.
        resp_ready = 0;
        send(1, 32'h00100070, 32'habcdefff, 6, 0, HINTS > 0);
        repeat (8) @(negedge clk); resp_ready = 1; drain;
        send(0, 32'h00100070, 0, 0, 0, 0); drain;
        send(1, 32'h80000000, 1, 15, 1, 0); drain;
        send(1, 32'h00100071, 1, 15, 1, 0); drain;
        phase = 8;
        reset = 1; repeat (3) @(negedge clk); reset = 0;
        probe(32'h00100070, 0);
        send(1, 32'h00100070, 32'h77779999, 15, 0, 0); drain;
        if (HINTS == 0 && grants != 0) fail("disabled hints granted a Store");
        if (HINTS > 0 && grants < 2) fail("missing Store grant coverage");
        $display("PASS Store hint way ways=%0d hints=%0d mshrs=%0d nb=%0d checks=%0d probes=%0d grants=%0d older=%0d concurrent=%0d",
            WAYS, HINTS, MSHRS, NONBLOCKING, checks, probes, grants, older_conflicts, max_mshrs);
        $finish;
    end
endmodule
