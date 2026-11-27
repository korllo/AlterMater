Add-Type -AssemblyName System.Drawing
$ErrorActionPreference = "Stop"

$SIZE = 16
$ASC = 17
$CELL = 28
$MARGIN = 4

$root = $PSScriptRoot
$charsetPath = Join-Path $root "charset.json"
$outPath = Join-Path $root "glyphs.json"

$codes = Get-Content -Raw -Encoding UTF8 $charsetPath | ConvertFrom-Json
Write-Output ("charset: " + $codes.Count)

$cols = 96
$rows = [math]::Ceiling($codes.Count / $cols)
$W = $cols * $CELL
$H = $rows * $CELL
Write-Output ("atlas: {0} x {1}" -f $W, $H)

$bmp = New-Object System.Drawing.Bitmap($W, $H)
$g = [System.Drawing.Graphics]::FromImage($bmp)
$g.Clear([System.Drawing.Color]::White)
$g.TextRenderingHint = [System.Drawing.Text.TextRenderingHint]::AntiAliasGridFit
$g.SmoothingMode = [System.Drawing.Drawing2D.SmoothingMode]::AntiAlias
$g.PixelOffsetMode = [System.Drawing.Drawing2D.PixelOffsetMode]::HighQuality

$font = New-Object System.Drawing.Font("Microsoft YaHei", 16, [System.Drawing.FontStyle]::Regular, [System.Drawing.GraphicsUnit]::Pixel)
$fmt = [System.Drawing.StringFormat]::GenericTypographic
$fmt.FormatFlags = $fmt.FormatFlags -bor [System.Drawing.StringFormatFlags]::MeasureTrailingSpaces

$advs = New-Object 'double[]' $codes.Count
$i = 0
foreach ($code in $codes) {
    $ch = [char]$code
    $cx = ($i % $cols) * $CELL
    $cy = [math]::Floor($i / $cols) * $CELL
    $advs[$i] = $g.MeasureString($ch, $font, 200, $fmt).Width
    $g.DrawString($ch, $font, [System.Drawing.Brushes]::Black, $cx + $MARGIN, $cy, $fmt)
    $i++
    if (($i % 1000) -eq 0) { Write-Output ("  drawn $i") }
}
$g.Dispose()

$rect = New-Object System.Drawing.Rectangle(0, 0, $W, $H)
$data = $bmp.LockBits($rect, [System.Drawing.Imaging.ImageLockMode]::ReadOnly, [System.Drawing.Imaging.PixelFormat]::Format32bppArgb)
$stride = $data.Stride
$bytes = New-Object byte[] ($stride * $H)
[System.Runtime.InteropServices.Marshal]::Copy($data.Scan0, $bytes, 0, $bytes.Length)
$bmp.UnlockBits($data)
$bmp.Dispose()

$result = New-Object System.Collections.ArrayList
$i = 0
foreach ($code in $codes) {
    $cellX = ($i % $cols) * $CELL
    $cellY = [math]::Floor($i / $cols) * $CELL
    $baseY = $cellY + $ASC

    $minX = 9999; $minY = 9999; $maxX = -1; $maxY = -1
    for ($yy = 0; $yy -lt $CELL; $yy++) {
        $rowOff = ($cellY + $yy) * $stride
        for ($xx = 0; $xx -lt $CELL; $xx++) {
            $idx = $rowOff + ($cellX + $xx) * 4
            if ($bytes[$idx] -lt 250) {
                if ($xx -lt $minX) { $minX = $xx }
                if ($xx -gt $maxX) { $maxX = $xx }
                if ($yy -lt $minY) { $minY = $yy }
                if ($yy -gt $maxY) { $maxY = $yy }
            }
        }
    }

    if ($maxX -lt 0) {
        $w = 0; $h = 0; $dY = 0; $dX = 0; $b64 = ""
    } else {
        $w = $maxX - $minX + 1
        $h = $maxY - $minY + 1
        $dY = $baseY - ($cellY + $minY)
        $dX = $minX - $MARGIN
        $buf = New-Object byte[] ($w * $h)
        $k = 0
        for ($yy = 0; $yy -lt $h; $yy++) {
            $rowOff = ($cellY + $minY + $yy) * $stride
            for ($xx = 0; $xx -lt $w; $xx++) {
                $idx = $rowOff + ($cellX + $minX + $xx) * 4
                $buf[$k] = [byte](255 - $bytes[$idx])
                $k++
            }
        }
        $b64 = [System.Convert]::ToBase64String($buf)
    }

    [void]$result.Add(@($code, [math]::Round($advs[$i]), $w, $h, $dY, $dX, $b64))
    $i++
}

$json = ConvertTo-Json $result -Compress -Depth 4
[System.IO.File]::WriteAllText($outPath, $json, [System.Text.Encoding]::ASCII)
Write-Output ("saved " + $result.Count + " glyphs")
Write-Output ("json size MB: " + [math]::Round((Get-Item $outPath).Length / 1MB, 2))
