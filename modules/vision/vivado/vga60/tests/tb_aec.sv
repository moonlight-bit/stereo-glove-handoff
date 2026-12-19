`timescale 1ns/1ps
// Check transactions accepted by the two real I2C controllers. A pulldown
// models an always-acknowledging sensor while the controller releases SDA.
module tb_aec;
  reg clk=0, rst_n=0, go=0;
  reg [4:0] profile;
  wire ready1,ready2,done1,done2;
  tri0 sda1,sda2;
  always #10 clk=~clk;
  camera_init #(.IMAGE_FLIP_EN(1)) eye1 (
    .Clk(clk),.Rst_n(rst_n),.profile(profile),.Init_Done(done1),
    .Final_Wake_Ready(ready1),.Final_Wake_Release(go),.i2c_sdat(sda1));
  camera_init #(.IMAGE_FLIP_EN(1)) eye2 (
    .Clk(clk),.Rst_n(rst_n),.profile(profile),.Init_Done(done2),
    .Final_Wake_Ready(ready2),.Final_Wake_Release(go),.i2c_sdat(sda2));

  reg [7:0] regs [0:65535];
  integer count;
  always @(posedge clk) if (rst_n) begin
    if (eye1.wrreg_req !== eye2.wrreg_req) $fatal(1,"write skew");
    if (eye1.wrreg_req) begin
      if ({eye1.addr,eye1.wrdata} !== {eye2.addr,eye2.wrdata})
        $fatal(1,"different exposure tables");
      if (eye1.addr==16'h3008 && eye1.wrdata==8'h02 && (!go || count!=254))
        $fatal(1,"early wake");
      if (eye1.addr==16'h3503 && eye1.wrdata!==8'h00)
        $fatal(1,"manual exposure or gain selected");
      regs[eye1.addr] = eye1.wrdata;
      count = count+1;
    end
  end
  task automatic check_mode(input [4:0] mode,input [15:0] hts,input [15:0] vts);
    integer i;
    begin
      @(negedge clk); rst_n=0; go=0; count=0; profile=mode;
      for (i=0;i<65536;i=i+1) regs[i]='x;
      repeat(5) @(negedge clk);
      rst_n=1;
      wait (ready1 && ready2);
      repeat(16) @(negedge clk);
      if (count!=254 || regs[16'h3008]!==8'h42 || regs[16'h3503]!==8'h00)
        $fatal(1,"AEC not enabled before shared wake");
      go=1;
      wait (done1 && done2);
      if (count!=255 || regs[16'h3008]!==8'h02) $fatal(1,"wake failed");
      if ({regs[16'h3808],regs[16'h3809],regs[16'h380a],regs[16'h380b]}!=={16'd640,16'd480})
        $fatal(1,"wrong size");
      if ({regs[16'h3035],regs[16'h3036]}!==16'h114b ||
          {regs[16'h380c],regs[16'h380d],regs[16'h380e],regs[16'h380f]}!=={hts,vts})
        $fatal(1,"incorrect PLL/HTS/VTS");
      if ({regs[16'h3a02],regs[16'h3a03]}!==(vts-16'd4) ||
          {regs[16'h3a14],regs[16'h3a15]}!==(vts-16'd4))
        $fatal(1,"wrong AEC ceiling");
      if (regs[16'h4740] !== (mode[3] ? 8'h20 : 8'h00))
        $fatal(1,"wrong PCLK polarity or HREF/VSYNC bits");
      $display("PASS profile=%0d writes=%0d AEC/AGC on HTS=%0d VTS=%0d ceiling=%0d 4740=%02h",mode,count,hts,vts,vts-4,regs[16'h4740]);
    end
  endtask
  initial begin
    check_mode(5,1776,526);
    check_mode(3,1800,556);
    check_mode(13,1776,526);
    check_mode(11,1800,556);
    $display("AEC_TEST_DONE");
    $finish;
  end
  initial #300000000 $fatal(1,"timeout");
endmodule
