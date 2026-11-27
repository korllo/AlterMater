Add-Type -AssemblyName System.Drawing
$ErrorActionPreference = "Stop"

$size = 20
$font = New-Object System.Drawing.Font("Microsoft YaHei", $size, [System.Drawing.FontStyle]::Regular, [System.Drawing.GraphicsUnit]::Pixel)
$fam = $font.FontFamily
$style = $font.Style
$em = $fam.GetEmHeight($style)
$ca = $fam.GetCellAscent($style)
$cd = $fam.GetCellDescent($style)

$ascPx = $size * $ca / $em
$descPx = $size * $cd / $em
$linePx = $size * $fam.GetLineSpacing($style) / $em

Write-Output ("Em=$em CellAsc=$ca CellDesc=$cd")
Write-Output ("size=$size  ascentPx={0:N1} descentPx={1:N1} lineSpacingPx={2:N1}" -f $ascPx, $descPx, $linePx)
Write-Output ("font.Height={0} font.Size={1}" -f $font.Height, $font.Size)
