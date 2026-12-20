`timescale 1ns/1ps
module hdmi_status_cdc(
 input wire pixel_clk,axis_clk,
 input wire [31:0] underflow_pixel,errors_pixel,
 input wire locked_pixel,
 output wire [31:0] underflow_axis,status_axis
);
 wire [31:0] errors_axis;
 wire locked_axis;
 xpm_cdc_gray #(.DEST_SYNC_FF(3),.REG_OUTPUT(1),.WIDTH(32)) uf(
  .src_clk(pixel_clk),.src_in_bin(underflow_pixel),.dest_clk(axis_clk),.dest_out_bin(underflow_axis));
 xpm_cdc_gray #(.DEST_SYNC_FF(3),.REG_OUTPUT(1),.WIDTH(32)) er(
  .src_clk(pixel_clk),.src_in_bin(errors_pixel),.dest_clk(axis_clk),.dest_out_bin(errors_axis));
 xpm_cdc_single #(.DEST_SYNC_FF(3),.SRC_INPUT_REG(1)) lk(
  .src_clk(pixel_clk),.src_in(locked_pixel),.dest_clk(axis_clk),.dest_out(locked_axis));
 assign status_axis={locked_axis,errors_axis[30:0]};
endmodule
