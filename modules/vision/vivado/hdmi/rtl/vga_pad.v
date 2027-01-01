`timescale 1ns/1ps
// One 1280x480 frame in, one 1280x720 frame out. No source reads during padding.
module vga_pad (
(* X_INTERFACE_INFO="xilinx.com:signal:clock:1.0 clk CLK", X_INTERFACE_PARAMETER="ASSOCIATED_BUSIF S_AXIS:M_AXIS, ASSOCIATED_RESET resetn" *) input wire clk,
(* X_INTERFACE_INFO="xilinx.com:signal:reset:1.0 resetn RST", X_INTERFACE_PARAMETER="POLARITY ACTIVE_LOW" *) input wire resetn,
(* X_INTERFACE_INFO="xilinx.com:interface:axis:1.0 S_AXIS TDATA" *) input wire [15:0] s_data,
(* X_INTERFACE_INFO="xilinx.com:interface:axis:1.0 S_AXIS TVALID" *) input wire s_valid,
(* X_INTERFACE_INFO="xilinx.com:interface:axis:1.0 S_AXIS TREADY" *) output wire s_ready,
(* X_INTERFACE_INFO="xilinx.com:interface:axis:1.0 S_AXIS TUSER" *) input wire s_user,
(* X_INTERFACE_INFO="xilinx.com:interface:axis:1.0 S_AXIS TLAST" *) input wire s_last,
(* X_INTERFACE_INFO="xilinx.com:interface:axis:1.0 M_AXIS TDATA" *) output wire [15:0] m_data,
(* X_INTERFACE_INFO="xilinx.com:interface:axis:1.0 M_AXIS TVALID" *) output wire m_valid,
(* X_INTERFACE_INFO="xilinx.com:interface:axis:1.0 M_AXIS TREADY" *) input wire m_ready,
(* X_INTERFACE_INFO="xilinx.com:interface:axis:1.0 M_AXIS TUSER" *) output wire m_user,
(* X_INTERFACE_INFO="xilinx.com:interface:axis:1.0 M_AXIS TLAST" *) output wire m_last,
(* X_INTERFACE_INFO="xilinx.com:interface:axis:1.0 M_AXIS TKEEP" *) output wire [1:0] m_keep,
(* X_INTERFACE_INFO="xilinx.com:interface:axis:1.0 M_AXIS TSTRB" *) output wire [1:0] m_strb,
(* X_INTERFACE_INFO="xilinx.com:interface:axis:1.0 M_AXIS TID" *) output wire m_id,
(* X_INTERFACE_INFO="xilinx.com:interface:axis:1.0 M_AXIS TDEST" *) output wire m_dest
);
reg [10:0] x;
reg [9:0] y;
wire padding = y>=480;
assign s_ready=resetn && !padding && m_ready;
assign m_valid=resetn && (padding || s_valid);
assign m_data=padding ? 16'b0 : s_data;
assign m_user=!padding && s_user;
assign m_last=padding ? x==1279 : s_last;
assign m_keep=2'b11;
assign m_strb=2'b11;
assign m_id=0;
assign m_dest=0;
always @(posedge clk) begin
 if(!resetn) begin x<=0;y<=0;end
 else if(m_valid && m_ready) begin
  if(x==1279) begin x<=0;y<=y==719 ? 0 : y+1'b1;end
  else x<=x+1'b1;
 end
end
endmodule
