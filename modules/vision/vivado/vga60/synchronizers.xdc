# Only first stages of two-flop, single-bit level synchronizers are asynchronous.
set_false_path -to [get_pins -hier -regexp {.*(full[12]_sync|init_sync)_reg\[0\]/D}]
set_false_path -to [get_pins -hier -regexp {.*(stats_meta|option_meta)_reg\[[0-9]+\]/D}]
set_false_path -to [get_pins -hier -regexp {.*reset_pipe_reg\[[0-3]\]/CLR}]
