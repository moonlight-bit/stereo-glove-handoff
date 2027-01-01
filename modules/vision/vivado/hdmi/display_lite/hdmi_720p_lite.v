`timescale 1ns/1ps
// Fixed 720p60 parallel RGB565 to the ACZ7015 SIL9022A. No TMDS encoder here.
module hdmi_720p_lite(
 (* X_INTERFACE_INFO="xilinx.com:signal:clock:1.0 axis_clk CLK", X_INTERFACE_PARAMETER="ASSOCIATED_BUSIF S_AXIS, ASSOCIATED_RESET axis_resetn" *) input wire axis_clk,
 (* X_INTERFACE_INFO="xilinx.com:signal:reset:1.0 axis_resetn RST", X_INTERFACE_PARAMETER="POLARITY ACTIVE_LOW" *) input wire axis_resetn,
 (* X_INTERFACE_INFO="xilinx.com:signal:clock:1.0 pixel_clk CLK" *) input wire pixel_clk,
 (* X_INTERFACE_INFO="xilinx.com:interface:axis:1.0 S_AXIS TDATA" *) input wire [15:0] s_tdata,
 (* X_INTERFACE_INFO="xilinx.com:interface:axis:1.0 S_AXIS TVALID" *) input wire s_tvalid,
 (* X_INTERFACE_INFO="xilinx.com:interface:axis:1.0 S_AXIS TREADY" *) output wire s_tready,
 (* X_INTERFACE_INFO="xilinx.com:interface:axis:1.0 S_AXIS TUSER" *) input wire s_tuser,
 (* X_INTERFACE_INFO="xilinx.com:interface:axis:1.0 S_AXIS TLAST" *) input wire s_tlast,
 (* X_INTERFACE_INFO="xilinx.com:interface:axis:1.0 S_AXIS TKEEP" *) input wire [1:0] s_tkeep,
 (* X_INTERFACE_INFO="xilinx.com:interface:axis:1.0 S_AXIS TSTRB" *) input wire [1:0] s_tstrb,
 output reg [15:0] data,
 output reg lcd_de,lcd_hs,lcd_vs,
 output wire lcd_bl,lcd_pclk,
 output reg frame_pulse,
 output reg [31:0] underflow_count,format_error_count,
 output reg video_locked
);
 // Asynchronous assertion, pixel-clock-synchronous release. XPM carries the
 // synchronizer placement and scoped reset CDC constraints into the full BD.
 wire pixel_resetn;
 xpm_cdc_async_rst #(.DEST_SYNC_FF(2),.INIT_SYNC_FF(0),.RST_ACTIVE_HIGH(0))
  pixel_reset_sync(.src_arst(axis_resetn),.dest_clk(pixel_clk),.dest_arst(pixel_resetn));
 wire full,empty,write_busy,read_busy;
 wire [18:0] head;
 wire [13:0] read_count;
 wire pop;
 assign s_tready=!full && !write_busy && axis_resetn;
 xpm_fifo_async #(.FIFO_MEMORY_TYPE("block"),.FIFO_WRITE_DEPTH(8192),
  .WRITE_DATA_WIDTH(19),.READ_DATA_WIDTH(19),.READ_MODE("fwft"),.FIFO_READ_LATENCY(0),
  .CDC_SYNC_STAGES(2),.RD_DATA_COUNT_WIDTH(14),.WR_DATA_COUNT_WIDTH(14),
  .USE_ADV_FEATURES("0400"),.DOUT_RESET_VALUE("0"),.ECC_MODE("no_ecc"),.SIM_ASSERT_CHK(1)) fifo(
  .rst(!axis_resetn),.wr_clk(axis_clk),.rd_clk(pixel_clk),
  .din({(s_tkeep!=3 || s_tstrb!=3),s_tuser,s_tlast,s_tdata}),.wr_en(s_tvalid && s_tready),
  .full(full),.empty(empty),.dout(head),.rd_en(pop),.rd_data_count(read_count),
  .wr_rst_busy(write_busy),.rd_rst_busy(read_busy),.sleep(1'b0),.injectsbiterr(1'b0),.injectdbiterr(1'b0));
 reg [10:0] h;
 reg [9:0] v;
 wire active=(h>=260 && h<1540 && v>=25 && v<745);
 wire first_active=(h==260 && v==25);
 wire valid=!empty && !read_busy;
 wire can_start=first_active && valid && head[17] && !head[18] && read_count>=2048;
 wire consume_active=active && (video_locked || can_start);
 wire expected_sof=first_active;
 wire expected_eol=(h==1539);
 wire bad_pixel=valid && (head[18] || head[17]!=expected_sof || head[16]!=expected_eol);
 // An unexpected SOF belongs to a future frame. Preserve it for resync.
 assign pop=pixel_resetn && valid &&
     (consume_active ? (!head[17] || expected_sof) : (!video_locked && !head[17]));
 assign lcd_bl=1'b1;
 ODDR #(.DDR_CLK_EDGE("SAME_EDGE")) clock_forward(.C(pixel_clk),.CE(1'b1),.D1(1'b1),.D2(1'b0),.R(1'b0),.S(1'b0),.Q(lcd_pclk));
 always @(posedge pixel_clk) begin
  if(!pixel_resetn) begin
   h<=0;v<=0;data<=0;lcd_de<=0;lcd_hs<=0;lcd_vs<=0;frame_pulse<=0;
   video_locked<=0;underflow_count<=0;format_error_count<=0;
  end else begin
   frame_pulse<=h==0 && v==0;
   if(h==1649) begin h<=0;v<=v==749?0:v+1'b1;end else h<=h+1'b1;
   lcd_hs<=h<40;lcd_vs<=v<5;lcd_de<=active;data<=0;
   if(first_active && !can_start)video_locked<=0;
   if(consume_active) begin
    if(!valid) begin video_locked<=0;underflow_count<=underflow_count+1'b1;end
    else if(bad_pixel) begin video_locked<=0;format_error_count<=format_error_count+1'b1;end
    else begin data<=head[15:0];video_locked<=1;end
   end
  end
 end
endmodule
