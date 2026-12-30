param(
  [Parameter(Mandatory=$true, Position=0)][string]$Video,
  [string]$OutputDir = '',
  [string]$Logo = '',
  [string]$OutputDirB64 = '',
  [string]$LogoB64 = '',
  [int]$Bitrate = 8000,
  [int]$SwapSec = 1800,
  [double]$ScalePct = 0.47,
  [int]$Upscale1080 = 0,
  [string]$Ffmpeg = ''
)
# Chinese args arrive garbled when passed through PowerShell 5.1 command line.
# Python sends UTF-8 bytes base64-encoded; decode them here to get the real path.
if (-not [string]::IsNullOrEmpty($OutputDirB64)) {
  $OutputDir = [Text.Encoding]::UTF8.GetString([Convert]::FromBase64String($OutputDirB64))
}
if (-not [string]::IsNullOrEmpty($LogoB64)) {
  $Logo = [Text.Encoding]::UTF8.GetString([Convert]::FromBase64String($LogoB64))
}
#   LOGO overlay, width = 20% of the video width, alternating top-left / bottom-right
#   every SwapSec seconds (default 1800 = 30min), H.264 NVENC at a flat bitrate.
#   Output: <OutputDir>/www.98T.la@<name>_wm.mp4
#
# ============================================================================
# THIS FILE MUST STAY PURE ASCII (7-bit).
#   Windows PowerShell 5.1 decodes a BOM-less script with the ANSI code page
#   (GBK on zh-CN). A Chinese comment with an odd byte length swallows the line
#   break that ends it and silently comments out the NEXT line of code.
#   All Chinese text/paths arrive as arguments from the Python side.
# ============================================================================
$ErrorActionPreference = 'Continue'
# ffmpeg path: param > env LTX_FFMPEG > default
if ([string]::IsNullOrEmpty($Ffmpeg)) { $Ffmpeg = $env:LTX_FFMPEG }
if ([string]::IsNullOrEmpty($Ffmpeg)) { $Ffmpeg = 'C:/ffmpeg/bin/ffmpeg.exe' }

$wmFolder = [string]([char]0x6C34) + [char]0x5370 + [char]0x538B + [char]0x5236
if ([string]::IsNullOrEmpty($OutputDir)) { $OutputDir = Join-Path $PSScriptRoot $wmFolder }
if ([string]::IsNullOrEmpty($Logo)) { Write-Output 'ERROR logo-missing: (empty)'; exit 1 }

if (-not (Test-Path -LiteralPath $Video)) { Write-Output ('ERROR video-not-found: ' + $Video); exit 1 }
if (-not (Test-Path -LiteralPath $Logo)) { Write-Output ('ERROR logo-missing: ' + $Logo); exit 1 }
if (-not (Test-Path -LiteralPath $OutputDir)) { New-Item -ItemType Directory -Force -Path $OutputDir | Out-Null }

$name = [IO.Path]::GetFileNameWithoutExtension($Video)
if ($name -like 'www.98T.la@*') { $name = $name.Substring(11) }
if ($name -like '*_wm') { $name = $name.Substring(0, $name.Length - 3) }
$out = Join-Path $OutputDir ('www.98T.la@' + $name + '_wm.mp4')

$sw = [int]$SwapSec
if ($sw -le 0) { $sw = 1800 }
$scale = [double]$ScalePct
if ($scale -le 0 -or $scale -gt 1) { $scale = 0.47 }
$scaleArg = ('{0:0.####}' -f $scale)
$br = [int]$Bitrate
if ($br -le 0) { $br = 8000 }
$buf = $br * 2
$bArg = '' + $br + 'k'
$mArg = '' + $br + 'k'
$bufArg = '' + $buf + 'k'

# Scale = ScalePct of the LOGO FILE, exactly like the official forum batch
# Official forum batch (98tang_new_spec.bat) uses WM_SCALE=0.47 on the 820x220 logo -> 385x103,
# i.e. about 20% of a 1920 frame. This matches the official tool exactly.
#
# The scale runs in an independent filter chain [1:v] ... [wm]. Do NOT use
# scale2ref here: ffmpeg 7+ auto-swaps its inputs unless the link order is the
# fragile [0:v][1:v], otherwise the VIDEO gets scaled down to 385x103 and the
# full-size logo is overlaid on top. Overlay then auto-inserts the needed
# scaler/format conversion, which is plain, deterministic and fast.
$upscale = ([int]$Upscale1080 -eq 1)
$srcLabel = '0:v'
$fc = ''
if ($upscale) {
  # 720P base -> direct stretch to 1920x1080 (LTX rule allows 720P base stretched to 1K).
  # Only upscale when source height < 1080; keep 1080P/2K/4K untouched.
  $fc = "[0:v]scale=w='if(lt(ih,1080),1920,iw)':h='if(lt(ih,1080),1080,ih)':flags=lanczos,setsar=1[src];"
  $srcLabel = 'src'
}
$fc += '[1:v]scale=iw*' + $scaleArg + ':ih*' + $scaleArg + ':flags=lanczos[wm];' +
      '[' + $srcLabel + '][wm]overlay=' +
      "x='if(eq(mod(floor(t/$sw),2),0),0,main_w-overlay_w)':" +
      "y='if(eq(mod(floor(t/$sw),2),0),0,main_h-overlay_h)':eval=frame[v]"

Write-Output ('Processing: ' + $Video)
Write-Output ('Logo: ' + $Logo)
Write-Output ('Swap every: ' + $sw + ' s, scale: ' + $scaleArg + ', upscale1080: ' + $upscale)
Write-Output ('Output dir: ' + $OutputDir)
Write-Output ('Output: ' + $out)

# Same encoder settings as the official batch (h264_nvenc p5 / CBR 8000k / bufsize 2x),
# but WITHOUT -loop 1 + -shortest: a looping still frame forces the timeline to be
# recalculated and silently drops the last frame(s) (300 -> 295 in tests). The PNG
# is a single-frame input, so overlay simply repeats it for the whole clip.
& $Ffmpeg -y -ignore_editlist 1 -hwaccel cuda -i $Video -i $Logo -filter_complex $fc -map '[v]' -map '0:a?' -c:v h264_nvenc -preset p5 -b:v $bArg -maxrate $mArg -bufsize $bufArg -pix_fmt yuv420p -c:a copy -movflags +faststart $out

if ($LASTEXITCODE -eq 0 -and (Test-Path -LiteralPath $out)) {
  Write-Output ('OK ' + $out + ' ' + [math]::Round((Get-Item -LiteralPath $out).Length / 1MB, 1) + 'MB')
} else {
  Write-Output ('FAILED rc=' + $LASTEXITCODE)
  exit 1
}
