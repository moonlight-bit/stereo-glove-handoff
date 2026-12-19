# Profiles 5 and 3 both use 120 MHz PCLK. 0x4740[5]=0 means the sensor
# updates on the rising edge. The BUFG clock reaches the IOB later than
# the direct input. Check the SAME edge, with hold against the next byte.
# +/-0.6 ns is a design budget for external skew, not a measurement.
# Diagnostic reversed polarity and other PLL profiles are outside this model.
create_clock -period 8.333 -name dvp1 [get_ports camera1_pclk]
create_clock -period 8.333 -name dvp2 [get_ports camera2_pclk]
set_input_delay -clock dvp1 -min -0.600 [get_ports {camera1_data[*] camera1_href}]
set_input_delay -clock dvp1 -max  0.600 [get_ports {camera1_data[*] camera1_href}]
set_input_delay -clock dvp2 -min -0.600 [get_ports {camera2_data[*] camera2_href}]
set_input_delay -clock dvp2 -max  0.600 [get_ports {camera2_data[*] camera2_href}]
set_multicycle_path 0 -setup -from [get_ports {camera1_data[*] camera1_href}] -to [get_clocks dvp1]
set_multicycle_path 0 -setup -from [get_ports {camera2_data[*] camera2_href}] -to [get_clocks dvp2]
