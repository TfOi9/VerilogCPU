`timescale 1ns/1ps

module rv32_memory_reservation_station #(
    parameter IS_STORE = 0,
    parameter RS_ENTRIES = 8,
    parameter RS_INDEX_WIDTH = 3,
    parameter BE_WIDTH = 1,
    parameter RECOVERY_WIDTH = BE_WIDTH,
    parameter PHYS_REGS = 64,
    parameter PHYS_REG_ADDR_WIDTH = 6,
    parameter ROB_ENTRIES = 32,
    parameter ROB_INDEX_WIDTH = 5,
    parameter ROB_TAG_WIDTH = 7,
    parameter LSQ_TAG_WIDTH = 5,
    parameter DISPATCH_CAPTURE_BYPASS = 1,
    parameter AGE_ORDERED = 1,
    parameter PARALLEL_ADDR_ADD = 1,
    parameter BROADCAST_WIDTH = BE_WIDTH,
    parameter SAME_CYCLE_BROADCAST_WIDTH = BROADCAST_WIDTH
) (
    input  wire clk_i,
    input  wire reset_i,
    input  wire flush_i,
    input  wire recover_i,
    input  wire [BE_WIDTH-1:0] dispatch_valid_i,
    input  wire dispatch_fire_i,
    input  wire [(BE_WIDTH*ROB_TAG_WIDTH)-1:0] dispatch_rob_tag_i,
    input  wire [(BE_WIDTH*LSQ_TAG_WIDTH)-1:0] dispatch_lsq_tag_i,
    input  wire [(BE_WIDTH*32)-1:0] dispatch_immediate_i,
    input  wire [BE_WIDTH-1:0] dispatch_base_ready_i,
    input  wire [(BE_WIDTH*32)-1:0] dispatch_base_value_i,
    input  wire [(BE_WIDTH*PHYS_REG_ADDR_WIDTH)-1:0] dispatch_base_phys_i,
    input  wire [BE_WIDTH-1:0] dispatch_data_ready_i,
    input  wire [(BE_WIDTH*32)-1:0] dispatch_data_value_i,
    input  wire [(BE_WIDTH*PHYS_REG_ADDR_WIDTH)-1:0] dispatch_data_phys_i,
    output reg dispatch_ready_o,
    output reg [RS_INDEX_WIDTH:0] occupancy_o,
    input  wire [BROADCAST_WIDTH-1:0] broadcast_valid_i,
    input  wire [(BROADCAST_WIDTH*PHYS_REG_ADDR_WIDTH)-1:0] broadcast_phys_i,
    input  wire [(BROADCAST_WIDTH*32)-1:0] broadcast_value_i,
    input  wire [ROB_INDEX_WIDTH-1:0] rob_head_index_i,
    input  wire [RECOVERY_WIDTH-1:0] rollback_valid_i,
    input  wire [(RECOVERY_WIDTH*ROB_TAG_WIDTH)-1:0] rollback_tag_i,
    output reg address_valid_o,
    input  wire address_ready_i,
    output reg [31:0] address_o,
    output reg [ROB_TAG_WIDTH-1:0] address_rob_tag_o,
    output reg [LSQ_TAG_WIDTH-1:0] address_lsq_tag_o,
    output reg data_valid_o,
    input  wire data_ready_i,
    output reg [31:0] data_o,
    output reg [ROB_TAG_WIDTH-1:0] data_rob_tag_o,
    output reg [LSQ_TAG_WIDTH-1:0] data_lsq_tag_o
);

    /* verilator lint_off WIDTHEXPAND */
    /* verilator lint_off WIDTHTRUNC */
    /* verilator lint_off BLKSEQ */
    /* verilator lint_off UNUSEDSIGNAL */

    reg busy [0:RS_ENTRIES-1];
    reg address_sent [0:RS_ENTRIES-1];
    reg data_sent [0:RS_ENTRIES-1];
    reg [ROB_TAG_WIDTH-1:0] rob_tag [0:RS_ENTRIES-1];
    reg [LSQ_TAG_WIDTH-1:0] lsq_tag [0:RS_ENTRIES-1];
    reg [31:0] immediate [0:RS_ENTRIES-1];
    reg base_ready [0:RS_ENTRIES-1];
    reg [31:0] base_value [0:RS_ENTRIES-1];
    reg [PHYS_REG_ADDR_WIDTH-1:0] base_phys [0:RS_ENTRIES-1];
    reg store_data_ready [0:RS_ENTRIES-1];
    reg [31:0] store_data_value [0:RS_ENTRIES-1];
    reg [PHYS_REG_ADDR_WIDTH-1:0] store_data_phys [0:RS_ENTRIES-1];
    reg address_locked;
    reg [RS_INDEX_WIDTH-1:0] address_locked_slot;
    reg data_locked;
    reg [RS_INDEX_WIDTH-1:0] data_locked_slot;
    reg effective_base_ready [0:RS_ENTRIES-1];
    reg [31:0] effective_base_value [0:RS_ENTRIES-1];
    reg [31:0] issue_base_value [0:RS_ENTRIES-1];
    reg effective_data_ready [0:RS_ENTRIES-1];
    reg [31:0] effective_data_value [0:RS_ENTRIES-1];
    reg captured_base_ready [0:BE_WIDTH-1];
    reg [31:0] captured_base_value [0:BE_WIDTH-1];
    reg captured_data_ready [0:BE_WIDTH-1];
    reg [31:0] captured_data_value [0:BE_WIDTH-1];
    reg [RS_ENTRIES-1:0] reserved_slots;
    reg [RS_INDEX_WIDTH-1:0] alloc_slot [0:BE_WIDTH-1];
    reg [RS_INDEX_WIDTH-1:0] address_slot;
    reg [RS_INDEX_WIDTH-1:0] data_slot;
    integer i;
    integer j;
    integer best;
    integer occupancy_index;
    integer sequential_index;
    integer sequential_lane;
    reg address_handshake;
    reg data_handshake;

    function integer index_width_for_count;
        input integer value;
        integer n;
        begin
            n = value - 1;
            index_width_for_count = 0;
            while (n > 0) begin
                index_width_for_count = index_width_for_count + 1;
                n = n >> 1;
            end
        end
    endfunction

    function [31:0] fast_add32;
        input [31:0] a;
        input [31:0] b;
        reg [31:0] p_xor, p0, g0, p1, g1, p2, g2, p3, g3, p4, g4;
        reg [30:0] g5;
        begin
            p_xor = a ^ b;
            p0 = {p_xor[31:1], 1'b0};
            g0 = a & b;
            g1 = g0 | (p0 & {g0[30:0], 1'b0});
            p1 = p0 & {p0[30:0], 1'b0};
            g2 = g1 | (p1 & {g1[29:0], 2'b00});
            p2 = p1 & {p1[29:0], 2'b00};
            g3 = g2 | (p2 & {g2[27:0], 4'b0000});
            p3 = p2 & {p2[27:0], 4'b0000};
            g4 = g3 | (p3 & {g3[23:0], 8'd0});
            p4 = p3 & {p3[23:0], 8'd0};
            g5 = g4[30:0] | (p4[30:0] & {g4[14:0], 16'd0});
            fast_add32 = p_xor ^ {g5, 1'b0};
        end
    endfunction

    initial begin
        if ((IS_STORE != 0 && IS_STORE != 1) ||
                (BE_WIDTH != 1 && BE_WIDTH != 2 && BE_WIDTH != 4) ||
                RS_ENTRIES < BE_WIDTH || RS_ENTRIES < 2 ||
                (RS_ENTRIES & (RS_ENTRIES-1)) != 0 ||
                RS_INDEX_WIDTH != index_width_for_count(RS_ENTRIES) ||
                (ROB_ENTRIES & (ROB_ENTRIES-1)) != 0 ||
                ROB_TAG_WIDTH <= ROB_INDEX_WIDTH ||
                ROB_INDEX_WIDTH != index_width_for_count(ROB_ENTRIES) ||
                PHYS_REGS < 33 || PHYS_REG_ADDR_WIDTH !=
                    index_width_for_count(PHYS_REGS) || LSQ_TAG_WIDTH < 2) begin
            $display("ERROR rv32_memory_reservation_station invalid parameters");
            $finish(1);
        end
    end

    always @* begin
        best = -1;
        for (i = 0; i < RS_ENTRIES; i = i + 1) begin
            effective_base_ready[i] = base_ready[i];
            effective_base_value[i] = base_value[i];
            issue_base_value[i] = base_value[i];
            effective_data_ready[i] = store_data_ready[i];
            effective_data_value[i] = store_data_value[i];
            if (DISPATCH_CAPTURE_BYPASS == 0) begin
                if (!base_ready[i]) begin
                    effective_base_value[i] = 32'd0;
                    issue_base_value[i] = 32'd0;
                    for (j = 0; j < BROADCAST_WIDTH; j = j + 1) begin
                        if (broadcast_valid_i[j] &&
                                base_phys[i] == broadcast_phys_i[
                                    j*PHYS_REG_ADDR_WIDTH +: PHYS_REG_ADDR_WIDTH]) begin
                            effective_base_ready[i] = 1'b1;
                            effective_base_value[i] = effective_base_value[i] |
                                broadcast_value_i[j*32 +: 32];
                            if (j < SAME_CYCLE_BROADCAST_WIDTH)
                                issue_base_value[i] = issue_base_value[i] |
                                    broadcast_value_i[j*32 +: 32];
                        end
                    end
                end
                if (!store_data_ready[i]) begin
                    effective_data_value[i] = 32'd0;
                    for (j = 0; j < BROADCAST_WIDTH; j = j + 1) begin
                        if (broadcast_valid_i[j] &&
                                store_data_phys[i] == broadcast_phys_i[
                                    j*PHYS_REG_ADDR_WIDTH +: PHYS_REG_ADDR_WIDTH]) begin
                            effective_data_ready[i] = 1'b1;
                            effective_data_value[i] = effective_data_value[i] |
                                broadcast_value_i[j*32 +: 32];
                        end
                    end
                end
            end else begin
                for (j = 0; j < BROADCAST_WIDTH; j = j + 1) begin
                    if (broadcast_valid_i[j] && !effective_base_ready[i] &&
                            base_phys[i] == broadcast_phys_i[
                                j*PHYS_REG_ADDR_WIDTH +: PHYS_REG_ADDR_WIDTH]) begin
                        effective_base_ready[i] = 1'b1;
                        effective_base_value[i] = broadcast_value_i[j*32 +: 32];
                        if (j < SAME_CYCLE_BROADCAST_WIDTH)
                            issue_base_value[i] = broadcast_value_i[j*32 +: 32];
                    end
                    if (broadcast_valid_i[j] && !effective_data_ready[i] &&
                            store_data_phys[i] == broadcast_phys_i[
                                j*PHYS_REG_ADDR_WIDTH +: PHYS_REG_ADDR_WIDTH]) begin
                        effective_data_ready[i] = 1'b1;
                        effective_data_value[i] = broadcast_value_i[j*32 +: 32];
                    end
                end
            end
        end
        for (i = 0; i < BE_WIDTH; i = i + 1) begin
            captured_base_ready[i] = dispatch_base_ready_i[i];
            captured_base_value[i] = dispatch_base_value_i[i*32 +: 32];
            captured_data_ready[i] = dispatch_data_ready_i[i];
            captured_data_value[i] = dispatch_data_value_i[i*32 +: 32];
            if (DISPATCH_CAPTURE_BYPASS != 0) begin
                for (j = 0; j < BE_WIDTH; j = j + 1) begin
                    if (broadcast_valid_i[j] && !captured_base_ready[i] &&
                            dispatch_base_phys_i[
                                i*PHYS_REG_ADDR_WIDTH +: PHYS_REG_ADDR_WIDTH] ==
                            broadcast_phys_i[
                                j*PHYS_REG_ADDR_WIDTH +: PHYS_REG_ADDR_WIDTH]) begin
                        captured_base_ready[i] = 1'b1;
                        captured_base_value[i] = broadcast_value_i[j*32 +: 32];
                    end
                    if (broadcast_valid_i[j] && !captured_data_ready[i] &&
                            dispatch_data_phys_i[
                                i*PHYS_REG_ADDR_WIDTH +: PHYS_REG_ADDR_WIDTH] ==
                            broadcast_phys_i[
                                j*PHYS_REG_ADDR_WIDTH +: PHYS_REG_ADDR_WIDTH]) begin
                        captured_data_ready[i] = 1'b1;
                        captured_data_value[i] = broadcast_value_i[j*32 +: 32];
                    end
                end
            end
        end

        reserved_slots = 0;
        dispatch_ready_o = !reset_i && !flush_i && !recover_i;
        for (i = 0; i < BE_WIDTH; i = i + 1) begin
            alloc_slot[i] = 0;
            if (dispatch_valid_i[i]) begin
                best = -1;
                for (j = 0; j < RS_ENTRIES; j = j + 1)
                    if (!busy[j] && !reserved_slots[j] && best < 0)
                        best = j;
                if (best < 0) dispatch_ready_o = 1'b0;
                else begin
                    alloc_slot[i] = best;
                    reserved_slots[best] = 1'b1;
                end
            end
        end

    end

    localparam ADDR_PAYLOAD_WIDTH = (PARALLEL_ADDR_ADD != 0) ?
        (RS_INDEX_WIDTH + ROB_TAG_WIDTH + LSQ_TAG_WIDTH + 32) :
        (RS_INDEX_WIDTH + ROB_TAG_WIDTH + LSQ_TAG_WIDTH + 64 + 1 + SAME_CYCLE_BROADCAST_WIDTH);
    localparam DATA_PAYLOAD_WIDTH = RS_INDEX_WIDTH + ROB_TAG_WIDTH + LSQ_TAG_WIDTH + 32 + 1 + SAME_CYCLE_BROADCAST_WIDTH;
    wire select_enable = !reset_i && !flush_i && !recover_i;
    wire [RS_ENTRIES-1:0] address_eligible;
    wire [RS_ENTRIES-1:0] data_eligible;
    wire [RS_ENTRIES-1:0] address_selected;
    wire [RS_ENTRIES-1:0] data_selected;
    wire [ROB_INDEX_WIDTH-1:0] age [0:RS_ENTRIES-1];
    wire [ADDR_PAYLOAD_WIDTH-1:0] address_tree [1:2*RS_ENTRIES-1];
    wire [DATA_PAYLOAD_WIDTH-1:0] data_tree [1:2*RS_ENTRIES-1];
    wire keep_address = address_locked && address_eligible[address_locked_slot];
    wire keep_data = data_locked && data_eligible[data_locked_slot];
    genvar entry_index, older_index, node_index, wb_lane, wb_prev;
    generate
        for (entry_index = 0; entry_index < RS_ENTRIES;
                entry_index = entry_index + 1) begin: select_entry
            localparam [RS_INDEX_WIDTH-1:0] SLOT = entry_index;
            wire [RS_ENTRIES-1:0] older_address;
            wire [RS_ENTRIES-1:0] older_data;
            wire [SAME_CYCLE_BROADCAST_WIDTH-1:0] base_wb_raw;
            wire [SAME_CYCLE_BROADCAST_WIDTH-1:0] base_wb_hit;
            wire [SAME_CYCLE_BROADCAST_WIDTH-1:0] data_wb_raw;
            wire [SAME_CYCLE_BROADCAST_WIDTH-1:0] data_wb_hit;
            for (wb_lane = 0; wb_lane < SAME_CYCLE_BROADCAST_WIDTH; wb_lane = wb_lane + 1) begin: wb_match
                wire [SAME_CYCLE_BROADCAST_WIDTH-1:0] base_prior;
                wire [SAME_CYCLE_BROADCAST_WIDTH-1:0] data_prior;
                assign base_wb_raw[wb_lane] = !base_ready[entry_index] &&
                    broadcast_valid_i[wb_lane] &&
                    (base_phys[entry_index] == broadcast_phys_i[
                        wb_lane*PHYS_REG_ADDR_WIDTH +: PHYS_REG_ADDR_WIDTH]);
                assign data_wb_raw[wb_lane] = (IS_STORE != 0) && !store_data_ready[entry_index] &&
                    broadcast_valid_i[wb_lane] &&
                    (store_data_phys[entry_index] == broadcast_phys_i[
                        wb_lane*PHYS_REG_ADDR_WIDTH +: PHYS_REG_ADDR_WIDTH]);
                for (wb_prev = 0; wb_prev < SAME_CYCLE_BROADCAST_WIDTH; wb_prev = wb_prev + 1) begin: wb_prio
                    assign base_prior[wb_prev] = (wb_prev < wb_lane) ? base_wb_raw[wb_prev] : 1'b0;
                    assign data_prior[wb_prev] = (wb_prev < wb_lane) ? data_wb_raw[wb_prev] : 1'b0;
                end
                assign base_wb_hit[wb_lane] = (DISPATCH_CAPTURE_BYPASS == 0) ?
                    base_wb_raw[wb_lane] : (base_wb_raw[wb_lane] && !(|base_prior));
                assign data_wb_hit[wb_lane] = (DISPATCH_CAPTURE_BYPASS == 0) ?
                    data_wb_raw[wb_lane] : (data_wb_raw[wb_lane] && !(|data_prior));
            end
            assign age[entry_index] = (AGE_ORDERED != 0) ?
                (rob_tag[entry_index][ROB_INDEX_WIDTH-1:0] - rob_head_index_i) :
                {ROB_INDEX_WIDTH{1'b0}};
            assign address_eligible[entry_index] = busy[entry_index] &&
                !address_sent[entry_index] && (base_ready[entry_index] || (|base_wb_raw));
            assign data_eligible[entry_index] = IS_STORE != 0 && busy[entry_index] &&
                !data_sent[entry_index] && (store_data_ready[entry_index] || (|data_wb_raw));
            for (older_index = 0; older_index < RS_ENTRIES;
                    older_index = older_index + 1) begin: compare_age
                wire precedes;
                assign precedes = age[older_index] < age[entry_index] ||
                    (age[older_index] == age[entry_index] && older_index < entry_index);
                assign older_address[older_index] =
                    address_eligible[older_index] && precedes;
                assign older_data[older_index] = data_eligible[older_index] && precedes;
            end
            assign address_selected[entry_index] = select_enable &&
                address_eligible[entry_index] && (keep_address ?
                    address_locked_slot == SLOT : !(|older_address));
            assign data_selected[entry_index] = select_enable &&
                data_eligible[entry_index] && (keep_data ?
                    data_locked_slot == SLOT : !(|older_data));
            if (PARALLEL_ADDR_ADD != 0) begin: par_addr
                wire [31:0] entry_address = fast_add32(
                    issue_base_value[entry_index], immediate[entry_index]);
                assign address_tree[RS_ENTRIES+entry_index] =
                    {ADDR_PAYLOAD_WIDTH{address_selected[entry_index]}} &
                    {SLOT, rob_tag[entry_index], lsq_tag[entry_index], entry_address};
            end else begin: post_addr
                assign address_tree[RS_ENTRIES+entry_index] =
                    {ADDR_PAYLOAD_WIDTH{address_selected[entry_index]}} &
                    {SLOT, rob_tag[entry_index], lsq_tag[entry_index],
                     base_value[entry_index], immediate[entry_index],
                     base_ready[entry_index], base_wb_hit};
            end
            assign data_tree[RS_ENTRIES+entry_index] =
                {DATA_PAYLOAD_WIDTH{data_selected[entry_index]}} &
                {SLOT, rob_tag[entry_index], lsq_tag[entry_index],
                 store_data_value[entry_index],
                 store_data_ready[entry_index], data_wb_hit};
        end
        for (node_index = 1; node_index < RS_ENTRIES;
                node_index = node_index + 1) begin: select_tree
            assign address_tree[node_index] = address_tree[2*node_index] |
                address_tree[2*node_index+1];
            assign data_tree[node_index] = data_tree[2*node_index] | data_tree[2*node_index+1];
        end
    endgenerate

    wire [RS_INDEX_WIDTH-1:0] sel_addr_slot;
    wire [ROB_TAG_WIDTH-1:0] sel_addr_rob_tag;
    wire [LSQ_TAG_WIDTH-1:0] sel_addr_lsq_tag;
    wire [31:0] sel_address_out;
    wire [RS_INDEX_WIDTH-1:0] sel_data_slot;
    wire [ROB_TAG_WIDTH-1:0] sel_data_rob_tag;
    wire [LSQ_TAG_WIDTH-1:0] sel_data_lsq_tag;
    wire [31:0] sel_data_reg;
    wire sel_data_ready;
    wire [SAME_CYCLE_BROADCAST_WIDTH-1:0] sel_data_wb_hit;
    wire [31:0] data_wb_accum [0:SAME_CYCLE_BROADCAST_WIDTH];
    assign data_wb_accum[0] = 32'd0;
    generate
        if (PARALLEL_ADDR_ADD != 0) begin: par_addr_out
            assign {sel_addr_slot, sel_addr_rob_tag, sel_addr_lsq_tag, sel_address_out} =
                address_tree[1];
        end else begin: post_addr_out
            wire [31:0] sel_base_reg;
            wire [31:0] sel_imm;
            wire sel_base_ready;
            wire [SAME_CYCLE_BROADCAST_WIDTH-1:0] sel_base_wb_hit;
            wire [31:0] base_wb_accum [0:SAME_CYCLE_BROADCAST_WIDTH];
            assign base_wb_accum[0] = 32'd0;
            for (wb_lane = 0; wb_lane < SAME_CYCLE_BROADCAST_WIDTH; wb_lane = wb_lane + 1) begin: wb_base_or
                assign base_wb_accum[wb_lane+1] = base_wb_accum[wb_lane] |
                    ({32{sel_base_wb_hit[wb_lane]}} & broadcast_value_i[wb_lane*32 +: 32]);
            end
            assign {sel_addr_slot, sel_addr_rob_tag, sel_addr_lsq_tag,
                sel_base_reg, sel_imm, sel_base_ready, sel_base_wb_hit} = address_tree[1];
            wire [31:0] sel_base_value = sel_base_ready ? sel_base_reg :
                base_wb_accum[SAME_CYCLE_BROADCAST_WIDTH];
            assign sel_address_out = (|address_selected) ?
                fast_add32(sel_base_value, sel_imm) : 32'd0;
        end
        for (wb_lane = 0; wb_lane < SAME_CYCLE_BROADCAST_WIDTH; wb_lane = wb_lane + 1) begin: wb_data_or
            assign data_wb_accum[wb_lane+1] = data_wb_accum[wb_lane] |
                ({32{sel_data_wb_hit[wb_lane]}} & broadcast_value_i[wb_lane*32 +: 32]);
        end
    endgenerate
    assign {sel_data_slot, sel_data_rob_tag, sel_data_lsq_tag,
        sel_data_reg, sel_data_ready, sel_data_wb_hit} = data_tree[1];
    wire [31:0] sel_data_value = sel_data_ready ? sel_data_reg :
        data_wb_accum[SAME_CYCLE_BROADCAST_WIDTH];

    always @* begin
        address_valid_o = |address_selected;
        address_slot = sel_addr_slot;
        address_rob_tag_o = sel_addr_rob_tag;
        address_lsq_tag_o = sel_addr_lsq_tag;
        address_o = sel_address_out;
        data_valid_o = |data_selected;
        data_slot = sel_data_slot;
        data_rob_tag_o = sel_data_rob_tag;
        data_lsq_tag_o = sel_data_lsq_tag;
        data_o = sel_data_value;
    end

    always @* begin
        occupancy_o = 0;
        for (occupancy_index = 0; occupancy_index < RS_ENTRIES;
                occupancy_index = occupancy_index + 1)
            if (busy[occupancy_index]) occupancy_o = occupancy_o + 1'b1;
    end

    always @(posedge clk_i) begin
        if (reset_i || flush_i) begin
            for (sequential_index = 0; sequential_index < RS_ENTRIES;
                    sequential_index = sequential_index + 1) begin
                // Only busy resets; allocation initializes all payload fields.
                busy[sequential_index] <= 1'b0;
            end
            address_locked <= 1'b0;
            address_locked_slot <= 0;
            data_locked <= 1'b0;
            data_locked_slot <= 0;
        end else if (recover_i) begin
            address_locked <= 1'b0;
            data_locked <= 1'b0;
            for (sequential_index = 0; sequential_index < RS_ENTRIES;
                    sequential_index = sequential_index + 1) begin
                for (sequential_lane = 0; sequential_lane < RECOVERY_WIDTH;
                        sequential_lane = sequential_lane + 1) begin
                    if (rollback_valid_i[sequential_lane] &&
                            busy[sequential_index] &&
                            rob_tag[sequential_index] == rollback_tag_i[
                                sequential_lane*ROB_TAG_WIDTH +: ROB_TAG_WIDTH])
                        busy[sequential_index] <= 1'b0;
                end
            end
        end else begin
            address_locked <= address_valid_o && !address_ready_i;
            if (address_valid_o) address_locked_slot <= address_slot;
            data_locked <= data_valid_o && !data_ready_i;
            if (data_valid_o) data_locked_slot <= data_slot;
            for (sequential_index = 0; sequential_index < RS_ENTRIES;
                    sequential_index = sequential_index + 1) begin
                if (busy[sequential_index]) begin
                    if (!base_ready[sequential_index] &&
                            effective_base_ready[sequential_index]) begin
                        base_ready[sequential_index] <= 1'b1;
                        base_value[sequential_index] <= effective_base_value[sequential_index];
                    end
                    if (!store_data_ready[sequential_index] &&
                            effective_data_ready[sequential_index]) begin
                        store_data_ready[sequential_index] <= 1'b1;
                        store_data_value[sequential_index] <= effective_data_value[sequential_index];
                    end
                    address_handshake = address_valid_o && address_ready_i &&
                        address_slot == sequential_index;
                    data_handshake = data_valid_o && data_ready_i &&
                        data_slot == sequential_index;
                    if (address_handshake) address_sent[sequential_index] <= 1'b1;
                    if (data_handshake) data_sent[sequential_index] <= 1'b1;
                    if ((address_sent[sequential_index] || address_handshake) &&
                            (IS_STORE == 0 || data_sent[sequential_index] ||
                                data_handshake))
                        busy[sequential_index] <= 1'b0;
                end
            end
            if (dispatch_ready_o) begin
                for (sequential_lane = 0; sequential_lane < BE_WIDTH;
                        sequential_lane = sequential_lane + 1) begin
                    if (dispatch_valid_i[sequential_lane]) begin
                        // Idle slots capture dispatch payload without gating on dispatch_fire_i.
                        if (dispatch_fire_i) begin
                            busy[alloc_slot[sequential_lane]] <= 1'b1;
                            address_sent[alloc_slot[sequential_lane]] <= 1'b0;
                            data_sent[alloc_slot[sequential_lane]] <= 1'b0;
                        end
                        rob_tag[alloc_slot[sequential_lane]] <=
                            dispatch_rob_tag_i[
                                sequential_lane*ROB_TAG_WIDTH +: ROB_TAG_WIDTH];
                        lsq_tag[alloc_slot[sequential_lane]] <=
                            dispatch_lsq_tag_i[
                                sequential_lane*LSQ_TAG_WIDTH +: LSQ_TAG_WIDTH];
                        immediate[alloc_slot[sequential_lane]] <=
                            dispatch_immediate_i[sequential_lane*32 +: 32];
                        base_ready[alloc_slot[sequential_lane]] <=
                            captured_base_ready[sequential_lane];
                        base_value[alloc_slot[sequential_lane]] <=
                            captured_base_value[sequential_lane];
                        base_phys[alloc_slot[sequential_lane]] <=
                            dispatch_base_phys_i[
                                sequential_lane*PHYS_REG_ADDR_WIDTH +:
                                PHYS_REG_ADDR_WIDTH];
                        store_data_ready[alloc_slot[sequential_lane]] <=
                            captured_data_ready[sequential_lane];
                        store_data_value[alloc_slot[sequential_lane]] <=
                            captured_data_value[sequential_lane];
                        store_data_phys[alloc_slot[sequential_lane]] <=
                            dispatch_data_phys_i[
                                sequential_lane*PHYS_REG_ADDR_WIDTH +:
                                PHYS_REG_ADDR_WIDTH];
                    end
                end
            end
        end
    end

`ifndef SYNTHESIS
    always @(posedge clk_i) begin
        if (!reset_i && dispatch_fire_i && !dispatch_ready_o) begin
            $display("ERROR rv32_memory_reservation_station dispatch without ready");
            $finish(1);
        end
    end
`endif
endmodule
