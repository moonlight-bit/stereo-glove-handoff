# Source in an open, isolated copy of the compact V2 BD. Never source on a live project.
set display_here [file normalize [file dirname [info script]]]
set display_root [file normalize [file join $display_here .. .. ..]]
if {[llength [get_bd_cells -quiet marker_display]] || [llength [get_bd_cells -quiet display_vdma]]} {error "Display already present; do not connect two producers"}
set old_ctrl_count [get_property CONFIG.NUM_MI [get_bd_cells ctrl_ic]]
set old_mem_count [get_property CONFIG.NUM_SI [get_bd_cells mem_ic]]
if {$old_ctrl_count!=6 || $old_mem_count!=3} {error "Expected compact V2 control/memory topology"}
set_property CONFIG.NUM_MI 10 [get_bd_cells ctrl_ic]
set_property CONFIG.NUM_SI 6 [get_bd_cells mem_ic]
add_files -norecurse [file join $display_here hdmi_720p_lite.v]
update_compile_order -fileset sources_1
create_bd_cell -type ip -vlnv xilinx.com:hls:marker_display_lite:1.0 marker_display
create_bd_cell -type module -reference hdmi_720p_lite hdmi_lite
create_bd_cell -type ip -vlnv xilinx.com:ip:axi_vdma:* display_vdma
set_property -dict [list CONFIG.c_include_sg 0 CONFIG.c_num_fstores 4 CONFIG.c_include_mm2s 1 CONFIG.c_include_s2mm 1 CONFIG.c_include_s2mm_dre 0 CONFIG.c_include_s2mm_sf 1 CONFIG.c_m_axi_s2mm_data_width 64 CONFIG.c_s_axis_s2mm_tdata_width 16 CONFIG.c_s2mm_linebuffer_depth 1024 CONFIG.c_s2mm_max_burst_length 16 CONFIG.c_use_s2mm_fsync 2 CONFIG.c_include_mm2s_dre 0 CONFIG.c_m_axi_mm2s_data_width 64 CONFIG.c_m_axis_mm2s_tdata_width 16 CONFIG.c_mm2s_linebuffer_depth 1024 CONFIG.c_mm2s_max_burst_length 16 CONFIG.c_include_mm2s_sf 1 CONFIG.c_mm2s_sof_enable 1 CONFIG.c_use_mm2s_fsync 0] [get_bd_cells display_vdma]
create_bd_cell -type ip -vlnv xilinx.com:ip:clk_wiz:* display_clock
set_property -dict [list CONFIG.PRIM_SOURCE No_buffer CONFIG.PRIM_IN_FREQ 100.000 CONFIG.CLKOUT1_REQUESTED_OUT_FREQ 74.250 CONFIG.USE_RESET true CONFIG.RESET_TYPE ACTIVE_LOW CONFIG.USE_LOCKED true] [get_bd_cells display_clock]
foreach {a b} {
 ctrl_ic/M06_AXI display_vdma/S_AXI_LITE
 ctrl_ic/M07_AXI marker_display/s_axi_control
 display_vdma/M_AXI_MM2S mem_ic/S03_AXI
 display_vdma/M_AXIS_MM2S hdmi_lite/S_AXIS
 marker_display/output_r display_vdma/S_AXIS_S2MM
} {connect_bd_intf_net [get_bd_intf_pins $a] [get_bd_intf_pins $b]}
foreach pin {ctrl_ic/M06_ACLK ctrl_ic/M07_ACLK mem_ic/S03_ACLK display_vdma/s_axi_lite_aclk display_vdma/m_axi_mm2s_aclk display_vdma/m_axis_mm2s_aclk marker_display/ap_clk hdmi_lite/axis_clk display_clock/clk_in1} {connect_bd_net [get_bd_pins ps7/FCLK_CLK0] [get_bd_pins $pin]}
foreach pin {ctrl_ic/M06_ARESETN ctrl_ic/M07_ARESETN mem_ic/S03_ARESETN display_vdma/axi_resetn marker_display/ap_rst_n display_clock/resetn} {connect_bd_net [get_bd_pins rst_100m/peripheral_aresetn] [get_bd_pins $pin]}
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
assign_bd_address -offset 0x43010000 -range 0x10000 -target_address_space [get_bd_addr_spaces ps7/Data] [get_bd_addr_segs display_vdma/S_AXI_LITE/Reg] -force
assign_bd_address -offset 0x43c30000 -range 0x10000 -target_address_space [get_bd_addr_spaces ps7/Data] [get_bd_addr_segs marker_display/s_axi_control/Reg] -force

