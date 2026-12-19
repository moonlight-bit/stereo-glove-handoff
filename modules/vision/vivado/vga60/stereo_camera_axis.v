`timescale 1ns / 1ps

// Vendor OV5640 acquisition, with its paired line stream converted to RGB565
// AXI4-Stream Video. The line number precedes each 1280-pixel pair of rows.
module stereo_camera_axis (
    output reg [127:0] observation,
    input wire [7:0] sensor_config,
    input wire clk_50m,
    (* X_INTERFACE_INFO = "xilinx.com:signal:clock:1.0 axis_clk CLK",
       X_INTERFACE_PARAMETER = "ASSOCIATED_BUSIF M_AXIS, ASSOCIATED_RESET axis_resetn" *)
    input wire axis_clk,
    (* X_INTERFACE_INFO = "xilinx.com:signal:reset:1.0 axis_resetn RST",
       X_INTERFACE_PARAMETER = "POLARITY ACTIVE_LOW" *)
    input wire axis_resetn,
    output wire camera1_sclk, inout wire camera1_sdat,
    input wire camera1_vsync, input wire camera1_href,
    input wire camera1_pclk, output wire camera1_xclk,
    input wire [7:0] camera1_data,
    output wire camera1_rst_n, output wire camera1_pwdn,
    output wire camera2_sclk, inout wire camera2_sdat,
    input wire camera2_vsync, input wire camera2_href,
    input wire camera2_pclk, output wire camera2_xclk,
    input wire [7:0] camera2_data,
    output wire camera2_rst_n, output wire camera2_pwdn,
    (* X_INTERFACE_INFO = "xilinx.com:interface:axis:1.0 M_AXIS TDATA" *)
    output wire [15:0] m_axis_tdata,
    (* X_INTERFACE_INFO = "xilinx.com:interface:axis:1.0 M_AXIS TUSER" *)
    output wire [0:0] m_axis_tuser,
    (* X_INTERFACE_INFO = "xilinx.com:interface:axis:1.0 M_AXIS TLAST" *)
    output wire m_axis_tlast,
    (* X_INTERFACE_INFO = "xilinx.com:interface:axis:1.0 M_AXIS TVALID" *)
    output wire m_axis_tvalid,
    (* X_INTERFACE_INFO = "xilinx.com:interface:axis:1.0 M_AXIS TREADY" *)
    input wire m_axis_tready,
    output wire [31:0] overflow_count,
    output wire [31:0] source_frame_count
);
    wire clk_125m_unused, clk_50m_internal, clk_24m, locked;
    pll clocks (
        .resetn(axis_resetn), .clk_in1(clk_50m),
        .clk_out1(clk_125m_unused), .clk_out2(clk_50m_internal),
        .clk_out3(clk_24m), .locked(locked)
    );
    assign camera1_xclk = clk_24m;
    assign camera2_xclk = clk_24m;
    assign camera1_pwdn = 1'b0;
    assign camera2_pwdn = 1'b0;

    // The vendor initializer leaves camera_rst_n permanently high. Pulse both
    // sensor resets on each PL reconfiguration, before its 21 ms I2C startup.
    (* ASYNC_REG="TRUE" *) reg [5:0] option_meta,option_sync;
    always @(posedge clk_50m_internal)begin
        option_meta<=sensor_config[5:0];option_sync<=option_meta;
    end
    wire init_resetn=locked && !option_sync[0];
    wire stream_resetn=axis_resetn && !sensor_config[0];
    wire [63:0] diag1,diag2;
    reg [16:0] sensor_reset_count;
    always @(posedge clk_50m_internal or negedge init_resetn) begin
        if (!init_resetn)
            sensor_reset_count <= 0;
        else if (sensor_reset_count < 17'd100000)
            sensor_reset_count <= sensor_reset_count + 1'b1;
    end
    wire sensor_reset_released = sensor_reset_count == 17'd100000;
    assign camera1_rst_n = sensor_reset_released;
    assign camera2_rst_n = sensor_reset_released;

    wire init1, init2;
    wire wake_ready1,wake_ready2;
    reg release_wake;
    always @(posedge clk_50m_internal or negedge init_resetn)
     if(!init_resetn)release_wake<=0;
     else if(wake_ready1 && wake_ready2)release_wake<=1;
    wire initialized = init1 && init2;
    // Diagnostic GPIO: init bits [31:30], raw VSYNC rising edges [29:15]/[14:0].
    reg [31:0] unused_overflow_count;
    (* ASYNC_REG = "TRUE" *) reg [1:0] vs1_sync, vs2_sync;
    reg vs1_prev, vs2_prev;
    reg [14:0] vs1_count, vs2_count;
    always @(posedge axis_clk) begin
        if (!stream_resetn) begin
            vs1_sync <= 0; vs2_sync <= 0;
            vs1_prev <= 0; vs2_prev <= 0;
            vs1_count <= 0; vs2_count <= 0;
        end else begin
            vs1_sync <= {vs1_sync[0], camera1_vsync};
            vs2_sync <= {vs2_sync[0], camera2_vsync};
            vs1_prev <= vs1_sync[1]; vs2_prev <= vs2_sync[1];
            if (vs1_sync[1] && !vs1_prev) vs1_count <= vs1_count + 1'b1;
            if (vs2_sync[1] && !vs2_prev) vs2_count <= vs2_count + 1'b1;
        end
    end
    wire cache1_full, cache2_full;
    wire cache1_overflow_seen,cache2_overflow_seen;
    (* ASYNC_REG = "TRUE" *) reg [1:0] full1_sync, full2_sync;
    reg full1_seen, full2_seen;
    always @(posedge axis_clk) begin
        if (!stream_resetn) begin
            full1_sync <= 0; full2_sync <= 0;
            full1_seen <= 0; full2_seen <= 0;
        end else begin
            full1_sync <= {full1_sync[0],cache1_overflow_seen};
            full2_sync <= {full2_sync[0],cache2_overflow_seen};
            full1_seen <= full1_seen | full1_sync[1];
            full2_seen <= full2_seen | full2_sync[1];
        end
    end
    assign overflow_count = {init1,init2,full1_seen,full2_seen,vs1_count[13:0],vs2_count[13:0]};

    camera_init #(.CAMERA_TYPE("ov5640"), .IMAGE_TYPE(0),
        .IMAGE_WIDTH(640), .IMAGE_HEIGHT(480),
        .IMAGE_FLIP_EN(1), .IMAGE_MIRROR_EN(0)) camera_init1 (
        .Clk(clk_50m_internal), .Rst_n(init_resetn), .profile(option_sync[5:1]), .Init_Done(init1), .Final_Wake_Ready(wake_ready1), .Final_Wake_Release(release_wake),
        .camera_rst_n(), .i2c_sclk(camera1_sclk),
        .i2c_sdat(camera1_sdat)
    );
    camera_init #(.CAMERA_TYPE("ov5640"), .IMAGE_TYPE(0),
        .IMAGE_WIDTH(640), .IMAGE_HEIGHT(480),
        .IMAGE_FLIP_EN(1), .IMAGE_MIRROR_EN(0)) camera_init2 (
        .Clk(clk_50m_internal), .Rst_n(init_resetn), .profile(option_sync[5:1]), .Init_Done(init2), .Final_Wake_Ready(wake_ready2), .Final_Wake_Release(release_wake),
        .camera_rst_n(), .i2c_sclk(camera2_sclk),
        .i2c_sdat(camera2_sdat)
    );

    wire read1,read2,cache1_busy,cache2_busy;
    wire [35:0] cached1,cached2;
    wire [13:0] available1,available2;
    dvp_pixel_fifo cache1(.pclk(camera1_pclk),.counts(diag1),.resetn(init_resetn),.initialized(initialized),
     .href(camera1_href),.vsync(camera1_vsync),.data(camera1_data),
     .rdclk(axis_clk),.rdreq(read1),.rddata(cached1),.rdusedw(available1),
     .wr_busy(cache1_busy),.overflow_seen(cache1_overflow_seen));
    dvp_pixel_fifo cache2(.pclk(camera2_pclk),.counts(diag2),.resetn(init_resetn),.initialized(initialized),
     .href(camera2_href),.vsync(camera2_vsync),.data(camera2_data),
     .rdclk(axis_clk),.rdreq(read2),.rddata(cached2),.rdusedw(available2),
     .wr_busy(cache2_busy),.overflow_seen(cache2_overflow_seen));
    localparam WAIT_PAIR=0,PIXELS_A=1,PIXELS_B=2,DROP_A=3,DROP_B=4,ONE_A=5,ONE_B=6;
    reg [2:0] state;
    reg [9:0] pixel_x;
    reg [8:0] line_number,expected_line;
    reg [6:0] last_header1,last_header2;
    reg [15:0] frame_counter;
    reg line_valid,in_frame;
    reg [17:0] fifo_input;
    reg fifo_write;
    wire [17:0] fifo_output;
    wire fifo_full,fifo_empty,video_almost_full;
    wire can_emit=!video_almost_full;
    wire [8:0] row1=cached1[25:17],row2=cached2[25:17];
    wire [9:0] x1=cached1[35:26],x2=cached2[35:26];
    wire a_older=(row1<row2) ? (row2-row1<=240) : (row1-row2>240);
    assign source_frame_count={cache1_busy,cache2_busy,last_header1,last_header2,frame_counter};
    assign read1=(state==PIXELS_A && can_emit) || state==DROP_A || state==ONE_A;
    assign read2=(state==PIXELS_B && can_emit) || state==DROP_B || state==ONE_B;
    xpm_fifo_sync #(
     .FIFO_MEMORY_TYPE("block"),.FIFO_WRITE_DEPTH(32768),
     .WRITE_DATA_WIDTH(18),.READ_DATA_WIDTH(18),.READ_MODE("fwft"),.FIFO_READ_LATENCY(0),
     .FULL_RESET_VALUE(0),.USE_ADV_FEATURES("0008"),.DOUT_RESET_VALUE("0"),.WAKEUP_TIME(0)
    ) video_fifo(.rst(!stream_resetn),.wr_clk(axis_clk),.din(fifo_input),
     .wr_en(fifo_write && !fifo_full),.full(fifo_full),.almost_full(video_almost_full),.dout(fifo_output),
     .rd_en(m_axis_tready && !fifo_empty),.empty(fifo_empty),
     .sleep(1'b0),.injectsbiterr(1'b0),.injectdbiterr(1'b0));
    reg [31:0] out_count;
    always @(posedge axis_clk) begin
      if(!stream_resetn)out_count<=0;
      else if(!fifo_empty && m_axis_tready)out_count<=out_count+1'b1;
      if(sensor_config[7])observation<={diag2,diag1};
      else observation<={out_count, 4'b0,available1,available2,
        3'b0,x1,x2,row1, 1'b0,row2,pixel_x,state,in_frame,line_valid,
        fifo_empty,fifo_full,video_almost_full,m_axis_tready,read1,read2,fifo_write};
    end
    assign m_axis_tvalid=!fifo_empty;
    assign m_axis_tdata=fifo_output[15:0];
    assign m_axis_tlast=fifo_output[16];
    assign m_axis_tuser=fifo_output[17];
    always @(posedge axis_clk)begin
     if(!stream_resetn)begin
      state<=WAIT_PAIR;pixel_x<=0;line_number<=0;expected_line<=0;
      last_header1<=0;last_header2<=0;frame_counter<=0;
      line_valid<=0;in_frame<=0;fifo_write<=0;fifo_input<=0;
     end else begin
      fifo_write<=0;
      case(state)
       WAIT_PAIR: if(available1>=640 && available2>=640)begin
        last_header1<=row1[6:0];last_header2<=row2[6:0];pixel_x<=0;
        if(x1!=0)state<=ONE_A;
        else if(x2!=0)state<=ONE_B;
        else if(row1>=480 || (row1!=row2 && a_older))state<=DROP_A;
        else if(row2>=480 || row1!=row2)state<=DROP_B;
        else begin
         line_number<=row1;
         line_valid<=row1==0 || (in_frame && row1==expected_line);
         in_frame<=row1==0 || (in_frame && row1==expected_line);
         expected_line<=row1+1'b1;
         if(row1==0)frame_counter<=frame_counter+1'b1;
         state<=PIXELS_A;
        end
       end
       PIXELS_A: if(can_emit)begin
        fifo_write<=line_valid && x1==pixel_x && row1==line_number;
        fifo_input<={(line_number==0 && pixel_x==0),1'b0,cached1[15:0]};
        if(pixel_x==639)begin pixel_x<=0;state<=PIXELS_B;end
        else pixel_x<=pixel_x+1'b1;
       end
       PIXELS_B: if(can_emit)begin
        fifo_write<=line_valid && x2==pixel_x && row2==line_number;
        fifo_input<={1'b0,(pixel_x==639),cached2[15:0]};
        if(pixel_x==639)begin pixel_x<=0;state<=WAIT_PAIR;end
        else pixel_x<=pixel_x+1'b1;
       end
       DROP_A,DROP_B:begin
        in_frame<=0;
        if(pixel_x==639)begin pixel_x<=0;state<=WAIT_PAIR;end
        else pixel_x<=pixel_x+1'b1;
       end
       ONE_A,ONE_B:begin in_frame<=0;state<=WAIT_PAIR;end
       default:state<=WAIT_PAIR;
      endcase
     end
    end
endmodule
