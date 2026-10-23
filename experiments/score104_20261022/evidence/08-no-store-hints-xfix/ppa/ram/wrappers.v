// Generated SRAM wrappers; do not edit.
module sram_fakeram_64x22_m22 (
    input clk, en, we,
    input [0:0] wmask,
    input [5:0] addr,
    input [21:0] wdata,
    output [21:0] rdata);
    fakeram_asap7_64x22 lane_0 (
        .clk(clk), .ce_in(en & (~we | wmask[0])), .we_in(we),
        .addr_in(addr), .wd_in(wdata[21:0]), .rd_out(rdata[21:0]));
endmodule

module sram_fakeram_64x128_m128 (
    input clk, en, we,
    input [0:0] wmask,
    input [5:0] addr,
    input [127:0] wdata,
    output [127:0] rdata);
    fakeram_asap7_64x128 lane_0 (
        .clk(clk), .ce_in(en & (~we | wmask[0])), .we_in(we),
        .addr_in(addr), .wd_in(wdata[127:0]), .rd_out(rdata[127:0]));
endmodule

module sram_fakeram_128x15_m15 (
    input clk, en, we,
    input [0:0] wmask,
    input [6:0] addr,
    input [14:0] wdata,
    output [14:0] rdata);
    fakeram_asap7_128x15 lane_0 (
        .clk(clk), .ce_in(en & (~we | wmask[0])), .we_in(we),
        .addr_in(addr), .wd_in(wdata[14:0]), .rd_out(rdata[14:0]));
endmodule

module sram_fakeram_128x128_m128 (
    input clk, en, we,
    input [0:0] wmask,
    input [6:0] addr,
    input [127:0] wdata,
    output [127:0] rdata);
    fakeram_asap7_128x128 lane_0 (
        .clk(clk), .ce_in(en & (~we | wmask[0])), .we_in(we),
        .addr_in(addr), .wd_in(wdata[127:0]), .rd_out(rdata[127:0]));
endmodule
