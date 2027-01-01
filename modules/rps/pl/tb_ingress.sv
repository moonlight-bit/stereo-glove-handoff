`timescale 1ns/1ps
// Test the staged ingress itself, including SOF gating, leases, register addresses
// and word order. AXI read-only eye reader is present but remains idle.
module tb_ingress;
reg clk=0, resetn=0, valid=0, sof=0, eol=0, ready=1;
reg [15:0] pixel;
reg [7:0] addr;
reg [31:0] wr;
reg wen=0, ren=0;
wire awr,wwr,wok,arr,rok,pass,ingress_ready;
wire [31:0] data;
wire [15:0] video;
marker_ingress_control_v2 dut(
 .clk(clk),.resetn(resetn),.observation(128'd0),
 .s_awaddr(addr),.s_awvalid(wen),.s_awready(awr),.s_wdata(wr),.s_wstrb(4'hf),
 .s_wvalid(wen),.s_wready(wwr),.s_bvalid(wok),.s_bready(1'b1),
 .s_araddr(addr),.s_arvalid(ren),.s_arready(arr),.s_rdata(data),.s_rvalid(rok),.s_rready(1'b1),
 .m_arready(1'b0),.m_rvalid(1'b0),.m_rlast(1'b0),.m_rdata(64'd0),.m_rresp(2'b0),
 .v_tready(1'b0),.c_tdata(pixel),.c_tvalid(valid),.c_tready(ingress_ready),
 .c_tuser(sof),.c_tlast(eol),.q_tready(ready),.q_tvalid(pass),.q_tdata(video));
always #5 clk=!clk;

task write_reg(input [7:0] a, input [31:0] d);
 begin
  addr=a;wr=d;wen=1;
  if(!awr||!wwr)$fatal(1,"write not ready");
  @(negedge clk);wen=0;
  @(negedge clk);if(wok!==1)$fatal(1,"write not acknowledged");
  @(negedge clk);
 end
endtask
task check_reg(input [7:0] a, input [31:0] d);
 begin
  addr=a;ren=1;
  if(!arr)$fatal(1,"read not ready");
  @(negedge clk);ren=0;
  if(rok!==1 || data!==d)$fatal(1,"register %h got %h expected %h",a,data,d);
  @(negedge clk);
 end
endtask
reg [15:0] memory [0:614399];
reg [31:0] gold [0:1203];
integer x,y,k,j;
initial begin
 $readmemh("test565.mem",memory);
 $readmemh("target.mem",gold);
 repeat(4) @(negedge clk);
 resetn=1; @(negedge clk);
 check_reg(8'h80,32'h52505331);
 check_reg(8'h84,0);
 for(k=0;k<4;k=k+1)begin
   // An unarmed camera SOF consumes a source ID, but must not reach the tap.
   valid=1;sof=1;pixel=16'hdead; #1;
   if(pass!==0 || ingress_ready!==1)$fatal(1,"gate leaked");
   @(negedge clk);valid=0;sof=0;
   write_reg(8'h34,1);
   for(y=0;y<480;y=y+1)begin
     for(x=0;x<1280;x=x+1) begin
       if(k==3 && x%53==3)begin
         valid=0;pixel=16'hf800;sof=0;eol=0;
         @(negedge clk);
       end
       valid=1;sof=(x==0 && y==0);eol=(x==1279);
       pixel= (x%2==0 && y%2==0)?memory[k*153600+(y/2)*640+x/2]:(x+y+12345);
       if(k%2==1 && ((x+13*y)%37==0 || eol))begin
          ready=0; #1;if(ingress_ready!==0)$fatal(1,"ignored backpressure");
          @(negedge clk);ready=1;
       end
       #1;
       if(ingress_ready!==1 || pass!==1 || video!==pixel)$fatal(1,"capture altered");
       @(negedge clk);
     end
   end
   valid=0;sof=0;eol=0;
   check_reg(8'h3c,614400);
   write_reg(8'h08,16);
   check_reg(8'h1c,k*2+2);
   check_reg(8'h84,k*2+2);
   check_reg(8'h88,gold[k*301]);
   for(j=0;j<300;j=j+1)begin
     write_reg(8'h8c,j);
     check_reg(8'h8c,j);
     check_reg(8'h90,gold[k*301+j+1]);
   end
   write_reg(8'h08,8);
   check_reg(8'h2c,0);
   $display("PASS ingress source %0d, 300 words",k*2+2);
 end
 write_reg(8'h8c,300);
 check_reg(8'h8c,299);
 check_reg(8'h2c,16);
 $display("RPS_INGRESS_SIM_PASS");$finish;
end
endmodule
