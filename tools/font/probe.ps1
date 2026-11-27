Add-Type -AssemblyName System.Drawing
$ErrorActionPreference = "Stop"

$out = "D:\开发资料\tfx1\tools\font\glyphs_test.json"
$size = 20
$ascent = 16

$font = New-Object System.Drawing.Font("Microsoft YaHei", $size, [System.Drawing.FontStyle]::Regular, [System.Drawing.GraphicsUnit]::Pixel)
$fmt = [System.Drawing.StringFormat]::GenericTypographic
$fmt.FormatFlags = $fmt.FormatFlags -bor [System.Drawing.StringFormatFlags]::MeasureTrailingSpaces

$codes = @(0x41, 0x30, 0x38, 0x5E74, 0x6708, 0x65E5, 0x5468, 0x6E7F, 0x5EA6, 0x20, 0xB0, 0x2F, 0x25, 0x4E2D, 0x6587)

$list = @()
foreach ($code in $codes) {
    $ch = [char]$code
    $bmp = New-Object System.Drawing.Bitmap(64, 64)
    $g = [System.Drawing.Graphics]::FromImage($bmp)
    $g.Clear([System.Drawing.Color]::White)
    $g.TextRenderingHint = [System.Drawing.Text.TextRenderingHint]::AntiAliasGridFit
    $g.SmoothingMode = [System.Drawing.Drawing2D.SmoothingMode]::AntiAlias

    $adv = $g.MeasureString($ch, $font, 1000, $fmt).Width
    $baselineY = $ascent + 2
    $drawX = 10
    $g.DrawString($ch, $font, [System.Drawing.Brushes]::Black, $drawX, $baselineY, $fmt)
    $g.Dispose()

    $minX = 64; $minY = 64; $maxX = -1; $maxY = -1
    for ($y = 0; $y -lt 64; $y++) {
        for ($x = 0; $x -lt 64; $x++) {
            if ($bmp.GetPixel($x, $y).R -lt 250) {
                if ($x -lt $minX) { $minX = $x }
                if ($x -gt $maxX) { $maxX = $x }
                if ($y -lt $minY) { $minY = $y }
                if ($y -gt $maxY) { $maxY = $y }
            }
        }
    }
    $bmp.Dispose()

    if ($maxX -lt 0) {
        $w = 0; $h = 0; $dY = 0; $dX = 0
    } else {
        $w = $maxX - $minX + 1
        $h = $maxY - $minY + 1
        $dY = $baselineY - $minY
        $dX = $minX - $drawX
    }

    $list += [pscustomobject]@{ code = $code; adv = [math]::Round($adv, 1); w = $w; h = $h; dY = $dY; dX = $dX }
}

$list | ConvertTo-Json -Compress | Out-File -FilePath $out -Encoding ascii
Write-Output ("rendered " + $list.Count + " glyphs")
$list | Format-Table -AutoSize | Out-String -Width 80
