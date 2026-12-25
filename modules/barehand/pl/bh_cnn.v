// Always-ready tap. Each cell covers 8x8 original pixels. Only even rows/columns
// are sampled, giving the same 4x4 RGB input as the PC half-resolution path.
module bh_cnn(
 input wire clk, resetn, fire, sof, eol,
 input wire [15:0] pixel, input wire [31:0] frame_id,
 input wire [8:0] rd_index, output wire [31:0] rd_word,
 output reg [31:0] result_id, output reg [31:0] counts
);
`include "bh_weights.vh"
 reg [10:0] x;
 reg [8:0] y;
 wire [10:0] u=sof ? 0 : x;
 wire [8:0] v=sof ? 0 : y;
 wire take=fire && !u[0] && !v[0];
 reg [7:0] val;
 reg signed [5:0] red,green,blue;
 reg [287:0] w;
 reg [7:0] col0,col1,col2;
 reg [3:0] phase0,phase1,phase2;
 reg [5:0] close_pipe;
 always @(posedge clk) begin
   if(!resetn) begin
     x<=0; y<=0; val<=0; close_pipe<=0;
   end else begin
     if(fire) begin x<=eol?0:u+1'b1; y<=eol?v+1'b1:v;end
     val<={val[6:0],take};
     close_pipe<={close_pipe[4:0],val[2] && phase2==15};
   end
   red<={~pixel[15],pixel[14:11],1'b0};
   green<={~pixel[10],pixel[9:5]};
   blue<={~pixel[4],pixel[3:0],1'b0};
   w<=coeff({v[2:1],u[2:1]});
   phase0<={v[2:1],u[2:1]}; phase1<=phase0; phase2<=phase1;
   col0<=u[10:3]; col1<=col0; col2<=col1;
 end

 wire signed [23:0] head_prod [0:11];
 genvar j;
 generate for(j=0;j<12;j=j+1) begin: hidden
   wire signed [7:0] wr=w[j*24+:8],wg=w[j*24+8+:8],wb=w[j*24+16+:8];
   wire signed [19:0] bias=BIAS[j*20+:20];
   wire signed [7:0] out_weight=HEAD[j*8+:8];
   (* use_dsp="yes" *) reg signed [13:0] mr,mg,mb;
   reg signed [15:0] dot;
   (* ram_style="distributed" *) reg signed [19:0] partial [0:159];
   reg signed [19:0] running;
   reg signed [19:0] prev_row;
   wire signed [19:0] start_value=(phase2==0)?bias:prev_row;
   wire signed [19:0] prior=(phase2[1:0]==0)?start_value:running;
   wire signed [19:0] total=prior+dot;
   reg signed [15:0] act;
   (* use_dsp="yes" *) reg signed [23:0] hp;
   assign head_prod[j]=hp;
   always @(posedge clk) begin
     mr<=red*wr;mg<=green*wg;mb<=blue*wb;
     dot<=mr+mg+mb;
     prev_row<=partial[col1];
     if(val[2]) begin
       running<=total;
       if(phase2[1:0]==3 && phase2[3:2]!=3) partial[col2]<=total;
       if(phase2==15) act<=total[19]?16'd0:total[19:4];
     end
     hp<=act*out_weight;
   end
 end endgenerate

 reg signed [26:0] sub [0:3];
 reg signed [28:0] half0,half1;
 reg signed [31:0] score;
 integer i;
 always @(posedge clk) begin
   for(i=0;i<4;i=i+1)
     sub[i]<=head_prod[3*i]+head_prod[3*i+1]+head_prod[3*i+2];
   half0<=sub[0]+sub[1]; half1<=sub[2]+sub[3];
   score<=half0+half1+THRESH;
 end
 // close_pipe[0] marks ReLU, [1] products, [2] sub, [3] half, [4] score.
 reg [13:0] tile;
 reg [7:0] tx;
 reg [15:0] nr,nl;
 reg [30:0] packed_low;
 (* ram_style="distributed" *) reg [31:0] bitmap [0:299];
 assign rd_word=(rd_index<300)?bitmap[rd_index]:0;
 wire one=!score[31];
 always @(posedge clk) begin
   if(!resetn) begin result_id<=0;counts<=0;tile<=0;tx<=0;nr<=0;nl<=0;end
   else if(fire && sof) begin tile<=0;tx<=0;nr<=0;nl<=0;end
   else if(close_pipe[4]) begin
     tile<=tile+1'b1;
     tx<=(tx==159)?0:tx+1'b1;
     if(tx<80)nr<=nr+one;else nl<=nl+one;
     packed_low<={one,packed_low[30:1]};
     if(tile[4:0]==31)bitmap[tile[13:5]]<={one,packed_low};
     if(tile==9599) begin result_id<=frame_id; counts<={nl+{15'd0,one},nr};end
   end
 end
endmodule
