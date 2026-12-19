`timescale 1ns / 1ps

// Vendor OV5640 acquisition, with its paired line stream converted to RGB565
// AXI4-Stream Video. The line number precedes each 1280-pixel pair of rows.
module stereo_camera_axis (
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
    output reg [31:0] overflow_count,
    output reg [31:0] source_frame_count,
    output wire [31:0] camera1_debug,
    output wire [31:0] camera2_debug,
    output wire [31:0] camera_debug_status,
    output wire [31:0] camera_line_debug,
    output wire [31:0] camera1_fifo_used_debug,
    output wire [31:0] camera2_fifo_used_debug,
    output reg [31:0] video_pixels_queued_debug,
    output reg [31:0] video_tuser_queued_debug,
    output reg [31:0] axis_handshakes_debug,
    output reg [31:0] axis_tuser_handshakes_debug,
    output reg [31:0] parser_bytes_debug,
    output reg [31:0] parser_headers_debug,
    output reg [31:0] parser_rejects_debug,
    output wire [31:0] parser_line_debug,
    output wire [31:0] parser_position_debug,
    output reg [31:0] parser_header_bytes_0_debug,
    output reg [31:0] parser_header_bytes_1_debug,
    output wire [31:0] camera_input_fifo_status_debug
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
    reg [16:0] sensor_reset_count;
    always @(posedge clk_50m_internal or negedge locked) begin
        if (!locked)
            sensor_reset_count <= 0;
        else if (sensor_reset_count < 17'd100000)
            sensor_reset_count <= sensor_reset_count + 1'b1;
    end
    wire sensor_reset_released = sensor_reset_count == 17'd100000;
    assign camera1_rst_n = sensor_reset_released;
    assign camera2_rst_n = sensor_reset_released;

    wire init1, init2;
    wire initialized = init1 && init2;

    // Sample camera frame/line timing pins into axis_clk for register reads.
    // Each debug word packs {frame_count[10:0], last_frame_lines[9:0],
    // last_line_pclk_edges[10:0]}. PCLK cycles are counted in each camera's
    // own PCLK domain so the faster asynchronous clock is not undersampled.
    reg [1:0] cam1_pclk_sync, cam1_href_sync, cam1_vsync_sync;
    reg [1:0] cam2_pclk_sync, cam2_href_sync, cam2_vsync_sync;
    reg [10:0] cam1_frame_count, cam2_frame_count;
    reg [9:0] cam1_lines_in_frame, cam2_lines_in_frame;
    reg [9:0] cam1_last_frame_lines, cam2_last_frame_lines;
    reg cam1_href_pclk_d, cam2_href_pclk_d;
    reg [10:0] cam1_line_pclk_edges, cam2_line_pclk_edges;
    reg [10:0] cam1_last_line_pixels_pclk, cam2_last_line_pixels_pclk;
    reg [10:0] cam1_last_line_pixels_meta, cam2_last_line_pixels_meta;
    reg [10:0] cam1_last_line_pixels, cam2_last_line_pixels;
    wire cam1_href_rise = cam1_href_sync[0] && !cam1_href_sync[1];
    wire cam1_vsync_rise = cam1_vsync_sync[0] && !cam1_vsync_sync[1];
    wire cam2_href_rise = cam2_href_sync[0] && !cam2_href_sync[1];
    wire cam2_vsync_rise = cam2_vsync_sync[0] && !cam2_vsync_sync[1];
    assign camera1_debug = {cam1_frame_count, cam1_last_frame_lines,
                            cam1_last_line_pixels};
    assign camera2_debug = {cam2_frame_count, cam2_last_frame_lines,
                            cam2_last_line_pixels};
    assign camera_debug_status = {23'b0, cam2_pclk_sync[1], cam2_href_sync[1],
        cam2_vsync_sync[1], cam1_pclk_sync[1], cam1_href_sync[1],
        cam1_vsync_sync[1], sensor_reset_released, init2, init1};

    always @(posedge axis_clk) begin
        if (!axis_resetn || !locked) begin
            cam1_pclk_sync <= 0; cam1_href_sync <= 0; cam1_vsync_sync <= 0;
            cam2_pclk_sync <= 0; cam2_href_sync <= 0; cam2_vsync_sync <= 0;
            cam1_frame_count <= 0; cam2_frame_count <= 0;
            cam1_lines_in_frame <= 0; cam2_lines_in_frame <= 0;
            cam1_last_frame_lines <= 0; cam2_last_frame_lines <= 0;
            cam1_last_line_pixels_meta <= 0; cam2_last_line_pixels_meta <= 0;
            cam1_last_line_pixels <= 0; cam2_last_line_pixels <= 0;
        end else begin
            cam1_pclk_sync <= {cam1_pclk_sync[0], camera1_pclk};
            cam1_href_sync <= {cam1_href_sync[0], camera1_href};
            cam1_vsync_sync <= {cam1_vsync_sync[0], camera1_vsync};
            cam2_pclk_sync <= {cam2_pclk_sync[0], camera2_pclk};
            cam2_href_sync <= {cam2_href_sync[0], camera2_href};
            cam2_vsync_sync <= {cam2_vsync_sync[0], camera2_vsync};
            cam1_last_line_pixels_meta <= cam1_last_line_pixels_pclk;
            cam1_last_line_pixels <= cam1_last_line_pixels_meta;
            cam2_last_line_pixels_meta <= cam2_last_line_pixels_pclk;
            cam2_last_line_pixels <= cam2_last_line_pixels_meta;

            if (cam1_vsync_rise) begin
                cam1_frame_count <= cam1_frame_count + 1'b1;
                cam1_last_frame_lines <= cam1_lines_in_frame;
                cam1_lines_in_frame <= 0;
            end
            if (cam1_href_rise) begin
                cam1_lines_in_frame <= cam1_lines_in_frame + 1'b1;
            end

            if (cam2_vsync_rise) begin
                cam2_frame_count <= cam2_frame_count + 1'b1;
                cam2_last_frame_lines <= cam2_lines_in_frame;
                cam2_lines_in_frame <= 0;
            end
            if (cam2_href_rise) begin
                cam2_lines_in_frame <= cam2_lines_in_frame + 1'b1;
            end
        end
    end

    // Count active PCLK cycles in the camera's own clock domain. Sampling a
    // 42 MHz camera clock from axis_clk aliases its edges and undercounts.
    always @(posedge camera1_pclk) begin
        if (!axis_resetn || !locked) begin
            cam1_href_pclk_d <= 0;
            cam1_line_pclk_edges <= 0;
            cam1_last_line_pixels_pclk <= 0;
        end else begin
            cam1_href_pclk_d <= camera1_href;
            if (camera1_href)
                cam1_line_pclk_edges <= cam1_line_pclk_edges + 1'b1;
            if (cam1_href_pclk_d && !camera1_href) begin
                cam1_last_line_pixels_pclk <= cam1_line_pclk_edges;
                cam1_line_pclk_edges <= 0;
            end
        end
    end

    always @(posedge camera2_pclk) begin
        if (!axis_resetn || !locked) begin
            cam2_href_pclk_d <= 0;
            cam2_line_pclk_edges <= 0;
            cam2_last_line_pixels_pclk <= 0;
        end else begin
            cam2_href_pclk_d <= camera2_href;
            if (camera2_href)
                cam2_line_pclk_edges <= cam2_line_pclk_edges + 1'b1;
            if (cam2_href_pclk_d && !camera2_href) begin
                cam2_last_line_pixels_pclk <= cam2_line_pclk_edges;
                cam2_line_pclk_edges <= 0;
            end
        end
    end
    camera_init #(.CAMERA_TYPE("ov5640"), .IMAGE_TYPE(0),
        .IMAGE_WIDTH(640), .IMAGE_HEIGHT(720),
        .IMAGE_FLIP_EN(1), .IMAGE_MIRROR_EN(0)) camera_init1 (
        .Clk(clk_50m_internal), .Rst_n(locked), .Init_Done(init1),
        .camera_rst_n(), .i2c_sclk(camera1_sclk),
        .i2c_sdat(camera1_sdat)
    );
    camera_init #(.CAMERA_TYPE("ov5640"), .IMAGE_TYPE(0),
        .IMAGE_WIDTH(640), .IMAGE_HEIGHT(720),
        .IMAGE_FLIP_EN(1), .IMAGE_MIRROR_EN(0)) camera_init2 (
        .Clk(clk_50m_internal), .Rst_n(locked), .Init_Done(init2),
        .camera_rst_n(), .i2c_sclk(camera2_sclk),
        .i2c_sdat(camera2_sdat)
    );

    wire clear1, clear2, write1, write2;
    wire [7:0] data1, data2;
    Camera_ETH_Formator formator1 (
        .PCLK(camera1_pclk), .Rst_n(locked), .Init_Done(initialized),
        .HREF(camera1_href), .VSYNC(camera1_vsync), .DATA(camera1_data),
        .fifo_aclr(clear1), .wrdata(data1), .wrreq(write1)
    );
    Camera_ETH_Formator formator2 (
        .PCLK(camera2_pclk), .Rst_n(locked), .Init_Done(initialized),
        .HREF(camera2_href), .VSYNC(camera2_vsync), .DATA(camera2_data),
        .fifo_aclr(clear2), .wrdata(data2), .wrreq(write2)
    );

    wire line_write, line_clear;
    wire [7:0] line_byte;
    wire read1, read2;
    wire [7:0] cached1, cached2;
    wire [13:0] available1, available2;
    wire input_full1, input_full2;
    reg input_drop1, input_drop2;
    reg [1:0] full1_sync, full2_sync, drop1_sync, drop2_sync;
    assign camera_input_fifo_status_debug = {28'b0,
        drop2_sync[1], drop1_sync[1], full2_sync[1], full1_sync[1]};
    always @(posedge camera1_pclk) begin
        if (!axis_resetn || clear1) input_drop1 <= 1'b0;
        else if (write1 && input_full1) input_drop1 <= 1'b1;
    end
    always @(posedge camera2_pclk) begin
        if (!axis_resetn || clear2) input_drop2 <= 1'b0;
        else if (write2 && input_full2) input_drop2 <= 1'b1;
    end
    always @(posedge axis_clk) begin
        if (!axis_resetn) begin
            full1_sync <= 0; full2_sync <= 0;
            drop1_sync <= 0; drop2_sync <= 0;
        end else begin
            full1_sync <= {full1_sync[0], input_full1};
            full2_sync <= {full2_sync[0], input_full2};
            drop1_sync <= {drop1_sync[0], input_drop1};
            drop2_sync <= {drop2_sync[0], input_drop2};
        end
    end
    assign camera1_fifo_used_debug = {18'b0, available1};
    assign camera2_fifo_used_debug = {18'b0, available2};
    cache cache1 (
        .wrclk(camera1_pclk), .aclr(clear1), .wrreq(write1), .wrdata(data1),
        .rdclk(axis_clk), .rdreq(read1), .rddata(cached1), .rdusedw(available1), .full(input_full1)
    );
    cache cache2 (
        .wrclk(camera2_pclk), .aclr(clear2), .wrreq(write2), .wrdata(data2),
        .rdclk(axis_clk), .rdreq(read2), .rddata(cached2), .rdusedw(available2), .full(input_full2)
    );
    stereo_line_controller line_mux (
        .clk(axis_clk), .rst_n(axis_resetn && !clear1 && !clear2),
        .rdreq1(read1), .rddata1(cached1), .rdusedw1(available1),
        .rdreq2(read2), .rddata2(cached2), .rdusedw2(available2),
        .fifo_aclr(line_clear),
        .fifo_wrreq(line_write), .fifo_wrdata(line_byte),
        .debug_status(camera_line_debug)
    );

    reg [7:0] line_lo, pixel_lo;
    wire [15:0] decoded_line = {line_byte, line_lo};
    reg [15:0] line_number;
    reg [15:0] expected_line;
    reg line_valid;
    reg [10:0] pixel_x;
    reg [17:0] fifo_input;
    assign parser_line_debug = {expected_line, line_number};
    assign parser_position_debug = {19'b0, line_valid, camera_line_debug[11:0]};
    reg fifo_write;
    wire [17:0] fifo_output;
    wire fifo_full, fifo_empty;
    wire fifo_reset = !axis_resetn || line_clear;

    // The vendor line mux can burst faster than S2MM accepts. One line-pair
    // buffer absorbs DDR stalls; overflow is exposed to the board driver.
    xpm_fifo_sync #(
        .FIFO_MEMORY_TYPE("block"), .FIFO_WRITE_DEPTH(8192),
        .WRITE_DATA_WIDTH(18), .READ_DATA_WIDTH(18),
        .READ_MODE("fwft"), .FIFO_READ_LATENCY(0),
        .FULL_RESET_VALUE(0), .USE_ADV_FEATURES("0000"),
        .DOUT_RESET_VALUE("0"), .WAKEUP_TIME(0)
    ) video_fifo (
        .rst(fifo_reset), .wr_clk(axis_clk),
        .din(fifo_input), .wr_en(fifo_write && !fifo_full),
        .full(fifo_full), .dout(fifo_output),
        .rd_en(m_axis_tready && !fifo_empty), .empty(fifo_empty),
        .sleep(1'b0), .injectsbiterr(1'b0), .injectdbiterr(1'b0)
    );
    assign m_axis_tvalid = !fifo_empty;
    assign m_axis_tdata = fifo_output[15:0];
    assign m_axis_tlast = fifo_output[16];
    assign m_axis_tuser = fifo_output[17];

    always @(posedge axis_clk) begin
        if (!axis_resetn || line_clear) begin
            line_lo <= 0;
            pixel_lo <= 0;
            line_number <= 0;
            expected_line <= 0;
            line_valid <= 0;
            pixel_x <= 0;
            fifo_input <= 0;
            fifo_write <= 0;
            overflow_count <= 0;
            source_frame_count <= 0;
            video_pixels_queued_debug <= 0;
            video_tuser_queued_debug <= 0;
            axis_handshakes_debug <= 0;
            axis_tuser_handshakes_debug <= 0;
            parser_bytes_debug <= 0;
            parser_headers_debug <= 0;
            parser_rejects_debug <= 0;
            parser_header_bytes_0_debug <= 0;
            parser_header_bytes_1_debug <= 0;
        end else begin
            fifo_write <= 0;
            if (line_write)
                parser_bytes_debug <= parser_bytes_debug + 1'b1;
            if (fifo_write && !fifo_full) begin
                video_pixels_queued_debug <= video_pixels_queued_debug + 1'b1;
                if (fifo_input[17])
                    video_tuser_queued_debug <= video_tuser_queued_debug + 1'b1;
            end
            if (m_axis_tvalid && m_axis_tready) begin
                axis_handshakes_debug <= axis_handshakes_debug + 1'b1;
                if (m_axis_tuser)
                    axis_tuser_handshakes_debug <= axis_tuser_handshakes_debug + 1'b1;
            end
            if (fifo_write && fifo_full)
                overflow_count <= overflow_count + 1'b1;
            if (line_write) begin
                if (camera_line_debug[13:12] == 2'd1) begin
                    case (camera_line_debug[11:0])
                        0: parser_header_bytes_0_debug[7:0] <= line_byte;
                        1: parser_header_bytes_0_debug[15:8] <= line_byte;
                        2: parser_header_bytes_0_debug[23:16] <= line_byte;
                        3: parser_header_bytes_0_debug[31:24] <= line_byte;
                        4: parser_header_bytes_1_debug[7:0] <= line_byte;
                        5: parser_header_bytes_1_debug[15:8] <= line_byte;
                        6: parser_header_bytes_1_debug[23:16] <= line_byte;
                        7: parser_header_bytes_1_debug[31:24] <= line_byte;
                        default: begin end
                    endcase
                end
                if (camera_line_debug[13:12] == 2'd1 &&
                    camera_line_debug[11:0] == 0) begin
                    line_lo <= line_byte;
                end else if (camera_line_debug[13:12] == 2'd1 &&
                             camera_line_debug[11:0] == 1) begin
                    // Camera_ETH_Formator emits Vcnt[7:0] then Vcnt[15:8].
                    line_number <= decoded_line;
                    parser_headers_debug <= parser_headers_debug + 1'b1;
                    line_valid <= (decoded_line < 720) &&
                        ((decoded_line == expected_line) || (decoded_line == 0));
                    if (!((decoded_line < 720) &&
                          ((decoded_line == expected_line) || (decoded_line == 0))))
                        parser_rejects_debug <= parser_rejects_debug + 1'b1;
                    pixel_x <= 0;
                    if (decoded_line == 0)
                        source_frame_count <= source_frame_count + 1'b1;
                    expected_line <= (decoded_line == 0) ?
                        16'd1 : (decoded_line + 1'b1);
                end else if ((camera_line_debug[13:12] == 2'd1 &&
                              camera_line_debug[11:0] >= 2) ||
                             (camera_line_debug[13:12] == 2'd3 &&
                              camera_line_debug[11:0] >= 2)) begin
                    if (!camera_line_debug[0]) begin
                        pixel_lo <= line_byte;
                    end else if (line_valid) begin
                        fifo_input <= {
                            (camera_line_debug[13:12] == 2'd1 &&
                             line_number == 0 && pixel_x == 0),
                            (camera_line_debug[13:12] == 2'd3 &&
                             pixel_x == 1279), line_byte, pixel_lo};
                        fifo_write <= 1;
                        pixel_x <= pixel_x + 1'b1;
                    end
                end
            end
        end
    end
endmodule
