"""Prepare an isolated J6 build. The original J6 sources stay untouched."""

import argparse
from pathlib import Path

src = Path(__file__).resolve().parent
repo = src.parents[2]
vga = repo / "modules/vision/vivado/vga60"


def replace(s, old, new):
    if s.count(old) != 1:
        raise RuntimeError("expected one J6 anchor: " + old)
    return s.replace(old, new)


def prepare(out):
    out.mkdir(exist_ok=False, parents=True)
    rtl = (vga / "marker_ingress_control_v2.v").read_text()
    rtl = replace(
        rtl,
        "wire [31:0] status_word=",
        """// Read-only BHN1 bitmap, valid after a completed capture and before rearm.
reg [8:0] bh_index;
wire [31:0] bh_result,bh_word,bh_counts;
bh_cnn neural(
 .clk(clk),.resetn(resetn),.fire(q_tvalid && q_tready),.sof(q_tuser),.eol(q_tlast),
 .pixel(q_tdata),.frame_id(capture_id),.rd_index(bh_index),.rd_word(bh_word),
 .result_id(bh_result),.counts(bh_counts));
wire [31:0] status_word=""",
    )
    rtl = replace(rtl, "sensor_config<=0;", "bh_index<=0;sensor_config<=0;")
    rtl = replace(
        rtl,
        "else case(aw_addr)",
        """else case(aw_addr)
    8'h8c: if(w_data<300) bh_index<=w_data[8:0]; else command_error<=1;""",
    )
    rtl = replace(
        rtl,
        "case(s_araddr)",
        """case(s_araddr)
    8'h80:r_data<=32'h42484e31;
    8'h84:r_data<=bh_result;
    8'h88:r_data<=bh_counts;
    8'h8c:r_data<={23'b0,bh_index};
    8'h90:r_data<=bh_word;""",
    )
    (out / "marker_ingress_control_v2.v").write_text(rtl)
    # Inline the generated constants so the BD out-of-context run also sees them.
    cnn = replace(
        (src / "bh_cnn.v").read_text(),
        '`include "bh_weights.vh"',
        (src / "bh_weights.vh").read_text(),
    )
    (out / "bh_cnn.v").write_text(cnn)
    build = (vga / "build.tcl").read_text()
    build = replace(
        build,
        "set variant [file normalize [file dirname [info script]]]",
        """set bhdir [file normalize [file dirname [info script]]]
set variant [file normalize [lindex $argv 0]]
set ::env(PIANO_J6_BUILD) [file join $bhdir project]""",
    )
    build = replace(
        build,
        "[file join $variant marker_ingress_control_v2.v]",
        "[file join $bhdir bh_cnn.v] [file join $bhdir marker_ingress_control_v2.v]",
    )
    build = replace(
        build,
        "source [file join $variant finish.tcl]",
        "source [file join $bhdir finish.tcl]",
    )
    (out / "build.tcl").write_text(build)
    finish = (vga / "finish.tcl").read_text()
    finish = replace(
        finish,
        "puts DOUBLEBUFFER_BUILD_PASS",
        "source [file join $variant pclk report_inputs.tcl]\nputs DOUBLEBUFFER_BUILD_PASS",
    )
    finish = replace(finish, "4 : 1", "1 : 1")
    (out / "finish.tcl").write_text(finish)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("out", type=Path)
    prepare(p.parse_args().out)
