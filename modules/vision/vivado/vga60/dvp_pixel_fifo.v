`timescale 1ns/1ps
module dvp_pixel_fifo(
 input pclk,input resetn,input initialized,input href,input vsync,input [7:0] data,
 input rdclk,input rdreq,output [35:0] rddata,output [13:0] rdusedw,
 output wire [63:0] counts,output wr_busy,output reg overflow_seen
);
 // Asynchronous assertion, synchronous release in each DVP clock domain.
 (* ASYNC_REG="TRUE", SHREG_EXTRACT="NO" *) reg [3:0] reset_pipe;
 always @(posedge pclk or negedge resetn)
  if(!resetn)reset_pipe<=0;
  else reset_pipe<={reset_pipe[2:0],1'b1};
 wire local_resetn=reset_pipe[3];
 // Capture the bus once. Never use asynchronous HREF reset on byte phase.
 (* IOB="TRUE" *) reg [7:0] sample;
 (* IOB="TRUE" *) reg sample_valid;
 always @(posedge pclk) begin sample<=data;sample_valid<=href;end
 (* ASYNC_REG="TRUE" *) reg [1:0] init_sync;
 always @(posedge pclk or negedge local_resetn)
  if(!local_resetn)init_sync<=0;
  else init_sync<={init_sync[0],initialized};
 // Start/reset the async FIFO only with a stable sensor clock.
 reg [5:0] warm;
 always @(posedge pclk or negedge local_resetn)
  if(!local_resetn)warm<=0;
  else if(!init_sync[1])warm<=0;
  else if(!warm[5])warm<=warm+1'b1;
 wire fifo_reset=!warm[5];
 // VSYNC can pulse entirely between two PCLK edges when blanking is
 // gated. Carry a marker with the *next* IOB sample. The last byte from
 // the preceding frame may still be in the IOB when VSYNC arrives.
 reg pending_frame,frame_marker,waiting;
 wire boundary=vsync || !local_resetn;
 always @(posedge pclk or posedge boundary)
  if(boundary)pending_frame<=1;
  else pending_frame<=0;
 always @(posedge pclk)frame_marker<=pending_frame;
 // Only the IOB copy of HREF may qualify the data and byte phase.
 always @(posedge pclk or negedge local_resetn)
  if(!local_resetn)waiting<=1;
  else if(sample_valid)waiting<=0;
  else if(frame_marker)waiting<=1;
 wire first_sample=sample_valid && (frame_marker || waiting);
 reg phase,accept_frame;
 reg [7:0] low_byte;
 reg [9:0] pixel_x;
 reg [8:0] row_number;
 wire full,rd_busy;
 always @(posedge pclk or negedge local_resetn)
  if(!local_resetn)begin phase<=0;pixel_x<=0;row_number<=0;accept_frame<=0;low_byte<=0;end
  else if(sample_valid)begin
   if(first_sample)begin
    phase<=1;low_byte<=sample;pixel_x<=0;row_number<=0;
    accept_frame<=init_sync[1] && !wr_busy;
   end else if(!phase)begin low_byte<=sample;phase<=1;end
   else begin
    phase<=0;
    if(pixel_x==639)begin
     pixel_x<=0;row_number<=row_number+1'b1;
     accept_frame<=row_number<479 && init_sync[1] && !wr_busy;
    end else pixel_x<=pixel_x+1'b1;
   end
  end
 reg [21:0] clocks;
 reg [19:0] bytes;
 reg [9:0] lines;
 reg was_valid;
 reg [51:0] previous;
 always @(posedge pclk or negedge local_resetn)
  if(!local_resetn)begin clocks<=0;bytes<=0;lines<=0;was_valid<=0;previous<=0;end
  else begin
   was_valid<=sample_valid;
   if(first_sample)begin
    previous<={clocks,bytes,lines};
    clocks<=1;bytes<=1;lines<=1;
   end else begin
    clocks<=clocks+1'b1;
    if(sample_valid)bytes<=bytes+1'b1;
    if(sample_valid && !was_valid)lines<=lines+1'b1;
   end
  end
 // Diagnostic bus held stable for an entire frame. Ignore samples during updates.
 (* ASYNC_REG="TRUE" *) reg [51:0] stats_meta,stats;
 always @(posedge rdclk) begin stats_meta<=previous;stats<=stats_meta;end
 assign counts={12'b0,stats};
 wire write_pixel=sample_valid && !first_sample && phase && accept_frame && !wr_busy;
 wire [35:0] word={pixel_x,row_number,(row_number==0 && pixel_x==0),sample,low_byte};
 xpm_fifo_async #(
  .FIFO_MEMORY_TYPE("block"),.FIFO_WRITE_DEPTH(8192),
  .WRITE_DATA_WIDTH(36),.READ_DATA_WIDTH(36),
  .WR_DATA_COUNT_WIDTH(14),.RD_DATA_COUNT_WIDTH(14),
  .READ_MODE("fwft"),.FIFO_READ_LATENCY(0),.CDC_SYNC_STAGES(2),
  .FULL_RESET_VALUE(1),.USE_ADV_FEATURES("0707"),.DOUT_RESET_VALUE("0")
 ) pixels(
  .rst(fifo_reset),.wr_clk(pclk),.wr_en(write_pixel),.din(word),
  .rd_clk(rdclk),.rd_en(rdreq && !rd_busy),.dout(rddata),.rd_data_count(rdusedw),
  .full(full),.wr_rst_busy(wr_busy),.rd_rst_busy(rd_busy),
  .sleep(1'b0),.injectsbiterr(1'b0),.injectdbiterr(1'b0));
 always @(posedge pclk or negedge local_resetn)
  if(!local_resetn)overflow_seen<=0;
  else if(write_pixel && full)overflow_seen<=1;
endmodule
