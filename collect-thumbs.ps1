# collect-thumbs.ps1 - move PotPlayer thumbnails into the material folder.
# Usage: let PotPlayer create thumbnails (it writes <video>.mp4.jpg next to the video
# in the watermark dir), then run this script.
#
# KEEP THIS FILE PURE ASCII (7-bit) - DO NOT ADD CHINESE HERE.
#   PowerShell 5.1 decodes a BOM-less script with the ANSI code page (GBK on zh-CN).
#   A Chinese comment whose byte length is odd then swallows the newline that ends it,
#   silently turning the NEXT line of code into part of that comment. That is how the
#   '$thumbs = Get-ChildItem ...' line below used to be disabled, which made this whole
#   script a no-op: it always reported "0 moved, 0 skipped" and did nothing.
#   Chinese folder/file names are assembled from code points instead.
param(
  [string]$MaterialDir = '',
  [string]$WmDir = ''
)
$ErrorActionPreference = 'Continue'

# shui yin ya zhi / su cai wen jian jia / suo lue tu
$wmFolder = [string]([char]0x6C34) + [char]0x5370 + [char]0x538B + [char]0x5236
$matName = [string]([char]0x7D20) + [char]0x6750 + [char]0x6587 + [char]0x4EF6 + [char]0x5939
$thumbName = '2-PotPlayer' + [char]0x7F29 + [char]0x7565 + [char]0x56FE + '.jpg'

if ([string]::IsNullOrEmpty($WmDir)) { $WmDir = Join-Path $PSScriptRoot $wmFolder }
if ([string]::IsNullOrEmpty($MaterialDir)) { $MaterialDir = Join-Path $PSScriptRoot $matName }
$materialDir = $MaterialDir
if (-not ($materialDir -match '^[A-Za-z]:')) { $materialDir = Join-Path (Get-Location) $materialDir }
if (-not (Test-Path -LiteralPath $WmDir)) { Write-Output ('ERROR watermark-dir-missing: ' + $WmDir); exit 1 }

# PotPlayer thumbnails are named '<video name>.jpg'
$thumbs = @(Get-ChildItem -LiteralPath $WmDir -Filter '*.mp4.jpg' -ErrorAction SilentlyContinue)
Write-Output ('Found ' + $thumbs.Count + ' thumbnail(s) in ' + $WmDir)
$done = 0; $fail = 0
foreach ($t in $thumbs) {
  # extract the code from the file name: WWW.98T.LA@ADN-188_jasna-U.mp4.jpg -> ADN-188
  $name = $t.BaseName
  $m = [regex]::Match($name, '([A-Z0-9]{2,8}-\d{2,6})')
  if ($m.Success) {
    $code = $m.Groups[1].Value.ToUpper()
    $destDir = Join-Path $materialDir $code
    if (Test-Path -LiteralPath $destDir) {
      $dest = Join-Path $destDir $thumbName
      # move (rename) into the material folder; the watermark dir keeps no copy
      Move-Item -LiteralPath $t.FullName $dest -Force
      Write-Output ('MOVED ' + $code + ' -> ' + $dest)
      $done++
    } else { Write-Output ('SKIP dir-missing ' + $code); $fail++ }
  } else { Write-Output ('SKIP code-not-found ' + $t.Name); $fail++ }
}
Write-Output ('DONE moved=' + $done + ' skipped=' + $fail)
