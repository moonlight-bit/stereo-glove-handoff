`timescale 1ns/1ps
module tb_hdmi_720p_lite;
 reg axis_clk=0,pixel_clk=0,axis_resetn=0;
 always #5 axis_clk=~axis_clk;
 always #6.734 pixel_clk=~pixel_clk;
 reg [15:0] s_tdata=0;reg s_tvalid=0,s_tuser=0,s_tlast=0;
 wire s_tready;wire [15:0] data;wire lcd_de,lcd_hs,lcd_vs,lcd_bl,lcd_pclk,frame_pulse,video_locked;
 wire [31:0] underflow_count,format_error_count;
 hdmi_720p_lite dut(.axis_clk(axis_clk),.pixel_clk(pixel_clk),.axis_resetn(axis_resetn),
  .s_tdata(s_tdata),.s_tvalid(s_tvalid),.s_tready(s_tready),.s_tuser(s_tuser),.s_tlast(s_tlast),.s_tkeep(2'b11),.s_tstrb(2'b11),
  .data(data),.lcd_de(lcd_de),.lcd_hs(lcd_hs),.lcd_vs(lcd_vs),.lcd_bl(lcd_bl),.lcd_pclk(lcd_pclk),.frame_pulse(frame_pulse),
  .underflow_count(underflow_count),.format_error_count(format_error_count),.video_locked(video_locked));
 integer frame,y,x;
 initial begin
  repeat(20)@(negedge axis_clk);axis_resetn=1;
  for(frame=1;frame<=8;frame=frame+1)begin
   for(y=0;y<720;y=y+1)for(x=0;x<1280;x=x+1)begin
    @(negedge axis_clk);
    s_tvalid=1;s_tdata=(frame<<12)|((x^(y<<1))&4095);s_tuser=(x==0&&y==0);
    s_tlast=(x==1279)&&!(frame==3&&y==40);
    if(frame==5 && y==100 && x==100)begin
     s_tvalid=0;repeat(40000)@(negedge axis_clk);s_tvalid=1;
    end
    do @(posedge axis_clk);while(!s_tready);
   end
  end
  @(negedge axis_clk);s_tvalid=0;
 end
 integer hx=0,vy=0,active_x=0,active_y=0,current_id=0,good_frames=0;
 reg frame_bad=0;integer sample_count=0,seen_frames=0;
 reg prev_vs=0;
 always @(negedge pixel_clk) if(axis_resetn && dut.pixel_resetn) begin
  // Native timing must continue even when input is missing or malformed.
  if(lcd_vs && !prev_vs)begin
   if(seen_frames>1 && sample_count!=1650*750)$fatal(1,"native frame size %d",sample_count);
   sample_count=0;seen_frames=seen_frames+1;
   if(current_id>0 && !frame_bad)good_frames=good_frames+1;
   active_x=0;active_y=0;current_id=0;frame_bad=0;
  end
  prev_vs=lcd_vs;sample_count=sample_count+1;
  if(lcd_de)begin
   if(active_x==0&&active_y==0)current_id=data>>12;
   if(data==0)frame_bad=1;
   else if(current_id==0)$fatal(1,"valid pixels started part way through frame");
   else if(data!==((current_id<<12)|((active_x^(active_y<<1))&4095)))$fatal(1,"pixel mismatch %d,%d id %d got %h",active_x,active_y,current_id,data);
   if(active_x==1279)begin active_x=0;active_y=active_y+1;end else active_x=active_x+1;
  end else if(data!=0)$fatal(1,"data outside DE");
  if(seen_frames>=11)begin
   if(good_frames<3 || format_error_count==0 || underflow_count==0)$fatal(1,"recovery missing good=%d format=%d underflow=%d",good_frames,format_error_count,underflow_count);
   $display("HDMI LITE RTL PASS: 1650x750 timing, exact pixels, FIFO backpressure, bad EOL/underflow and frame resync; good=%d",good_frames);$finish;
  end
 end
 initial begin #220000000;$fatal(1,"watchdog");end
endmodule
