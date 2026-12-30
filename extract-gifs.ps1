param(
  [Parameter(Mandatory=$true, Position=0)][string]$Video,
  [int]$Count = 12,
  [int]$GifSecs = 5,
  [int]$GifWidth = 640,
  [int]$Fps = 6,
  [double]$MaxMB = 4.5,
  [string]$OutDir = '',
  [string]$Times = '',
  [string]$Ffmpeg = ''
)
# extract-gifs.ps1 v3 - extract N keyframe GIFs + 1 watermark frame from (watermarked) video
# v3: auto-shrink levels to keep every GIF under MaxMB (forum upload limit is 4.88M)
# NOTE: keep this file ASCII-only (PS 5.1 reads UTF-8 as GBK; Chinese would break)
$ErrorActionPreference = 'Continue'
if ([string]::IsNullOrEmpty($Ffmpeg)) { $Ffmpeg = $env:LTX_FFMPEG }
if ([string]::IsNullOrEmpty($Ffmpeg)) { $Ffmpeg = 'C:/ffmpeg/bin/ffmpeg.exe' }
if (-not (Test-Path -LiteralPath $Video)) { Write-Output ('ERROR: video not found ' + $Video); exit 1 }
if ($OutDir -eq '') { $OutDir = [IO.Path]::GetDirectoryName($Video) }
New-Item -ItemType Directory -Force -Path $OutDir | Out-Null
$base = [IO.Path]::GetFileNameWithoutExtension($Video)
# duration via Shell COM (100ns units); avoid ffprobe pipe (sandbox restriction)
$dur = 0.0
try {
  $sh = New-Object -ComObject Shell.Application
  $folder = $sh.Namespace((Split-Path $Video))
  $fi = $folder.ParseName([IO.Path]::GetFileName($Video))
  $md = $fi.ExtendedProperty('System.Media.Duration')
  if ($md) { $dur = [double]$md / 10000000.0 }
} catch {}
if ($dur -le 0) { Write-Output ('ERROR: cannot read duration ' + $Video); exit 1 }
Write-Output ('duration: ' + [math]::Round($dur,1) + 's, gifs=' + $Count + ', maxMB=' + $MaxMB)
# evenly spread time points, avoid first/last 3%
$start = $dur * 0.03
$end = $dur * 0.97
$step = ($end - $start) / $Count
# optional explicit time points (comma separated seconds) - used by closeup mode
$timeList = @()
if ($Times -ne '') {
  foreach ($x in ($Times -split ',')) {
    $v = 0.0
    if ([double]::TryParse($x.Trim(), [ref]$v)) { $timeList += $v }
  }
}
if ($timeList.Count -gt 0) {
  $Count = $timeList.Count
  Write-Output ('using explicit times: ' + ($timeList -join ','))
}
# shrink levels: (width, seconds, fps, palette colors) - tried in order until <= MaxMB
$levels = @(
  @{ w = 640; sec = 5; fps = 6; colors = 96 },
  @{ w = 640; sec = 4; fps = 5; colors = 96 },
  @{ w = 640; sec = 4; fps = 4; colors = 64 },
  @{ w = 480; sec = 4; fps = 4; colors = 64 },
  @{ w = 480; sec = 3; fps = 3; colors = 64 }
)
$levels[0].w = $GifWidth
$levels[0].sec = $GifSecs
$levels[0].fps = $Fps
$gifs = @()
for ($i = 0; $i -lt $Count; $i++) {
  if ($timeList.Count -gt 0) { $t = $timeList[$i] } else { $t = $start + $step * $i + $step / 2 }
  $ts = [DateTime]::new(0).AddSeconds($t).ToString('HH_mm_ss')
  $out = Join-Path $OutDir (($i + 1).ToString() + '.gif')
  $made = $false
  $lvlIdx = 0
  foreach ($lv in $levels) {
    $vf = "fps=$($lv.fps),scale=$($lv.w):-1:flags=lanczos,split[a][b];[a]palettegen=max_colors=$($lv.colors)[p];[b][p]paletteuse=dither=bayer"
    if (Test-Path -LiteralPath $out) { Remove-Item -LiteralPath $out -Force }
    & $Ffmpeg -y -ss $t -t $lv.sec -i $Video -vf $vf -loop 0 $out
    if (Test-Path -LiteralPath $out) {
      $mb = (Get-Item -LiteralPath $out).Length / 1MB
      if ($mb -le $MaxMB) {
        $gifs += $out
        Write-Output ('  GIF ' + ($i+1) + '/' + $Count + ' ' + [IO.Path]::GetFileName($out) + ' @' + [math]::Round($t) + 's ' + [math]::Round($mb,2) + 'MB lvl' + $lvlIdx + ' (' + $lv.w + 'w/' + $lv.fps + 'fps/' + $lv.sec + 's/' + $lv.colors + 'c)')
        $made = $true
        break
      }
    }
    $lvlIdx++
  }
  if (-not $made) {
    if (Test-Path -LiteralPath $out) {
      $mb = (Get-Item -LiteralPath $out).Length / 1MB
      $gifs += $out
      Write-Output ('  GIF ' + ($i+1) + ' WARN still ' + [math]::Round($mb,2) + 'MB > ' + $MaxMB)
    } else {
      Write-Output ('  GIF ' + ($i+1) + ' FAILED to create')
    }
  }
}
# watermark frame (random single frame)
$rt = $start + (Get-Random -Minimum 0 -Maximum ([int]($end - $start)))
$wmOut = Join-Path $OutDir ($base + '_watermark.jpg')
& $Ffmpeg -y -ss $rt -i $Video -frames:v 1 -q:v 2 $wmOut
if (Test-Path -LiteralPath $wmOut) { Write-Output ('watermark img: ' + [IO.Path]::GetFileName($wmOut) + ' OK') } else { Write-Output 'watermark img: FAILED' }
Write-Output ('done: ' + $gifs.Count + ' gifs')
