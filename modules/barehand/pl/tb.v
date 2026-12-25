module tb;
reg clk=0,resetn=0,fire=0,sof=0,eol=0;
reg [15:0] pixel;
reg [31:0] fid;
reg [8:0] index;
wire [31:0] word,id,counts;
bh_cnn dut(.clk(clk),.resetn(resetn),.fire(fire),.sof(sof),.eol(eol),.pixel(pixel),
 .frame_id(fid),.rd_index(index),.rd_word(word),.result_id(id),.counts(counts));
always #5 clk=!clk;
reg [15:0] memory [0:307199];
reg [31:0] gold [0:601];
integer x,y,k,j;
initial begin
 $readmemh("test565.mem",memory);
 $readmemh("target.mem",gold);
 repeat(4) @(negedge clk);
 resetn=1;
 for(k=0;k<2;k=k+1)begin
   fid=k+42;
   for(y=0;y<480;y=y+1)begin
     for(x=0;x<1280;x=x+1) begin
       sof=(x==0 && y==0);eol=(x==1279);
       pixel= (x%2==0 && y%2==0)?memory[k*153600+(y/2)*640+x/2]:(x+y+12345);
       if(k==1 && ((x+13*y)%37==0 || eol))begin fire=0;@(negedge clk);end
       fire=1; @(negedge clk);
     end
   end
   fire=0;sof=0;eol=0;repeat(12)@(negedge clk);
   if(id!==fid || counts!==gold[k*301]) $fatal(1,"Bad tag/counts id=%h got=%h want=%h",id,counts,gold[k*301]);
   for(j=0;j<300;j=j+1)begin
     index=j;@(negedge clk);
     if(word!==gold[k*301+j+1])$fatal(1,"Mask word %0d mismatch %h vs %h",j,word,gold[k*301+j+1]);
   end
   $display("PASS frame=%d R=%d L=%d 9600 cells",id,counts[15:0],counts[31:16]);
 end
 $display("BH_CNN_SIM_PASS");$finish;
end
endmodule
