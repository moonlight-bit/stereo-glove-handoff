`timescale 1ns/1ps
// Check alignment at the actual FIFO input. In the gated case, VSYNC
// occurs between the very last byte and the very first byte, with no
// extra PCLK edge to drain the input registers.
module tb_pclk;
  reg pclk=0,rdclk=0,resetn=1,href=0,vsync=0;
  reg [7:0] data=0;
  wire [13:0] used;
  wire overflow,wr_busy;
  always #4 rdclk=~rdclk;
  dvp_pixel_fifo dut(.pclk(pclk),.rdclk(rdclk),.resetn(resetn),.initialized(1'b1),
     .href(href),.vsync(vsync),.data(data),.rdreq(used>0),.rdusedw(used),
     .wr_busy(wr_busy),.overflow_seen(overflow));
  task automatic tick(input reg h,input reg [7:0] d);
    begin href=h;data=d; #4.167 pclk=1; #4.166 pclk=0; end
  endtask
  integer written=0,frames=0,checks=0;
  localparam ROWS=4;
  localparam N=640*ROWS;
  reg [15:0] want;
  always @(posedge pclk) if(resetn) begin
    if(dut.first_sample) begin
      if(written!=frames*N || !dut.sample_valid) $fatal(1,"misplaced SOF");
      frames=frames+1;
    end
    if(dut.write_pixel) begin
      want=16'h8610+written;
      if(dut.word[15:0]!==want || dut.word[16] !== ((written%N)==0) ||
         dut.word[25:17]!==(written%N)/640 || dut.word[35:26]!==written%640)
        $fatal(1,"bad pixel/coordinate at %d got %h expected %h",written,dut.word,want);
      written=written+1;
    end
  end
  task automatic exercise(input reg gated);
    integer f,y,x;
    reg [15:0] v;
    begin
      resetn=0;vsync=1;written=0;frames=0;
      repeat(5) tick(0,0);
      resetn=1;
      repeat(100) tick(0,0);
      if(wr_busy!==0) $fatal(1,"FIFO never left reset");
      for(f=0;f<3;f=f+1) begin
        href=0;vsync=1;
        if(!gated) repeat(10) tick(0,8'hee);
        #75 vsync=0; #65;
        if(!gated) repeat(20) tick(0,8'h55);
        for(y=0;y<ROWS;y=y+1) begin
          if(y!=0) begin
            href=0;
            if(!gated) repeat(100) tick(0,8'hff);
            else #150;
          end
          for(x=0;x<640;x=x+1) begin
            v=16'h8610+f*N+y*640+x;
            tick(1,v[7:0]);tick(1,v[15:8]);
          end
        end
      end
      repeat(10) tick(0,0);
      if(frames!=3 || written!=3*N || overflow!==0 ||
         dut.previous[29:10]!==N*2 || dut.previous[9:0]!==(gated ? 1 : ROWS))
        $fatal(1,"frame, HREF or byte count incorrect");
      checks=checks+written;
      $display("PASS gated=%d frames=%d exact pixels=%d",gated,frames,written);
    end
  endtask
  initial begin
    #1 exercise(0);exercise(1);
    $display("PCLK_TEST_DONE pixels=%d",checks);
    $finish;
  end
  initial #1000000 $fatal(1,"timeout");
endmodule
