set here [file normalize [file dirname [info script]]]
set root [file join $here .. build]
set out [file join $root display_lite]
file mkdir $out
open_project [file join $out project]
set_top marker_display_lite
add_files [file join $here marker_display_lite.cpp] -cflags "-std=c++17"
add_files -tb [file join $here test_display.cpp] -cflags "-std=c++17"
open_solution solution1 -flow_target vivado
set_part xc7z015clg485-2
create_clock -period 10 -name default
csim_design
set implementation [file join $out project solution1 impl]
if {[file exists $implementation]} {file rename $implementation ${implementation}_cache_[clock seconds]}
csynth_design
export_design -format ip_catalog -rtl verilog -output [file join $out marker_display_lite.zip]
exit
