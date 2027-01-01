# Source in an open, isolated copy of the compact V2 BD. Never source on a live project.
set display_here [file normalize [file join [file dirname [info script]] .. display_lite]]
set display_root [file normalize [file join $display_here .. .. ..]]
if {[llength [get_bd_cells -quiet marker_display]] || [llength [get_bd_cells -quiet display_vdma]]} {error "Display already present; do not connect two producers"}
set old_ctrl_count [get_property CONFIG.NUM_MI [get_bd_cells ctrl_ic]]
set old_mem_count [get_property CONFIG.NUM_SI [get_bd_cells mem_ic]]
if {$old_ctrl_count!=6 || $old_mem_count!=3} {error "Expected compact V2 control/memory topology"}
set_property CONFIG.NUM_MI 7 [get_bd_cells ctrl_ic]
set_property CONFIG.NUM_SI 4 [get_bd_cells mem_ic]
add_files -norecurse [file join $display_here hdmi_720p_lite.v]
update_compile_order -fileset sources_1
create_bd_cell -type ip -vlnv xilinx.com:hls:marker_display_zero_copy:1.0 marker_display
create_bd_cell -type module -reference hdmi_720p_lite hdmi_lite
create_bd_cell -type ip -vlnv xilinx.com:ip:clk_wiz:* display_clock
set_property -dict [list CONFIG.PRIM_SOURCE No_buffer CONFIG.PRIM_IN_FREQ 100.000 CONFIG.CLKOUT1_REQUESTED_OUT_FREQ 74.250 CONFIG.USE_RESET true CONFIG.RESET_TYPE ACTIVE_LOW CONFIG.USE_LOCKED true] [get_bd_cells display_clock]
foreach {a b} {
 ctrl_ic/M06_AXI marker_display/s_axi_control
 marker_display/m_axi_memory mem_ic/S03_AXI
 marker_display/output_r hdmi_lite/S_AXIS
} {connect_bd_intf_net [get_bd_intf_pins $a] [get_bd_intf_pins $b]}
foreach pin {ctrl_ic/M06_ACLK mem_ic/S03_ACLK marker_display/ap_clk hdmi_lite/axis_clk display_clock/clk_in1} {connect_bd_net [get_bd_pins ps7/FCLK_CLK0] [get_bd_pins $pin]}
foreach pin {ctrl_ic/M06_ARESETN mem_ic/S03_ARESETN marker_display/ap_rst_n display_clock/resetn} {connect_bd_net [get_bd_pins rst_100m/peripheral_aresetn] [get_bd_pins $pin]}
create_bd_cell -type ip -vlnv xilinx.com:ip:proc_sys_reset:* display_reset
connect_bd_net [get_bd_pins ps7/FCLK_CLK0] [get_bd_pins display_reset/slowest_sync_clk]
connect_bd_net [get_bd_pins rst_100m/peripheral_aresetn] [get_bd_pins display_reset/ext_reset_in]
connect_bd_net [get_bd_pins display_clock/locked] [get_bd_pins display_reset/dcm_locked]
connect_bd_net [get_bd_pins display_reset/peripheral_aresetn] [get_bd_pins hdmi_lite/axis_resetn]
connect_bd_net [get_bd_pins display_clock/clk_out1] [get_bd_pins hdmi_lite/pixel_clk]
foreach {pin name} {data lcd_0_data lcd_de lcd_0_de lcd_hs lcd_0_hs lcd_vs lcd_0_vs lcd_pclk lcd_0_pclk lcd_bl lcd_0_bl} {
 make_bd_pins_external [get_bd_pins hdmi_lite/$pin]
 set_property name $name [get_bd_ports ${pin}_0]
}
# Keep the existing PS-controlled SIL9022A configuration path on EMIO I2C1.
set_property -dict [list CONFIG.PCW_I2C1_PERIPHERAL_ENABLE 1 CONFIG.PCW_I2C1_I2C1_IO EMIO] [get_bd_cells ps7]
make_bd_intf_pins_external [get_bd_intf_pins ps7/IIC_1]
add_files -fileset constrs_1 -norecurse [file join $display_here .. .. constraints hdmi.xdc]
assign_bd_address
assign_bd_address -offset 0x43c30000 -range 0x10000 -target_address_space [get_bd_addr_spaces ps7/Data] [get_bd_addr_segs marker_display/s_axi_control/Reg] -force
