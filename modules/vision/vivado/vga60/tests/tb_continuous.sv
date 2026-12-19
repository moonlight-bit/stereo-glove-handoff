`timescale 1ns/1ps
module tb_native;
 // Add +define+PCLK120 to model profile 5, keeping the older test usable.
`ifdef PCLK120
 localparam realtime LOW_NS=4.167,HIGH_NS=4.166;
 localparam integer HBLANK=2*1776-1280,VBLANK=2*1776*(526-480);
 localparam integer PAUSE_CYCLES=35000;
`else
 localparam realtime LOW_NS=6,HIGH_NS=6;
 localparam integer HBLANK=595,VBLANK=487500;
 localparam integer PAUSE_CYCLES=70000;
`endif
 reg clk=0,axis=0,p1=0,p2=0,rst=0;
 always #10 clk=~clk;
 always #5 axis=~axis;
 reg v1=1,v2=1,h1=0,h2=0;
 reg [7:0] d1=0,d2=0;
 wire [15:0] data;
 wire valid,last,user;
 wire [31:0] diagnostic,frames;
 reg ready=0,started=0,paused_once=0;
 integer pause_until_cycle=0;
 integer cycles=0,received=0,expected,row,x,eye;
 stereo_camera_axis dut(.sensor_config(8'b0),.clk_50m(clk),.axis_clk(axis),.axis_resetn(rst),
  .camera1_vsync(v1),.camera1_href(h1),.camera1_pclk(p1),.camera1_data(d1),
  .camera2_vsync(v2),.camera2_href(h2),.camera2_pclk(p2),.camera2_data(d2),
  .m_axis_tdata(data),.m_axis_tvalid(valid),.m_axis_tlast(last),.m_axis_tuser(user),
  .m_axis_tready(ready),.overflow_count(diagnostic),.source_frame_count(frames));
 task automatic sensor(input integer which);
  integer y,b,value,frame,w;
  begin
   #240;
   // Only B has startup clocks: A drops row zero while its FIFO leaves reset.
   if(which==1)for(w=0;w<32;w=w+1)begin #LOW_NS;p2=1;#HIGH_NS;p2=0;end
   if(which==0)v1=0;else v2=0;
   #240;
   for(frame=0;frame<5;frame=frame+1)begin
    for(y=0;y<480;y=y+1)begin
     for(b=0;b<1280;b=b+1)begin
      value=(which==0?4096:32768)+y*640+(b/2);
      if(which==0)begin h1=1;d1=b%2==0?value[7:0]:value[15:8];end
      else begin h2=1;d2=b%2==0?value[7:0]:value[15:8];end
      #LOW_NS;if(which==0)p1=1;else p2=1;
      #HIGH_NS;if(which==0)p1=0;else p2=0;
     end
     if(which==0)h1=0;else h2=0;
     // Clock continues even when HREF is low.
     repeat(HBLANK) begin #LOW_NS;if(which==0)p1=1;else p2=1; #HIGH_NS;if(which==0)p1=0;else p2=0;end
    end
    if(frame<4)begin
     if(which==0)v1=1;else v2=1;
     for(w=0;w<VBLANK;w=w+1)begin
      if(w==8000)begin if(which==0)v1=0;else v2=0;end
      #LOW_NS;if(which==0)p1=1;else p2=1;
      #HIGH_NS;if(which==0)p1=0;else p2=0;
     end
`ifndef PCLK120
     #240;
`endif
    end
   end
  end
 endtask
 always @(posedge axis)begin
  cycles<=cycles+1;ready<=rst && cycles>=pause_until_cycle && cycles%200<190;
  if(started && !paused_once && received>12800)begin
   paused_once=1;pause_until_cycle=cycles+PAUSE_CYCLES;
  end
  if(valid && ready)begin
   if(user)started=1;
   if(started)begin
    row=(received/1280)%480;x=received%1280;eye=x>=640;
    expected=(eye==0?4096:32768)+row*640+(x%640);
    if(data!==expected[15:0])$fatal(1,"Pixel mismatch n=%0d got=%h expected=%h",received,data,expected[15:0]);
    if(last!==(x==1279))$fatal(1,"TLAST mismatch n=%0d",received);
    if(user!==(received%(480*1280)==0))$fatal(1,"TUSER mismatch n=%0d",received);
    received=received+1;
   end
  end
 end
 initial begin
  #1000;rst=1;
  fork sensor(0);begin #90000;sensor(1);end join_none
  wait(received==2*480*1280);#100;
  if(frames[15:0]!=2 || diagnostic[29:28]!=0)$fatal(1,"Frame/overflow mismatch %h %h",frames,diagnostic);
  $display("NATIVE60_CONTINUOUS_PCLK_PASS pixels=%0d, 2 full frames, startup row mismatch, skew, backpressure",received);
  $finish;
 end
 initial begin // Four reset clocks can invalidate the initial partial frame. Allow one extra VSYNC.
#80000000;$fatal(1,"Timeout pixels=%0d frames=%h",received,frames);end
endmodule
module pll(input resetn,input clk_in1,output clk_out1,output clk_out2,output clk_out3,output locked);
 assign clk_out1=clk_in1;assign clk_out2=clk_in1;assign clk_out3=clk_in1;assign locked=resetn;
endmodule
module camera_init #(
 parameter CAMERA_TYPE="ov5640",IMAGE_TYPE=0,IMAGE_WIDTH=640,IMAGE_HEIGHT=480,IMAGE_FLIP_EN=0,IMAGE_MIRROR_EN=0
)(input [4:0] profile,input Clk,input Rst_n,output Init_Done,output Final_Wake_Ready,input Final_Wake_Release,
 output camera_rst_n,output camera_pwdn,output i2c_sclk,inout i2c_sdat);
 assign Init_Done=Rst_n;assign Final_Wake_Ready=1;
 assign camera_rst_n=Rst_n;assign camera_pwdn=0;assign i2c_sclk=1;assign i2c_sdat=1'bz;
endmodule
