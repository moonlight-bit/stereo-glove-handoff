# Run in Vivado with the implemented design open. The external delay is
# an assumed budget. This checks the clock model, fanout and routed slacks.
foreach eye {1 2} {
    set clk [get_clocks dvp$eye]
    if {[llength $clk] != 1 || abs([get_property PERIOD $clk] - 8.333) > 0.001} {
        error "Expected a 120 MHz PCLK for camera $eye"
    }
    set ports [concat [get_ports [format {camera%d_data[*]} $eye]] [get_ports camera${eye}_href]]
    if {[llength $ports] != 9} {error "Missing input on camera $eye"}
    foreach port $ports {
        set dst [all_fanout -flat -from $port -endpoints_only]
        if {[llength $dst] != 1} {error "Split or missing sampling path $port -> $dst"}
        set cell [get_cells -of_objects $dst]
        set loc [get_property LOC $cell]
        if {![string match ILOGIC* $loc]} {error "Non-IOB sampling $port $loc"}
        foreach kind {max min} {
            set p [get_timing_paths -from $port -to $dst -delay_type $kind -max_paths 1]
            if {[llength $p] != 1} {error "Unconstrained input $port"}
            set slack [get_property SLACK $p]
            puts "IO_TIMING $eye $port $loc $kind $slack"
            if {$slack < 0} {error "Input timing failed $port $kind"}
        }
    }
    foreach kind {max min} {
        report_timing -from $ports -delay_type $kind -max_paths 9 -nworst 1 -path_type full_clock_expanded -file pclk${eye}_${kind}.rpt
    }
}
puts PCLK_INPUTS_PASS
