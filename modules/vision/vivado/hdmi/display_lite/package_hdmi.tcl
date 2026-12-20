set here [file normalize [file dirname [info script]]]
set root [file join $here .. build]
set out [file join $root display_lite]
create_project -in_memory -part xc7z015clg485-2
add_files -norecurse [file join $here hdmi_720p_lite.v]
set_property top hdmi_720p_lite [current_fileset]
set_property XPM_LIBRARIES {XPM_CDC XPM_MEMORY XPM_FIFO} [current_project]
update_compile_order -fileset sources_1
ipx::package_project -root_dir [file join $out hdmi_ip] -vendor visionstudio.org -library display -taxonomy /Video -import_files -set_current true
set core [ipx::current_core]
set_property name hdmi_720p_lite $core
set_property display_name {Fixed 720p RGB565 HDMI output} $core
set_property description {RGB565 AXIS 100MHz to fixed 1280x720p60 parallel SIL9022A output at 74.25MHz; asynchronous FIFO and frame resync} $core
set_property supported_families {zynq Production} $core
ipx::create_xgui_files $core
ipx::update_checksums $core
ipx::check_integrity $core
ipx::save_core $core
ipx::archive_core [file join $out hdmi_720p_lite.zip] $core
puts HDMI_LITE_IP_PACKAGE_PASS
exit
