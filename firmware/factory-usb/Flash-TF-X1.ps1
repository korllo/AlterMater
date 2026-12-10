param(
    [ValidatePattern('^COM[1-9][0-9]*$')]
    [string]$Port,
    [switch]$ProbeOnly,
    [switch]$Clean
)

$ErrorActionPreference = 'Stop'
$flashBytes = 8MB
$flasher = Join-Path $PSScriptRoot 'esptool.exe'
$image = Join-Path $PSScriptRoot 'TFX1-Factory.bin'
$manifest = Get-Content -Raw -LiteralPath (Join-Path $PSScriptRoot 'manifest.json') | ConvertFrom-Json

function Invoke-Flasher {
    param([string[]]$Arguments, [switch]$Capture)
    $ErrorActionPreference = 'Continue'
    if ($Capture) {
        $lines = & $flasher @Arguments 2>&1 | ForEach-Object { $_.ToString() }
        $code = $LASTEXITCODE
        $lines | ForEach-Object { Write-Host $_ }
        if ($code -ne 0) { throw "esptool stopped with exit code $code." }
        return $lines -join "`n"
    }
    & $flasher @Arguments
    if ($LASTEXITCODE -ne 0) { throw "esptool stopped with exit code $LASTEXITCODE." }
}

function Select-TFX1Port {
    param([string]$Requested)
    $ports = @([System.IO.Ports.SerialPort]::GetPortNames() | Sort-Object -Unique)
    if ($Requested) {
        if ($ports -notcontains $Requested) { throw "The selected port $Requested is not connected." }
        return $Requested
    }
    if ($ports.Count -eq 0) { throw 'No COM port found. Connect the display with a USB data cable or enter ROM download mode.' }
    if ($ports.Count -eq 1) { return $ports[0] }
    $devices = @()
    if (Get-Command Get-CimInstance -ErrorAction SilentlyContinue) {
        $devices = @(Get-CimInstance Win32_PnPEntity -Filter "PNPClass='Ports'" -ErrorAction SilentlyContinue)
    }
    $native = @($devices | ForEach-Object {
        if ($_.PNPDeviceID -match '^USB\\VID_303A&PID_1001' -and $_.Name -match '\((COM[1-9][0-9]*)\)$') {
            if ($ports -contains $Matches[1]) { $Matches[1] }
        }
    } | Sort-Object -Unique)
    if ($native.Count -eq 1) { return $native[0] }
    $choice = (Read-Host ('Select the TF-X1 COM port (' + ($ports -join ', ') + ')')).Trim().ToUpperInvariant()
    if ($ports -notcontains $choice) { throw 'Select one of the listed COM ports.' }
    return $choice
}

function Get-Sha256 {
    param([string]$Path)
    $sha = [System.Security.Cryptography.SHA256]::Create()
    $file = [IO.File]::OpenRead($Path)
    try { return [BitConverter]::ToString($sha.ComputeHash($file)).Replace('-', '').ToLowerInvariant() }
    finally { $file.Dispose(); $sha.Dispose() }
}

function Test-TFX1Backup {
    param([byte[]]$Bytes)
    $sha = [System.Security.Cryptography.SHA256]::Create()
    try {
        $partitionHash = [BitConverter]::ToString($sha.ComputeHash($Bytes, 0x8000, 0xC00)).Replace('-', '').ToLowerInvariant()
    } finally { $sha.Dispose() }
    if ($partitionHash -ne $manifest.partition_sha256) { return $false }
    foreach ($offset in @(0x10000, 0x340000)) {
        if ($Bytes[$offset] -eq 0xE9 -and $Bytes[$offset + 12] -eq 9 -and $Bytes[$offset + 13] -eq 0) {
            $app = [Text.Encoding]::ASCII.GetString($Bytes, $offset, 0x330000)
            if ($app -cmatch 'TFX1_RELEASE=tfx1-[0-9]+\.[0-9]+\.[0-9]+\x00') { return $true }
        }
    }
    return $false
}

