`timescale 1ns/1ps
// RPS1. Always-ready listener on the J6 accepted RGB565 stream, right then
// left. No signal from this module can stall the input or rearm a capture.
// The 80x60 mask per eye is just before the open/close filter in extract.c.
module rps_mask(
 input wire clk, resetn, fire, sof, eol,
 input wire [15:0] pixel, input wire [31:0] frame_id,
 input wire [8:0] rd_index, output wire [31:0] rd_word,
 output reg [31:0] result_id, output reg [31:0] counts
);
 reg [10:0] x;
 reg [8:0] y;
 wire [10:0] u=sof ? 11'd0 : x;
 wire [8:0] v=sof ? 9'd0 : y;
 wire [7:0] col=u[10:3];
 wire begin_frame=fire && sof;
 reg malformed;
 always @(posedge clk) begin
   if(!resetn) begin x<=0; y<=0; malformed<=1; end
   else if(fire) begin
     x<=eol ? 0 : u+1'b1;
     y<=eol ? v+1'b1 : v;
     if(sof) malformed<=eol;
     else if(eol!=(u==1279)) malformed<=1;
   end
 end

 // Retain the top-left sample per 4x4 block. Average each group of
 // 2x2 retained samples after expanding 5/6-bit channels to 8-bit.
 reg [15:0] left_pixel;
 (* ram_style="distributed" *) reg [18:0] halfrow [0:159];
 (* ram_style="distributed" *) reg [23:0] newest [0:159];
 (* ram_style="distributed" *) reg [23:0] middle [0:159];
 (* ram_style="distributed" *) reg [23:0] oldest [0:159];
 wire [5:0] r2={1'b0,pixel[15:11]}+left_pixel[15:11];
 wire [6:0] g2={1'b0,pixel[10:5]}+left_pixel[10:5];
 wire [5:0] b2={1'b0,pixel[4:0]}+left_pixel[4:0];
 wire [18:0] top=halfrow[col];
 wire [6:0] r4={1'b0,r2}+top[18:13];
 wire [7:0] g4={1'b0,g2}+top[12:6];
 wire [6:0] b4={1'b0,b2}+top[5:0];
 always @(posedge clk) begin
   if(resetn && fire && u[1:0]==0 && v[1:0]==0 && col<160 && v<480) begin
     if(!u[2]) left_pixel<=pixel;
     else if(!v[2]) halfrow[col]<={r2,g2,b2};
     else begin
       oldest[col]<=middle[col];
       middle[col]<=newest[col];
       newest[col]<={r4,1'b0,g4,b4,1'b0};
     end
   end
 end

 // Sweep on a row with no input writes. Three column reads per output
 // take 480 clocks; at least 1280 clocks are available, even at full rate.
 // Row 477 starts row 58. Row 478 flushes row 59 with replicated bottom.
 reg scan;
 reg [5:0] oy;
 reg [7:0] sx;
 reg [1:0] phase;
 wire launch=fire && u==0 && ((v>=13 && v<=477 && v[2:0]==5) || v==478);
 wire [7:0] addr=(phase==0 && sx!=0 && sx!=80) ? sx-1'b1 :
                 (phase==2 && sx!=79 && sx!=159) ? sx+1'b1 : sx;
 always @(posedge clk) begin
   if(!resetn || begin_frame) begin scan<=0; sx<=0; phase<=0; oy<=0; end
   else if(launch) begin
     scan<=1; sx<=0; phase<=0;
     oy<=(v==478) ? 6'd59 : v[8:3]-1'b1;
   end else if(scan) begin
     if(phase==2) begin
       if(sx==159) scan<=0; else sx<=sx+1'b1;
       phase<=0;
     end else phase<=phase+1'b1;
   end
 end

 reg [23:0] row_a,row_b,row_c;
 reg [1:0] phase0;
 reg v0, bottom0;
 reg [11:0] sum_r,sum_g,sum_b;
 wire [9:0] vr={2'b0,row_a[23:16]}+row_b[23:16]+row_c[23:16];
 wire [9:0] vg={2'b0,row_a[15:8]}+row_b[15:8]+row_c[15:8];
 wire [9:0] vb={2'b0,row_a[7:0]}+row_b[7:0]+row_c[7:0];
 // 3641*9=32769. Over [0,2272], the reciprocal error cannot change floor(n/9).
 function [7:0] rounded_mean;
   input [11:0] sum;
   reg [23:0] scaled;
   begin scaled=(sum+12'd4)*12'd3641; rounded_mean=scaled[22:15]; end
 endfunction
 reg [7:0] r2p,g2p,b2p,r3,b3,r4p,b4p,l4;
 reg [21:0] yr,yg,yb;
 wire [21:0] luma=yr+yg+yb+22'd8192;
 reg signed [23:0] cr5,cb5;
 reg y_ok;
 reg [5:1] en, bottom;
 always @(posedge clk) begin
   if(!resetn || begin_frame) begin v0<=0; en<=0; end
   else begin v0<=scan; en<={en[4:1],v0 && phase0==2}; end
   row_a<=(oy==0 || oy==59) ? middle[addr] : oldest[addr];
   row_b<=(oy==59) ? newest[addr] : middle[addr];
   row_c<=newest[addr];
   phase0<=phase;
   bottom0<=oy>=48;
   bottom<={bottom[4:1],bottom0};
   sum_r<=(phase0==0 ? 12'd0 : sum_r)+vr;
   sum_g<=(phase0==0 ? 12'd0 : sum_g)+vg;
   sum_b<=(phase0==0 ? 12'd0 : sum_b)+vb;
   r2p<=rounded_mean(sum_r);
   g2p<=rounded_mean(sum_g);
   b2p<=rounded_mean(sum_b);
   yr<=r2p*14'd4899; yg<=g2p*14'd9617; yb<=b2p*14'd1868;
   r3<=r2p; b3<=b2p;
   l4<=luma[21:14]; r4p<=r3; b4p<=b3;
   y_ok<=l4>=40 && l4<=254;
   cr5<=($signed({1'b0,r4p})-$signed({1'b0,l4}))*15'sd11682+24'sd8192;
   cb5<=($signed({1'b0,b4p})-$signed({1'b0,l4}))*15'sd9241+24'sd8192;
 end
 // Compare before shifting. Half-open bounds implement the exact rounded
 // YCrCb thresholds including the last twelve rows of each eye.
 wire one=y_ok && cr5>=(bottom[5]?24'sd131072:24'sd81920) &&
           cr5<24'sd671744 && cb5>=-24'sd868352 && cb5<24'sd65536;
 reg [13:0] tile;
 reg [7:0] tx;
 reg [15:0] nr,nl;
 reg [30:0] packed_low;
 (* ram_style="distributed" *) reg [31:0] bitmap [0:299];
 assign rd_word=(rd_index<300)?bitmap[rd_index]:0;
 always @(posedge clk) begin
   if(!resetn || begin_frame) begin
     result_id<=0; counts<=0; tile<=0; tx<=0; nr<=0; nl<=0;
   end else begin
     if(en[5]) begin
       tile<=tile+1'b1;
       tx<=(tx==159)?0:tx+1'b1;
       if(tx<80) nr<=nr+one; else nl<=nl+one;
       packed_low<={one,packed_low[30:1]};
       if(tile[4:0]==31) bitmap[tile[13:5]]<={one,packed_low};
     end
     // Publish the ID only after accepting the last pixel of a complete pair.
     if(fire && eol && u==1279 && v==479 && !malformed && tile==9600) begin
       result_id<=frame_id;
       counts<={nl,nr};
     end
   end
 end
endmodule
