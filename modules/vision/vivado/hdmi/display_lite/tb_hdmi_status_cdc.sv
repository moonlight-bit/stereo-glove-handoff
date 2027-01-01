`timescale 1ns/1ps
module tb_hdmi_status_cdc;
 reg pixel_clk=0,axis_clk=0;
 always #6.734 pixel_clk=~pixel_clk;
 always #5 axis_clk=~axis_clk;
 reg [31:0] underflow_pixel=0,errors_pixel=0;
 reg locked_pixel=0;
 wire [31:0] underflow_axis,status_axis;
 hdmi_status_cdc dut(.*);
 initial begin
  repeat(30)@(negedge pixel_clk);
  locked_pixel=1;
  repeat(257)begin
   @(negedge pixel_clk);underflow_pixel=underflow_pixel+1;
   if(underflow_pixel%3==0)errors_pixel=errors_pixel+1;
  end
  repeat(30)@(negedge axis_clk);
  if(underflow_axis!==257 || status_axis!==32'h80000055)$fatal(1,"CDC mismatch uf=%d status=%h",underflow_axis,status_axis);
  locked_pixel=0;
  repeat(30)@(negedge axis_clk);
  if(status_axis!==85)$fatal(1,"lock CDC did not fall");
  $display("HDMI STATUS CDC PASS");$finish;
 end
 initial begin #100000;$fatal(1,"timeout");end
endmodule
