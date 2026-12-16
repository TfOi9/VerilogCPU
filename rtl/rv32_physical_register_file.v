`timescale 1ns/1ps

module rv32_physical_register_file #(
    parameter PHYS_REGS = 64,
    parameter PHYS_REG_ADDR_WIDTH = 6,
    parameter BE_WIDTH = 1,
    parameter REGISTERED_WRITE = 0
) (
    input  wire                                             clk_i,
    input  wire                                             reset_i,

    input  wire [(2*BE_WIDTH*PHYS_REG_ADDR_WIDTH)-1:0]      read_addr_i,
    output wire [(2*BE_WIDTH*32)-1:0]                       read_data_o,

    input  wire [BE_WIDTH-1:0]                              write_valid_i,
    input  wire [(BE_WIDTH*PHYS_REG_ADDR_WIDTH)-1:0]        write_addr_i,
    input  wire [(BE_WIDTH*32)-1:0]                         write_data_i
);

    localparam READ_PORTS = 2 * BE_WIDTH;
    localparam [PHYS_REG_ADDR_WIDTH:0] PHYS_REGS_LIMIT =
        PHYS_REGS[PHYS_REG_ADDR_WIDTH:0];

    reg [31:0] registers [0:PHYS_REGS-1];
    /* verilator lint_off UNUSEDSIGNAL */ reg [PHYS_REGS-1:0] initialized; /* verilator lint_on UNUSEDSIGNAL */
    reg [BE_WIDTH-1:0] wb_q_valid;
    reg [(BE_WIDTH*PHYS_REG_ADDR_WIDTH)-1:0] wb_q_addr;
    reg [(BE_WIDTH*32)-1:0] wb_q_data;
    wire [BE_WIDTH-1:0] array_write_valid =
        (REGISTERED_WRITE != 0) ? wb_q_valid : write_valid_i;
    wire [(BE_WIDTH*PHYS_REG_ADDR_WIDTH)-1:0] array_write_addr =
        (REGISTERED_WRITE != 0) ? wb_q_addr : write_addr_i;
    wire [(BE_WIDTH*32)-1:0] array_write_data =
        (REGISTERED_WRITE != 0) ? wb_q_data : write_data_i;

    function integer address_width_for_count;
        input integer count;
        integer remaining;
        begin
            remaining = count - 1;
            address_width_for_count = 0;
            while (remaining > 0) begin
                address_width_for_count = address_width_for_count + 1;
                remaining = remaining >> 1;
            end
        end
    endfunction

    initial begin
        if ((BE_WIDTH != 1) && (BE_WIDTH != 2) && (BE_WIDTH != 4)) begin
            $display("ERROR rv32_physical_register_file invalid BE_WIDTH=%0d",
                BE_WIDTH);
            $finish(1);
        end
        if (PHYS_REGS < 33) begin
            $display("ERROR rv32_physical_register_file PHYS_REGS=%0d is below 33",
                PHYS_REGS);
            $finish(1);
        end
        if (PHYS_REG_ADDR_WIDTH != address_width_for_count(PHYS_REGS)) begin
            $display("ERROR rv32_physical_register_file address width=%0d expected=%0d",
                PHYS_REG_ADDR_WIDTH, address_width_for_count(PHYS_REGS));
            $finish(1);
        end
    end

    localparam READ_LEAVES = 1 << PHYS_REG_ADDR_WIDTH;
    wire [31:0] decoded_read [0:READ_PORTS-1];
    genvar read_port, read_leaf, read_node;
    generate
        for (read_port = 0; read_port < READ_PORTS; read_port = read_port + 1) begin: read_port_tree
            wire [31:0] tree [1:2*READ_LEAVES-1];
            for (read_leaf = 0; read_leaf < READ_LEAVES; read_leaf = read_leaf + 1) begin: read_word
                if (read_leaf > 0 && read_leaf < PHYS_REGS) begin: stored_word
                    localparam [PHYS_REG_ADDR_WIDTH-1:0] ADDRESS = read_leaf;
                    wire selected = initialized[read_leaf] &&
                        read_addr_i[read_port*PHYS_REG_ADDR_WIDTH +: PHYS_REG_ADDR_WIDTH] == ADDRESS;
                    assign tree[READ_LEAVES+read_leaf] = {32{selected}} & registers[read_leaf];
                end else begin: empty_word
                    assign tree[READ_LEAVES+read_leaf] = 32'd0;
                end
            end
            for (read_node = 1; read_node < READ_LEAVES; read_node = read_node + 1) begin: merge_word
                assign tree[read_node] = tree[2*read_node] | tree[2*read_node+1];
            end
            assign decoded_read[read_port] = tree[1];
        end
    endgenerate

    genvar bp_lane, bp_other;
    generate
        for (read_port = 0; read_port < READ_PORTS; read_port = read_port + 1) begin: read_bypass
            wire [PHYS_REG_ADDR_WIDTH-1:0] raddr =
                read_addr_i[read_port*PHYS_REG_ADDR_WIDTH +: PHYS_REG_ADDR_WIDTH];
            wire valid_addr = !reset_i &&
                (raddr != {PHYS_REG_ADDR_WIDTH{1'b0}}) &&
                ({1'b0, raddr} < PHYS_REGS_LIMIT);
            wire [BE_WIDTH-1:0] cur_match;
            wire [BE_WIDTH-1:0] cur_sel;
            wire [31:0] cur_tree [1:2*BE_WIDTH-1];
            wire [BE_WIDTH-1:0] prev_match;
            wire [BE_WIDTH-1:0] prev_sel;
            wire [31:0] prev_tree [1:2*BE_WIDTH-1];
            for (bp_lane = 0; bp_lane < BE_WIDTH; bp_lane = bp_lane + 1) begin: lane
                wire [BE_WIDTH-1:0] cur_higher;
                wire [BE_WIDTH-1:0] prev_higher;
                assign cur_match[bp_lane] = write_valid_i[bp_lane] &&
                    (write_addr_i[bp_lane*PHYS_REG_ADDR_WIDTH +: PHYS_REG_ADDR_WIDTH] == raddr);
                assign prev_match[bp_lane] = (REGISTERED_WRITE != 0) && wb_q_valid[bp_lane] &&
                    (wb_q_addr[bp_lane*PHYS_REG_ADDR_WIDTH +: PHYS_REG_ADDR_WIDTH] == raddr);
                for (bp_other = 0; bp_other < BE_WIDTH; bp_other = bp_other + 1) begin: prio
                    assign cur_higher[bp_other] = (bp_other > bp_lane) ? cur_match[bp_other] : 1'b0;
                    assign prev_higher[bp_other] = (bp_other > bp_lane) ? prev_match[bp_other] : 1'b0;
                end
                assign cur_sel[bp_lane] = cur_match[bp_lane] && !(|cur_higher);
                assign prev_sel[bp_lane] = prev_match[bp_lane] && !(|prev_higher);
                assign cur_tree[BE_WIDTH+bp_lane] =
                    {32{cur_sel[bp_lane]}} & write_data_i[bp_lane*32 +: 32];
                assign prev_tree[BE_WIDTH+bp_lane] =
                    {32{prev_sel[bp_lane]}} & wb_q_data[bp_lane*32 +: 32];
            end
            for (bp_lane = 1; bp_lane < BE_WIDTH; bp_lane = bp_lane + 1) begin: merge
                assign cur_tree[bp_lane] = cur_tree[2*bp_lane] | cur_tree[2*bp_lane+1];
                assign prev_tree[bp_lane] = prev_tree[2*bp_lane] | prev_tree[2*bp_lane+1];
            end
            wire cur_hit = |cur_match;
            wire prev_hit = !cur_hit && (|prev_match);
            wire arr_hit = !cur_hit && !prev_hit;
            assign read_data_o[read_port*32 +: 32] = valid_addr ?
                (({32{cur_hit}} & cur_tree[1]) |
                 ({32{prev_hit}} & prev_tree[1]) |
                 ({32{arr_hit}} & decoded_read[read_port])) : 32'd0;
        end
    endgenerate

    always @(posedge clk_i) begin
        if (reset_i || (REGISTERED_WRITE == 0)) begin
            wb_q_valid <= {BE_WIDTH{1'b0}};
            wb_q_addr <= {(BE_WIDTH*PHYS_REG_ADDR_WIDTH){1'b0}};
            wb_q_data <= {(BE_WIDTH*32){1'b0}};
        end else begin
            wb_q_valid <= write_valid_i;
            wb_q_addr <= write_addr_i;
            wb_q_data <= write_data_i;
        end
    end

    genvar write_word, write_lane, write_other;
    generate
        for (write_word = 0; write_word < PHYS_REGS; write_word = write_word + 1) begin: write_word_decode
            if (write_word == 0) begin: zero_word
                always @(posedge clk_i) begin
                    initialized[write_word] <= 1'b0;
                    registers[write_word] <= 32'd0;
                end
            end else begin: stored_word
                wire [BE_WIDTH-1:0] match;
                wire [BE_WIDTH-1:0] selected;
                wire [31:0] data_tree [1:2*BE_WIDTH-1];
                for (write_lane = 0; write_lane < BE_WIDTH; write_lane = write_lane + 1) begin: lane
                    localparam [PHYS_REG_ADDR_WIDTH-1:0] ADDRESS = write_word;
                    wire [BE_WIDTH-1:0] higher_match;
                    assign match[write_lane] = array_write_valid[write_lane] &&
                        array_write_addr[write_lane*PHYS_REG_ADDR_WIDTH +: PHYS_REG_ADDR_WIDTH] == ADDRESS;
                    for (write_other = 0; write_other < BE_WIDTH; write_other = write_other + 1) begin: priority_mask
                        assign higher_match[write_other] = write_other > write_lane ? match[write_other] : 1'b0;
                    end
                    assign selected[write_lane] = match[write_lane] && !(|higher_match);
                    assign data_tree[BE_WIDTH+write_lane] =
                        {32{selected[write_lane]}} & array_write_data[write_lane*32 +: 32];
                end
                for (write_lane = 1; write_lane < BE_WIDTH; write_lane = write_lane + 1) begin: merge_data
                    assign data_tree[write_lane] = data_tree[2*write_lane] | data_tree[2*write_lane+1];
                end
                always @(posedge clk_i) begin
                    if (reset_i)
                        initialized[write_word] <= 1'b0;
                    else if (|match) begin
                        initialized[write_word] <= 1'b1;
                        registers[write_word] <= data_tree[1];
                    end
                end
            end
        end
    endgenerate

endmodule
