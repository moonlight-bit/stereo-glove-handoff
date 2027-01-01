"""Stage a separate RPS1 design. Adapted from barehand/pl/prepare.py."""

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
        """// Read-only RPS1 bitmap, valid after a completed capture and before rearm.
reg [8:0] rps_index;
wire [31:0] rps_result,rps_word,rps_counts;
rps_mask mask_tap(
 .clk(clk),.resetn(resetn),.fire(q_tvalid && q_tready),.sof(q_tuser),.eol(q_tlast),
 .pixel(q_tdata),.frame_id(capture_id),.rd_index(rps_index),.rd_word(rps_word),
 .result_id(rps_result),.counts(rps_counts));
wire [31:0] status_word=""",
    )
    rtl = replace(rtl, "sensor_config<=0;", "rps_index<=0;sensor_config<=0;")
    rtl = replace(
        rtl,
        "else case(aw_addr)",
        """else case(aw_addr)
    8'h8c: if(w_data<300) rps_index<=w_data[8:0]; else command_error<=1;""",
    )
    rtl = replace(
        rtl,
        "case(s_araddr)",
        """case(s_araddr)
    8'h80:r_data<=32'h52505331;
    8'h84:r_data<=rps_result;
    8'h88:r_data<=rps_counts;
    8'h8c:r_data<={23'b0,rps_index};
    8'h90:r_data<=rps_word;""",
    )
    (out / "marker_ingress_control_v2.v").write_text(rtl)
    (out / "rps_mask.v").write_text((src / "rps_mask.v").read_text())
    build = (vga / "build.tcl").read_text()
    build = replace(
        build,
        "set variant [file normalize [file dirname [info script]]]",
        """set rpsdir [file normalize [file dirname [info script]]]
set variant [file normalize [lindex $argv 0]]
set ::env(PIANO_J6_BUILD) [file join $rpsdir project]""",
    )
    build = replace(
        build,
        "[file join $variant marker_ingress_control_v2.v]",
        "[file join $rpsdir rps_mask.v] [file join $rpsdir marker_ingress_control_v2.v]",
    )
    build = replace(
        build,
        "source [file join $variant finish.tcl]",
        "source [file join $rpsdir finish.tcl]",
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
