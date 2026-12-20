# Launch from a Vivado shell. No board or open project required.
$ErrorActionPreference = 'Stop'
$bin = Split-Path (Get-Command xvlog.bat).Source
$glbl = Join-Path (Split-Path $bin) 'data/verilog/src/glbl.v'
$out = Join-Path $PSScriptRoot 'build/sim'
New-Item -Path $out -ItemType Directory -Force | Out-Null
Push-Location $out
try {
    $cases = @(
        @('display_lite/hdmi_status_cdc', 'HDMI STATUS CDC PASS'),
        @('rtl/vga_pad', 'VGA_PAD_PASS'),
        @('display_lite/hdmi_720p_lite', 'HDMI LITE RTL PASS')
    )
    foreach ($case in $cases) {
        $module = Join-Path $PSScriptRoot $case[0]
        $top = 'tb_' + (Split-Path $module -Leaf)
        $tb = Join-Path (Split-Path $module) "$top.sv"
        & "$bin/xvlog.bat" --sv "$module.v" $tb $glbl
        if ($LASTEXITCODE) { throw "$top compilation failed" }
        & "$bin/xelab.bat" $top glbl -L xpm -L unisims_ver -s "${top}_sim"
        if ($LASTEXITCODE) { throw "$top elaboration failed" }
        & "$bin/xsim.bat" "${top}_sim" -runall -log "$top.log"
        if ($LASTEXITCODE -or !(Select-String -LiteralPath "$top.log" -SimpleMatch $case[1] -Quiet)) {
            throw "$top did not pass"
        }
    }
} finally { Pop-Location }
