`timescale 1ns/1ps
module tb_vga_pad;
reg clk=0;always #5 clk=~clk;
reg resetn=0;
reg [15:0] s_data;reg s_valid=0,s_user=0,s_last=0,m_ready=0;
wire s_ready,m_valid,m_user,m_last,m_id,m_dest;wire[15:0] m_data;wire[1:0] m_keep,m_strb;
vga_pad dut(.*);
integer sent=0,received=0,ticks=0,local_pixel,expected;
always @(negedge clk) begin
 ticks=ticks+1;
 if(ticks==4)resetn=1;
 m_ready=(ticks%7!=0 && ticks%11!=0);
 s_valid=sent<1280*480*2;
 s_data=sent%65536;s_user=(sent%(1280*480)==0);s_last=(sent%1280==1279);
 if(ticks>4000000)$fatal(1,"timeout");
end
always @(posedge clk) if(resetn) begin
 if(s_valid && s_ready)sent=sent+1;
 if(m_valid && m_ready) begin
  local_pixel=received%(1280*720);
  expected=local_pixel<1280*480 ? ((received/(1280*720))*(1280*480)+local_pixel)%65536 : 0;
  if(m_data!==expected[15:0] || m_user!==(local_pixel==0) || m_last!==(local_pixel%1280==1279) || m_keep!==3 || m_strb!==3 || m_id!==0 || m_dest!==0)$fatal(1,"pixel mismatch %d",received);
  received=received+1;
  if(received==1280*720*2) begin
   if(sent!=1280*480*2)$fatal(1,"source count");
   $display("VGA_PAD_PASS two frames, stalls, SOF/EOL, data and black padding");$finish;
  end
 end
end
endmodule