$privateImage = $null
$releaseRom = $false
try {
    Write-Host "TF-X1 USB Firmware Installer  $($manifest.version)"
    Write-Host 'Please connect one TF-X1 using a USB data cable. Close any serial monitor.'
    if ((Get-Item -LiteralPath $image).Length -ne $flashBytes -or
        (Get-Sha256 $image) -ne $manifest.image_sha256) {
        throw 'The factory image is incomplete or was modified. Extract a fresh copy of the package.'
    }
    if ((Get-Sha256 $flasher) -ne $manifest.esptool_sha256) {
        throw 'The esptool executable does not match this package.'
    }
    $selected = Select-TFX1Port $Port
    $reset = 'usb-reset'
    if ($Port) { $reset = 'default-reset' }
    $deviceArgs = @('--chip','esp32s3','--port',$selected,'--connect-attempts','3')
    try {
        $security = Invoke-Flasher ($deviceArgs + @('--before',$reset,'--after','no-reset','--no-stub','get-security-info')) -Capture
    } catch {
        Write-Host 'Trying the current ROM download session...'
        $reset = 'no-reset'
        $security = Invoke-Flasher ($deviceArgs + @('--before',$reset,'--after','no-reset','--no-stub','get-security-info')) -Capture
    }
    $readArgs = $deviceArgs + @('--before',$reset,'--after','no-reset')
    $resetArgs = $deviceArgs + @('--before',$reset,'--after','hard-reset')
    $releaseRom = $true
    if ($security -notmatch '(?m)^Secure Boot:\s+Disabled\s*$' -or
        $security -notmatch '(?m)^Flash Encryption:\s+Disabled\s*$' -or
        $security -notmatch '(?m)^Flags:\s+0x([0-9a-f]{8})\b' -or
        ([Convert]::ToUInt32($Matches[1], 16) -band 4)) {
        throw 'The chip has security settings incompatible with this USB image.'
    }
    $identity = Invoke-Flasher ($readArgs + @('--no-stub','flash-id')) -Capture
    if ($identity -notmatch '(?m)Detected flash size:\s*8\s*MB\b' -or
        $identity -notmatch 'Embedded PSRAM 8MB' -or
        $identity -notmatch '(?m)^MAC:\s*((?:[0-9a-f]{2}:){5}[0-9a-f]{2})\s*$') {
        throw 'This board does not match the TF-X1 ESP32-S3 with 8 MB flash and 8 MB PSRAM.'
    }
    $mac = $Matches[1].ToUpperInvariant()
    Write-Host "Checked $selected ($mac)."
    if ($ProbeOnly) {
        Write-Host 'Detection passed. Probe mode leaves flash contents untouched.'
        exit 0
    }
    Write-Host 'The installer backs up the old flash, then replaces the bootloader, partition table and firmware.'
    if ($Clean) { Write-Host 'Clean mode erases Wi-Fi settings and the device credential.' }
    else { Write-Host 'Settings and the credential are kept when this is a recognized TF-X1 installation.' }
    if ((Read-Host 'Type FLASH (any case) to replace the connected TF-X1 firmware').Trim() -ne 'FLASH') {
        Write-Host 'Canceled before writing flash.'
        exit 0
    }
    $backupDir = Join-Path ([Environment]::GetFolderPath('LocalApplicationData')) 'AlterMater\TF-X1\Backups'
    New-Item -ItemType Directory -Force -Path $backupDir | Out-Null
    $backup = Join-Path $backupDir ("TFX1-" + $mac.Replace(':','') + "-" + (Get-Date -Format 'yyyyMMdd-HHmmss-fff') + ".bin")
    Write-Host 'Backing up the entire original flash. Keep the USB cable connected.'
    Invoke-Flasher ($readArgs + @('--baud','460800','read-flash','0','0x800000',$backup))
    if ((Get-Item -LiteralPath $backup).Length -ne $flashBytes) { throw 'The flash backup is incomplete. No firmware was written.' }
    Write-Host "Backup saved on this PC at $backup"
    $previous = [IO.File]::ReadAllBytes($backup)
    $target = $image
    if (!$Clean -and (Test-TFX1Backup $previous)) {
        $target = Join-Path $backupDir ([IO.Path]::GetRandomFileName() + '.bin')
        $privateImage = $target
        $contents = [IO.File]::ReadAllBytes($image)
        [Array]::Copy($previous, 0x9000, $contents, 0x9000, 0x5000)
        [IO.File]::WriteAllBytes($target, $contents)
        Write-Host 'Recognized TF-X1 settings and device credential will be kept.'
    } else {
        Write-Host 'The new image starts with empty settings. A device without a factory credential needs factory enrollment for cloud features.'
    }
    $connected = Invoke-Flasher ($readArgs + @('--no-stub','read-mac')) -Capture
    if ($connected -notmatch "(?im)^MAC:\s*$([Regex]::Escape($mac))\s*$") {
        throw 'The connected board changed after the backup. Reconnect the same display.'
    }
    Write-Host "Writing $($manifest.version). Keep the USB cable connected until verification finishes."
    $releaseRom = $false
    Invoke-Flasher ($resetArgs + @('--baud','460800','write-flash','--flash-mode','keep','--flash-size','keep','--flash-freq','keep','0x0',$target))
    Write-Host 'Flash write and esptool checksum verification succeeded.'
    Write-Host 'Wait for the TF-X1 screen. If you manually held BOOT, release it and reconnect USB to start normally.'
    exit 0
} catch {
    Write-Host $_.Exception.Message -ForegroundColor Red
    Write-Host 'Close serial apps, use a data cable, re-enter ROM download mode if needed, then rerun this installer.'
    exit 1
} finally {
    if ($releaseRom) {
        try { Invoke-Flasher ($resetArgs + @('--no-stub','read-mac')) -Capture | Out-Null }
        catch { Write-Host 'Reconnect USB to leave ROM download mode.' }
    }
    if ($privateImage -and (Test-Path -LiteralPath $privateImage)) { Remove-Item -LiteralPath $privateImage -Force }
}
