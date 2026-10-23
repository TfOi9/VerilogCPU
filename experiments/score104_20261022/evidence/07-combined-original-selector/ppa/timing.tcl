if {[catch {
set report_dir "/private/tmp/verilogcpu-score104-20261022/07-combined-original-selector/ppa/opt"
set clock_port "clock"
set clock_period 2
read_liberty "/Users/zhaoruicheng/Downloads/VerilogCPU/.deps/asap7/lib/asap7sc7p5t_AO_RVT_TT_nldm_211120.lib"
read_liberty "/Users/zhaoruicheng/Downloads/VerilogCPU/.deps/asap7/lib/asap7sc7p5t_INVBUF_RVT_TT_nldm_220122.lib"
read_liberty "/Users/zhaoruicheng/Downloads/VerilogCPU/.deps/asap7/lib/asap7sc7p5t_OA_RVT_TT_nldm_211120.lib"
read_liberty "/Users/zhaoruicheng/Downloads/VerilogCPU/.deps/asap7/lib/asap7sc7p5t_SEQ_RVT_TT_nldm_220123.lib"
read_liberty "/Users/zhaoruicheng/Downloads/VerilogCPU/.deps/asap7/lib/asap7sc7p5t_SIMPLE_RVT_TT_nldm_211120.lib"
read_liberty "/private/tmp/verilogcpu-score104-20261022/07-combined-original-selector/ppa/opt/ram/fakeram_asap7_128x128.lib"
read_liberty "/private/tmp/verilogcpu-score104-20261022/07-combined-original-selector/ppa/opt/ram/fakeram_asap7_128x15.lib"
read_liberty "/private/tmp/verilogcpu-score104-20261022/07-combined-original-selector/ppa/opt/ram/fakeram_asap7_64x128.lib"
read_liberty "/private/tmp/verilogcpu-score104-20261022/07-combined-original-selector/ppa/opt/ram/fakeram_asap7_64x22.lib"
set_cmd_units -time ns -capacitance fF
read_verilog "/private/tmp/verilogcpu-score104-20261022/07-combined-original-selector/ppa/opt/mapped.v"
link_design student_top
source "/private/tmp/verilogcpu-score104-20261022/07-combined-original-selector/framework/scripts/timing.tcl"
} message]} {
  puts stderr "Timing analysis failed: $message"
  exit 1
}
exit 0
