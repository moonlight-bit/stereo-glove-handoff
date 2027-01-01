set_param general.maxThreads 4
read_verilog rps_mask.v
synth_design -top rps_mask -part xc7z015clg485-2 -mode out_of_context
create_clock -period 10.000 [get_ports clk]
opt_design
place_design
route_design
report_utilization -file rps_utilization.rpt
report_timing_summary -file rps_timing.rpt
report_route_status -file rps_route.rpt
puts "RPS_OOC_DONE"
