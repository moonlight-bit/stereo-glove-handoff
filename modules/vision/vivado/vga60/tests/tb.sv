`timescale 1ns/1ps
module tb_marker_ingress_control_v2;
reg  clk=0;
reg  resetn=0;
wire  branch_resetn;
reg [7:0] s_awaddr=0;
reg  s_awvalid=0;
wire  s_awready;
reg [31:0] s_wdata=0;
reg [3:0] s_wstrb=0;
reg  s_wvalid=0;
wire  s_wready;
wire [1:0] s_bresp;
wire  s_bvalid;
reg  s_bready=0;
reg [7:0] s_araddr=0;
reg  s_arvalid=0;
wire  s_arready;
wire [31:0] s_rdata;
wire [1:0] s_rresp;
wire  s_rvalid;
reg  s_rready=0;
wire [31:0] m_araddr;
wire [7:0] m_arlen;
wire [2:0] m_arsize;
wire [1:0] m_arburst;
wire  m_arvalid;
reg  m_arready=0;
reg [63:0] m_rdata=0;
reg [1:0] m_rresp=0;
reg  m_rlast=0;
reg  m_rvalid=0;
wire  m_rready;
reg [15:0] c_tdata=0;
reg  c_tvalid=0;
wire  c_tready;
reg  c_tuser=0;
reg  c_tlast=0;
wire [15:0] q_tdata;
wire  q_tvalid;
reg  q_tready=0;
wire  q_tuser;
wire  q_tlast;
wire [15:0] v_tdata;
wire  v_tvalid;
reg  v_tready=0;
wire  v_tuser;
wire  v_tlast;
wire [1:0] v_tkeep;
wire [1:0] v_tstrb;
wire  v_tid;
wire  v_tdest;
wire [127:0] observation=128'h112233445566778899aabbccddeeff00;
wire [7:0] sensor_config; marker_ingress_control_v2 dut(.*);
always #5 clk=~clk;

reg [31:0] value;
integer delivered=0;
always @(posedge clk) if(q_tvalid && q_tready) delivered<=delivered+1;
task wr;
 input [7:0] address; input [31:0] data;
 begin
  @(negedge clk);s_awaddr=address;s_awvalid=1;
  do @(posedge clk); while(!s_awready);
  @(negedge clk);s_awvalid=0;
  repeat(2) @(negedge clk);
  s_wdata=data;s_wstrb=15;s_wvalid=1;
  do @(posedge clk); while(!s_wready);
  @(negedge clk);s_wvalid=0;
  wait(s_bvalid);@(negedge clk);s_bready=1;@(negedge clk);s_bready=0;
 end
endtask
task rd;
 input [7:0] address;
 begin
  @(negedge clk);s_araddr=address;s_arvalid=1;
  do @(posedge clk);while(!s_arready);
  @(negedge clk);s_arvalid=0;
  wait(s_rvalid);value=s_rdata;
  // Check that read response survives stalled RREADY.
  repeat(2) begin @(negedge clk);if(!s_rvalid || s_rdata!==value)$fatal(1,"read response unstable");end
  s_rready=1;@(negedge clk);s_rready=0;
 end
endtask
task frame;
 integer i;
 begin
  for(i=0;i<614400;i=i+1) begin
   @(negedge clk);c_tvalid=1;c_tuser=(i==0);c_tlast=(i%1280==1279);c_tdata=i;
   q_tready=(i%137!=0);
   if(!q_tready) begin
    @(negedge clk);if(!q_tvalid || c_tready)$fatal(1,"capture stalled handshake wrong");q_tready=1;
   end
   do @(posedge clk);while(!c_tready);
  end
  @(negedge clk);c_tvalid=0;c_tuser=0;c_tlast=0;
 end
endtask
initial begin
 #200000000;$fatal(1,"watchdog");
end
initial begin
 repeat(5)@(negedge clk);resetn=1;q_tready=1;
 rd(0);if(value!==32'h4d495632)$fatal(1,"ID");
 rd(4);if(value!==32'h630b)$fatal(1,"VGA identity");
 // SOF retention must hold the complete first pixel while software rearms.
 wr(8'h54,1);rd(8'h54);if(value!==1)$fatal(1,"SOF hold register");
 @(negedge clk);c_tvalid=1;c_tuser=1;
 repeat(8)begin @(negedge clk);if(c_tready || q_tvalid)$fatal(1,"Unarmed SOF not retained");end
 wr(8'h54,0);
 @(negedge clk);if(!c_tready || q_tvalid)$fatal(1,"Idle drain not restored");
 c_tvalid=0;c_tuser=0;
 // Unleased start and out-of-range capture destinations are rejected.
 wr(8,1);rd(12);if(!value[2] || value[0])$fatal(1,"unleased start accepted");wr(8,4);
 wr(16,32'h1e400000);rd(12);if(!value[2])$fatal(1,"reserved input slot accepted");wr(8,4);
 wr(8'h54,1);wr(16,32'h1e000000);wr(52,1);
 // An armed gate discards partial old frames until SOF.
 @(negedge clk);c_tvalid=1;c_tuser=0;
 repeat(10)begin @(negedge clk);if(q_tvalid || !c_tready)$fatal(1,"partial frame forwarded");end
 c_tvalid=0;
 frame();repeat(4)@(negedge clk);
 rd(12);if(!value[10] || value[9] || value[8] || value[12])$fatal(1,"capture completion flags %h",value);
 if(delivered!=614400)$fatal(1,"wrong frame length");
 wr(8'h54,0);
 // Following source frames are drained, never written over completed data.
 @(negedge clk);c_tvalid=1;c_tuser=1;
 repeat(10)begin @(negedge clk);if(q_tvalid)$fatal(1,"completed slot overwritten");c_tuser=0;end
 c_tvalid=0;
 wr(8,16);rd(40);if(value!==32'h1e000000)$fatal(1,"lease base");
 wr(52,1);rd(12);if(!value[2] || value[8])$fatal(1,"leased slot overwritten");wr(8,4);
 // A different capture slot is legal while the first is leased.
 wr(16,32'h1e200000);wr(52,1);frame();
 rd(12);if(!value[10] || !value[11] || value[12])$fatal(1,"overlapped capture/lease");
 wr(56,1);wr(24,1);wr(8,1);
 wait(m_arvalid);repeat(5)@(negedge clk);
 if(m_araddr!==32'h1e000500 || m_arlen!==15)$fatal(1,"left eye descriptor/address");
 wr(8,8);rd(12);if(!value[11] || !value[2])$fatal(1,"busy lease released");
 // Start abort before ARREADY; address must remain until handshake.
 wr(8,2);repeat(3)@(negedge clk);if(!m_arvalid)$fatal(1,"abort lost address");
 m_arready=1;@(negedge clk);m_arready=0;
 repeat(16)begin
  m_rvalid=1;m_rlast=0;
  do @(posedge clk);while(!m_rready);
  @(negedge clk);
 end
 // Deliberately late RLAST: drain, report error, don't publish valid pixels.
 m_rlast=1;
 do @(posedge clk);while(!m_rready);
 @(negedge clk);m_rvalid=0;m_rlast=0;
 wait(!dut.reader_busy);rd(44);if(!value[2] || !value[3])$fatal(1,"abort/drain error flags");
 wr(8,8);rd(12);if(value[11])$fatal(1,"idle lease not released");
 rd(96);if(value!==32'hddeeff00)$fatal(1,"debug low");rd(108);if(value!==32'h11223344)$fatal(1,"debug high"); $display("INGRESS V2 CONTROL RTL PASS");$finish;
end
endmodule