add_files -norecurse [file join $display_here .. rtl vga_pad.v]
update_compile_order -fileset sources_1
create_bd_cell -type module -reference vga_pad vga_pad
connect_bd_net [get_bd_pins ps7/FCLK_CLK0] [get_bd_pins vga_pad/clk]
connect_bd_net [get_bd_pins rst_100m/peripheral_aresetn] [get_bd_pins vga_pad/resetn]
create_bd_cell -type ip -vlnv xilinx.com:ip:axi_vdma:* render_reader
set_property -dict [list CONFIG.c_include_sg 0 CONFIG.c_num_fstores 1 CONFIG.c_include_mm2s 1 CONFIG.c_include_s2mm 0 CONFIG.c_include_mm2s_dre 0 CONFIG.c_m_axi_mm2s_data_width 64 CONFIG.c_m_axis_mm2s_tdata_width 16 CONFIG.c_mm2s_linebuffer_depth 1024 CONFIG.c_mm2s_max_burst_length 16 CONFIG.c_include_mm2s_sf 1 CONFIG.c_mm2s_sof_enable 1 CONFIG.c_use_mm2s_fsync 0] [get_bd_cells render_reader]
create_bd_cell -type ip -vlnv xilinx.com:ip:axi_gpio:* display_status
set_property -dict [list CONFIG.C_ALL_INPUTS 1 CONFIG.C_GPIO_WIDTH 32 CONFIG.C_IS_DUAL 1 CONFIG.C_ALL_INPUTS_2 1 CONFIG.C_GPIO2_WIDTH 32] [get_bd_cells display_status]
add_files -norecurse [file join $display_here hdmi_status_cdc.v]
update_compile_order -fileset sources_1
create_bd_cell -type module -reference hdmi_status_cdc display_cdc
foreach {a b} {
 ctrl_ic/M08_AXI render_reader/S_AXI_LITE
 ctrl_ic/M09_AXI display_status/S_AXI
 render_reader/M_AXI_MM2S mem_ic/S05_AXI
 display_vdma/M_AXI_S2MM mem_ic/S04_AXI
 render_reader/M_AXIS_MM2S vga_pad/S_AXIS
 vga_pad/M_AXIS marker_display/input_r
} {connect_bd_intf_net [get_bd_intf_pins $a] [get_bd_intf_pins $b]}
foreach pin {ctrl_ic/M08_ACLK ctrl_ic/M09_ACLK mem_ic/S04_ACLK mem_ic/S05_ACLK render_reader/s_axi_lite_aclk render_reader/m_axi_mm2s_aclk render_reader/m_axis_mm2s_aclk display_vdma/m_axi_s2mm_aclk display_vdma/s_axis_s2mm_aclk display_status/s_axi_aclk display_cdc/axis_clk} {connect_bd_net [get_bd_pins ps7/FCLK_CLK0] [get_bd_pins $pin]}
foreach pin {ctrl_ic/M08_ARESETN ctrl_ic/M09_ARESETN mem_ic/S04_ARESETN mem_ic/S05_ARESETN render_reader/axi_resetn display_status/s_axi_aresetn} {connect_bd_net [get_bd_pins rst_100m/peripheral_aresetn] [get_bd_pins $pin]}
connect_bd_net [get_bd_pins display_clock/clk_out1] [get_bd_pins display_cdc/pixel_clk]
foreach {a b} {underflow_count underflow_pixel format_error_count errors_pixel video_locked locked_pixel} {connect_bd_net [get_bd_pins hdmi_lite/$a] [get_bd_pins display_cdc/$b]}
connect_bd_net [get_bd_pins display_cdc/underflow_axis] [get_bd_pins display_status/gpio_io_i]
connect_bd_net [get_bd_pins display_cdc/status_axis] [get_bd_pins display_status/gpio2_io_i]
assign_bd_address
assign_bd_address -offset 0x43020000 -range 0x10000 -target_address_space [get_bd_addr_spaces ps7/Data] [get_bd_addr_segs render_reader/S_AXI_LITE/Reg] -force
assign_bd_address -offset 0x41210000 -range 0x10000 -target_address_space [get_bd_addr_spaces ps7/Data] [get_bd_addr_segs display_status/S_AXI/Reg] -force
