set here [file normalize [file dirname [info script]]]
set root [file join $here .. build]
open_project [file join $root display_lite rtl_one]
set_top marker_display_lite
add_files [file join $here marker_display_lite.cpp] -cflags "-std=c++17"
add_files -tb [file join $here reference_display.cpp] -cflags "-std=c++17"
add_files -tb [file join $here test_cosim.cpp] -cflags "-std=c++17"
open_solution solution1 -flow_target vivado
set_part xc7z015clg485-2
create_clock -period 10
csynth_design
cosim_design -rtl verilog -trace_level none
exit
