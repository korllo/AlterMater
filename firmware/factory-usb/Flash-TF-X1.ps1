param(
    [ValidatePattern('^COM[1-9][0-9]*$')]
    [string]$Port,
    [switch]$ProbeOnly,
    [switch]$VerifyOnly,
    [switch]$Clean
)

$ErrorActionPreference = 'Stop'
$flashBytes = 8MB
$flasher = Join-Path $PSScriptRoot 'esptool.exe'
$image = Join-Path $PSScriptRoot 'TFX1-Factory.bin'
if ([IO.Path]::GetPathRoot($PSScriptRoot) -eq 'C:\') {
    Write-Host 'Extract this package to a writable folder on D: or another non-C: drive, then run it again.' -ForegroundColor Yellow
    exit 1
}
$logPath = Join-Path $PSScriptRoot ("TFX1-flash-$(Get-Date -Format 'yyyyMMdd-HHmmss-fff')-$PID.log")
$runtimeDir = Join-Path $PSScriptRoot ('.tfx1-runtime-' + [Guid]::NewGuid().ToString('N'))
$stallSeconds = 30
$progressPattern = '^\s*(?:Reading from|Writing at)\s+0x[0-9a-f]+\s+\[[^\]]*\]\s*([0-9]+)(?:\.[0-9]+)?%\s+([0-9]+)/[0-9]+\s+bytes\b'
try {
    $logStream = [IO.StreamWriter]::new($logPath, $false, [Text.UTF8Encoding]::new($false))
    $logStream.AutoFlush = $true
} catch {
    Write-Host "Cannot save the log in the package folder. Extract to a writable folder and try again." -ForegroundColor Red
    exit 1
}

function Write-FlashLog {
    param([string]$Message)
    $logStream.WriteLine(('[{0:yyyy-MM-dd HH:mm:ss.fff zzz}] {1}' -f [DateTimeOffset]::Now, $Message))
}

function Write-FlashMessage {
    param([string]$Message, [ConsoleColor]$Color = [ConsoleColor]::Gray)
    Write-FlashLog $Message
    Write-Host $Message -ForegroundColor $Color
}

function Show-FlashDiagnostics {
    param([string]$Reason)
    Write-FlashMessage $Reason Yellow
    $recent = @(Get-Content -LiteralPath $logPath -Tail 35)
    $lastTransfer = $null
    foreach ($line in $recent) {
        if ($line -match '\]\s+(Reading from|Writing at)\s+0x') { $lastTransfer = $line }
        elseif ($line -notmatch '\]\s*$') { Write-Host $line }
    }
    if ($lastTransfer) { Write-Host $lastTransfer }
    Write-Host "Full log: $logPath"
}

function Invoke-Flasher {
    param([string[]]$Arguments, [switch]$Capture, [string]$Activity)

    $lines = [Collections.Generic.List[string]]::new()
    Write-FlashLog ("esptool " + ($Arguments -join ' '))
    [void][IO.Directory]::CreateDirectory($runtimeDir)
    $start = [Diagnostics.ProcessStartInfo]::new()
    $start.FileName = $flasher
    $start.WorkingDirectory = $PSScriptRoot
    $start.Arguments = ($Arguments | ForEach-Object {
        if ($_ -match '"') { throw 'A flasher argument contains an invalid double quote.' }
        if (!$_ -or $_ -match '\s') { '"' + ($_ -replace '(\\+)$', '$1$1') + '"' } else { $_ }
    }) -join ' '
    $start.UseShellExecute = $false
    $start.CreateNoWindow = $true
    $start.RedirectStandardOutput = $true
    $start.RedirectStandardError = $true
    $start.EnvironmentVariables['TEMP'] = $runtimeDir
    $start.EnvironmentVariables['TMP'] = $runtimeDir
    $start.EnvironmentVariables['NO_COLOR'] = '1'
    $process = [Diagnostics.Process]::new()
    $process.StartInfo = $start
    $launched = $false
    $clock = [Diagnostics.Stopwatch]::StartNew()
    $lastAdvance = 0.0
    $lastBytes = -1L
    $lastPercent = -1
    $shownPercent = -1
    $diagnosticsShown = $false
    $progressId = 1
    if ($Activity) { Write-FlashMessage "$Activity..." }
    try {
        $launched = $process.Start()
        if (!$launched) { throw 'Could not start esptool.' }
        $readers = @($process.StandardOutput, $process.StandardError)
        $reads = @($readers[0].ReadLineAsync(), $readers[1].ReadLineAsync())
        while ($reads[0] -or $reads[1] -or !$process.HasExited) {
            $pending = @($reads | Where-Object { $null -ne $_ })
            if ($pending.Count) { [void][Threading.Tasks.Task]::WaitAny([Threading.Tasks.Task[]]$pending, 200) }
            else { [void]$process.WaitForExit(200) }
            for ($i = 0; $i -lt $readers.Count; $i++) {
                if (!$reads[$i] -or !$reads[$i].IsCompleted) { continue }
                $line = $reads[$i].Result
                $reads[$i] = if ($null -ne $line) { $readers[$i].ReadLineAsync() }
                if ($null -eq $line) { continue }
                $line = [Regex]::Replace($line, ('{0}\[[0-?]*[ -/]*[@-~]' -f [char]27), '')
                if ($line.Length) { Write-FlashLog $line }
                if ($Capture) { $lines.Add($line) }
                if ($Activity -and $line -match $progressPattern) {
                    $percent = [int]$Matches[1]
                    $bytes = [long]$Matches[2]
                    if ($bytes -gt $lastBytes) {
                        $lastBytes = $bytes
                        $lastAdvance = $clock.Elapsed.TotalSeconds
                    }
                    if ($percent -gt $lastPercent -and $percent -le 100) { $lastPercent = $percent }
                }
            }
            if ($Activity -and $lastPercent -gt $shownPercent) {
                if ([Console]::IsOutputRedirected) {
                    $milestone = [int]([Math]::Floor($lastPercent / 10) * 10)
                    if ($milestone -gt $shownPercent) {
                        Write-Host "$Activity $milestone%"
                        $shownPercent = $milestone
                    }
                } else {
                    Write-Progress -Id $progressId -Activity $Activity -Status "$lastPercent%" -PercentComplete $lastPercent
                    $shownPercent = $lastPercent
                }
            }
            if (!$process.HasExited -and !$diagnosticsShown -and $clock.Elapsed.TotalSeconds - $lastAdvance -ge $stallSeconds) {
                if ($Activity) { Write-Progress -Id $progressId -Activity $Activity -Completed }
                $stage = if ($Activity) { $Activity } else { 'USB command' }
                Show-FlashDiagnostics "$stage has not reported progress for $stallSeconds seconds. Keep the cable connected while it responds."
                $diagnosticsShown = $true
                $shownPercent = -1
            }
        }
        $code = $process.ExitCode
        Write-FlashLog "esptool exit code: $code"
        if ($code -ne 0) { throw "esptool stopped with exit code $code." }
        if ($Activity) { Write-FlashMessage "$Activity complete." }
        if ($Capture) { return $lines -join [Environment]::NewLine }
    } finally {
        if ($Activity) { Write-Progress -Id $progressId -Activity $Activity -Completed }
        if ($launched -and !$process.HasExited) {
            $process.Kill()
            [void]$process.WaitForExit(2000)
        }
        $process.Dispose()
    }
}


function Select-TFX1Port {
    param([string]$Requested, [string[]]$NativePorts)
    $ports = @([System.IO.Ports.SerialPort]::GetPortNames() | Sort-Object -Unique)
    if ($Requested) {
        if ($ports -notcontains $Requested) { throw "The selected port $Requested is not connected." }
        return $Requested
    }
    if ($ports.Count -eq 0) { throw 'No COM port found. Connect the display with a USB data cable or enter ROM download mode.' }
    if ($ports.Count -eq 1) { return $ports[0] }
    $native = @($NativePorts | Where-Object { $ports -contains $_ } | Sort-Object -Unique)
    if ($native.Count -eq 1) { return $native[0] }
    $choice = (Read-Host ('Select the TF-X1 COM port (' + ($ports -join ', ') + ')')).Trim().ToUpperInvariant()
    if ($ports -notcontains $choice) { throw 'Select one of the listed COM ports.' }
    return $choice
}

function Get-TFX1NativePorts {
    if (!(Get-Command Get-CimInstance -ErrorAction SilentlyContinue)) { return }
    Get-CimInstance Win32_PnPEntity -Filter "PNPClass='Ports'" -ErrorAction SilentlyContinue |
        ForEach-Object {
            if ($_.PNPDeviceID -match '^USB\\VID_303A&PID_1001' -and $_.Name -match '\((COM[1-9][0-9]*)\)$') {
                $Matches[1]
            }
        } | Sort-Object -Unique
}

function Get-TFX1ApplicationResetModes {
    param([string]$Reset, [bool]$UsbSerialJtag)
    if (!$UsbSerialJtag) { return 'hard-reset' }
    if ($Reset -eq 'no-reset') { return @('watchdog-reset', 'hard-reset') }
    return @('hard-reset', 'watchdog-reset')
}

function Reset-TFX1ToApplication {
    param([string[]]$DeviceArgs, [string]$Reset, [string]$Mode)
    Write-FlashLog "Restarting the display with $Mode."
    try {
        Invoke-Flasher ($DeviceArgs + @('--before',$Reset,'--after',$Mode,'--no-stub','read-mac')) -Capture | Out-Null
        return $true
    } catch {
        Write-FlashLog "Reset with ${Mode} failed: $($_.Exception.Message)"
        return $false
    }
}

function Read-TFX1Boot {
    param([string]$OriginalPort, [string]$ExpectedMac, [switch]$AllowPortChange, [int]$WaitSeconds = 25)
    $deadline = [DateTime]::UtcNow.AddSeconds($WaitSeconds)
    while ([DateTime]::UtcNow -lt $deadline) {
        $available = @([System.IO.Ports.SerialPort]::GetPortNames())
        $candidates = @($OriginalPort)
        if ($AllowPortChange -and $ExpectedMac) {
            $candidates += @(Get-TFX1NativePorts | Where-Object { $_ -ne $OriginalPort })
        }
        $candidates = @($candidates | Where-Object { $available -contains $_ })
        foreach ($candidate in $candidates) {
            if ([DateTime]::UtcNow -ge $deadline) { break }
            $serial = [System.IO.Ports.SerialPort]::new($candidate,115200)
            $serial.DtrEnable = $true
            $serial.RtsEnable = $false
            $serial.ReadTimeout = 250
            $serial.WriteTimeout = 500
            $boot = $null
            try {
                $serial.Open()
                $serial.DiscardInBuffer()
                $probe = "USB:STATUS`nNET:STATUS`nDISPLAY:STATUS`nPROVISION:ID`n"
                $nextProbe = [DateTime]::UtcNow
                $probeEnd = $deadline
                if ($candidates.Count -gt 1 -and $nextProbe.AddSeconds(2) -lt $probeEnd) {
                    $probeEnd = $nextProbe.AddSeconds(2)
                }
                $version = $null
                $mac = $null
                while ([DateTime]::UtcNow -lt $probeEnd) {
                    if (!$boot -and [DateTime]::UtcNow -ge $nextProbe) {
                        $nextProbe = [DateTime]::UtcNow.AddMilliseconds(1000)
                        try { $serial.Write($probe) } catch [TimeoutException] { }
                    }
                    try { $line = $serial.ReadLine().Trim() } catch [TimeoutException] { continue }
                    if ($line -match '^USB:VERSION=(tfx1-\d+\.\d+\.\d+) MAC=((?:[0-9A-F]{2}:){5}[0-9A-F]{2}) PAIRING=(ready|needs-enrollment|unavailable)$') {
                        if ($ExpectedMac -and $Matches[2] -ne $ExpectedMac) { break }
                        if (!$boot) {
                            $boot = [pscustomobject]@{ Version=$Matches[1]; Mac=$Matches[2]; Pairing=$Matches[3]; Port=$candidate; Network=$null }
                            $diagnosticEnd = [DateTime]::UtcNow.AddMilliseconds(750)
                            if ($diagnosticEnd -lt $probeEnd) { $probeEnd = $diagnosticEnd }
                        }
                    } elseif ($boot -and $line -match '^NET:STATUS wifi=([01]) utc=([01]) .* wifi_drops=(\d+) wifi_reason=(\d+) wifi_retries=(\d+) uptime_ms=(\d+) reset=(\d+)$') {
                        $boot.Network = "Wi-Fi connected=$($Matches[1]), clock ready=$($Matches[2]), disconnects=$($Matches[3]), last reason=$($Matches[4]), retries=$($Matches[5]), uptime ms=$($Matches[6]), reset reason=$($Matches[7])."
                        break
                    } elseif ($line -match '^DISPLAY:VERSION=(tfx1-\d+\.\d+\.\d+)\b') {
                        $version = $Matches[1]
                    } elseif ($line -match '^PROVISION:ID=((?:[0-9A-F]{2}:){5}[0-9A-F]{2})$') {
                        $mac = $Matches[1]
                    }
                    if (!$boot -and $version -and $mac -and (!$ExpectedMac -or $mac -eq $ExpectedMac)) {
                        return [pscustomobject]@{ Version=$version; Mac=$mac; Pairing='unknown'; Port=$candidate; Network=$null }
                    }
                }
            } catch [System.IO.IOException] {
            } catch [System.UnauthorizedAccessException] {
            } catch [System.InvalidOperationException] {
            } catch [System.TimeoutException] {
            } finally {
                $serial.Dispose()
            }
            if ($boot) { return $boot }
        }
        Start-Sleep -Milliseconds 350
    }
}

function Confirm-TFX1Boot {
    param($Boot, [string]$ExpectedVersion)
    if (!$Boot) {
        Write-FlashMessage 'Boot is unconfirmed: no application reply. Release BOOT, reconnect USB, and run Verify-TF-X1.bat.' Yellow
        return $false
    }
    Write-FlashMessage "Running firmware $($Boot.Version) on $($Boot.Port), MAC $($Boot.Mac)."
    if ($Boot.Version -ne $ExpectedVersion) {
        Write-FlashMessage "Version mismatch: the package contains $ExpectedVersion." Yellow
        return $false
    }
    Write-FlashMessage 'Boot verified: the display is running the expected firmware.'
    if ($Boot.Network) { Write-FlashLog $Boot.Network }
    switch ($Boot.Pairing) {
        'ready' { Write-FlashMessage 'Pairing code is ready. Hold the bottom touch area for Wi-Fi setup and look for Pairing code.' }
        'needs-enrollment' { Write-FlashMessage 'Pairing still needs one-time USB factory enrollment for this board.' Yellow }
        'unavailable' { Write-FlashMessage 'The board has a credential, but its pairing code is unavailable. Share this log with support.' Yellow }
        default { Write-FlashMessage 'This firmware did not report its pairing status.' }
    }
    return $true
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

function Find-TFX1NativePortByMac {
    param([string]$Mac)
    $hardwareId = "USB\VID_303A&PID_1001\$Mac"
    Get-CimInstance Win32_PnPEntity -Filter "PNPClass='Ports'" -ErrorAction SilentlyContinue |
        ForEach-Object {
            if ($_.PNPDeviceID -match '^USB\\VID_303A&PID_1001' -and $_.Name -match '\((COM[1-9][0-9]*)\)$') {
                $portName = $Matches[1]
                $parent = Get-PnpDeviceProperty -InstanceId $_.PNPDeviceID -KeyName 'DEVPKEY_Device_Parent' -ErrorAction SilentlyContinue
                if ($parent.Data -eq $hardwareId -or $_.PNPDeviceID -eq $hardwareId) { $portName }
            }
        } | Select-Object -First 1
}

function Confirm-TFX1Identity {
    param([string[]]$Arguments, [string]$Mac, [bool]$UsbSerialJtag)
    $probeArgs = $Arguments + @('--no-stub','read-mac')
    $deadline = [DateTime]::UtcNow.AddSeconds(25)
    $waiting = $false
    while ($true) {
        try {
            $connected = Invoke-Flasher $probeArgs -Capture
        } catch {
            if ([DateTime]::UtcNow -ge $deadline) {
                throw "Could not reconnect to the same display: $($_.Exception.Message)"
            }
            if (!$waiting) {
                Write-FlashMessage 'Waiting for the same USB device to return before continuing.' Yellow
                $waiting = $true
            }
            Start-Sleep -Milliseconds 1250
            if ($UsbSerialJtag) {
                $newPort = Find-TFX1NativePortByMac $Mac
                if ($newPort -and $newPort -ne $probeArgs[3]) {
                    Write-FlashMessage "The same USB device reappeared on $newPort."
                    $probeArgs[3] = $newPort
                }
            }
            continue
        }
        if ($connected -notmatch "(?im)^MAC:\s*$([Regex]::Escape($Mac))\s*$") {
            throw 'The connected board changed. Reconnect the same display.'
        }
        return $probeArgs[3]
    }
}

$privateImage = $null
$partialBackup = $null
$releaseRom = $false
$writeStarted = $false
$usbSerialJtag = $false
$backup = $null
$baudRates = @(460800, 230400, 115200)
$showFailureLog = $false
try {
    Write-FlashLog "Log: $logPath"
    $manifest = Get-Content -Raw -LiteralPath (Join-Path $PSScriptRoot 'manifest.json') | ConvertFrom-Json
    Write-FlashMessage "TF-X1 USB Firmware Installer - $($manifest.version)"
    Write-FlashMessage 'Connect one TF-X1 with a USB data cable. Close any serial monitor.'
    if ($VerifyOnly -and ($ProbeOnly -or $Clean)) { throw 'Use VerifyOnly by itself to inspect a running display.' }
    $nativePorts = @(Get-TFX1NativePorts)
    $selected = Select-TFX1Port $Port $nativePorts
    if ($VerifyOnly) {
        Write-FlashMessage 'Checking the running firmware over USB. This check does not write flash.'
        if (Confirm-TFX1Boot (Read-TFX1Boot $selected) $manifest.version) { exit 0 }
        $showFailureLog = $true
        exit 2
    }
    if ((Get-Item -LiteralPath $image).Length -ne $flashBytes -or
        (Get-Sha256 $image) -ne $manifest.image_sha256) {
        throw 'The factory image is incomplete or was modified. Extract a fresh copy of the package.'
    }
    if ((Get-Sha256 $flasher) -ne $manifest.esptool_sha256) {
        throw 'The esptool executable does not match this package.'
    }

    Write-FlashMessage "Checking chip and flash on $selected..."
    $usbSerialJtag = $nativePorts -contains $selected
    $reset = if (!$Port -or $usbSerialJtag) { 'usb-reset' } else { 'default-reset' }
    $deviceArgs = @('--chip','esp32s3','--port',$selected,'--connect-attempts','3')
    try {
        $security = Invoke-Flasher ($deviceArgs + @('--before',$reset,'--after','no-reset','--no-stub','get-security-info')) -Capture
    } catch {
        Write-FlashMessage 'Trying the current ROM download session...'
        $reset = 'no-reset'
        $security = Invoke-Flasher ($deviceArgs + @('--before',$reset,'--after','no-reset','--no-stub','get-security-info')) -Capture
    }
    $readArgs = $deviceArgs + @('--before',$reset,'--after','no-reset')
    $releaseRom = $true
    if ($security -notmatch '(?m)^Secure Boot:\s+Disabled\s*$' -or
        $security -notmatch '(?m)^Flash Encryption:\s+Disabled\s*$' -or
        $security -notmatch '(?m)^Flags:\s+0x([0-9a-f]{8})\b' -or
        ([Convert]::ToUInt32($Matches[1], 16) -band 4)) {
        throw 'The chip has security settings incompatible with this USB image.'
    }
    $identity = Invoke-Flasher ($readArgs + @('--no-stub','flash-id')) -Capture
    $usbSerialJtag = $usbSerialJtag -or $identity -match '(?m)^USB mode:\s+USB-Serial/JTAG\b'
    if ($identity -notmatch '(?m)Detected flash size:\s*8\s*MB\b' -or
        $identity -notmatch 'Embedded PSRAM 8MB' -or
        $identity -notmatch '(?m)^MAC:\s*((?:[0-9a-f]{2}:){5}[0-9a-f]{2})\s*$') {
        throw 'This board does not match the TF-X1 ESP32-S3 with 8 MB flash and 8 MB PSRAM.'
    }
    $mac = $Matches[1].ToUpperInvariant()
    Write-FlashMessage "Checked $selected ($mac)."
    if ($ProbeOnly) {
        Write-FlashMessage 'Detection passed. Probe mode leaves flash contents untouched.'
        exit 0
    }
    Write-FlashMessage 'The installer backs up the old flash before replacing the bootloader, partition table and firmware.'
    if ($Clean) { Write-FlashMessage 'Clean mode erases Wi-Fi settings and the device credential.' }
    else { Write-FlashMessage 'Settings and the credential are kept when this is a recognized TF-X1 installation.' }
    if ((Read-Host 'Type FLASH (any case) to replace the connected TF-X1 firmware').Trim() -ne 'FLASH') {
        Write-FlashMessage 'Canceled before writing flash.'
        exit 0
    }

    $backupDir = Join-Path $PSScriptRoot 'Backups'
    New-Item -ItemType Directory -Force -Path $backupDir | Out-Null
    $backup = Join-Path $backupDir ("TFX1-" + $mac.Replace(':','') + "-" + (Get-Date -Format 'yyyyMMdd-HHmmss-fff') + "-$PID.bin")
    $partialBackup = "$backup.part"
    Write-FlashMessage 'Backing up the original flash. Keep USB connected.'
    $backupBaud = 0
    foreach ($baud in $baudRates) {
        $selected = Confirm-TFX1Identity $readArgs $mac $usbSerialJtag
        $deviceArgs[3] = $selected
        $readArgs[3] = $selected
        try {
            Write-FlashLog "Backup attempt at $baud baud."
            Invoke-Flasher ($readArgs + @('--baud',"$baud",'read-flash','0','0x800000',$partialBackup)) -Activity 'Backing up'
            if ((Get-Item -LiteralPath $partialBackup).Length -ne $flashBytes) { throw 'Backup is incomplete.' }
        } catch {
            Write-FlashLog "Backup at $baud baud failed: $($_.Exception.Message)"
            if ($baud -ne $baudRates[-1]) { Write-FlashMessage 'Backup interrupted. Retrying at a lower speed.' Yellow }
            if (Test-Path -LiteralPath $partialBackup) { Remove-Item -LiteralPath $partialBackup -Force }
            continue
        }
        Move-Item -LiteralPath $partialBackup -Destination $backup
        $backupBaud = $baud
        break
    }
    if (!$backupBaud) { throw 'Could not read a complete 8 MB backup. No firmware was written.' }

    Write-FlashLog "Backup saved at $backup"
    $previous = [IO.File]::ReadAllBytes($backup)
    $target = $image
    if (!$Clean -and (Test-TFX1Backup $previous)) {
        $target = Join-Path $backupDir ([IO.Path]::GetRandomFileName() + '.bin')
        $privateImage = $target
        $contents = [IO.File]::ReadAllBytes($image)
        [Array]::Copy($previous, 0x9000, $contents, 0x9000, 0x5000)
        [IO.File]::WriteAllBytes($target, $contents)
        Write-FlashMessage 'Recognized TF-X1 settings and device credential will be kept.'
    } else {
        Write-FlashMessage 'The new image starts with empty settings. Arrange factory enrollment for a new or unregistered display.'
    }

    $writeComplete = $false
    foreach ($baud in ($baudRates | Where-Object { $_ -le $backupBaud })) {
        $selected = Confirm-TFX1Identity $readArgs $mac $usbSerialJtag
        $deviceArgs[3] = $selected
        $readArgs[3] = $selected
        Write-FlashLog "Writing $($manifest.version) at $baud baud."
        $writeStarted = $true
        $releaseRom = $false
        try {
            Invoke-Flasher ($readArgs + @('--baud',"$baud",'write-flash','--flash-mode','keep','--flash-size','keep','--flash-freq','keep','0x0',$target)) -Activity 'Writing firmware'
            $writeComplete = $true
            break
        } catch {
            Write-FlashLog "Write at $baud baud failed: $($_.Exception.Message)"
            if ($baud -ne $baudRates[-1]) { Write-FlashMessage 'Write interrupted. Retrying at a lower speed.' Yellow }
        }
    }
    if (!$writeComplete) { throw 'The write did not complete. Keep the flash backup for recovery.' }
    Write-FlashMessage 'Flash write and checksum verification passed.'
    $resetModes = @(Get-TFX1ApplicationResetModes $reset $usbSerialJtag)
    $boot = $null
    for ($i = 0; $i -lt $resetModes.Count; $i++) {
        $mode = $resetModes[$i]
        $canRetry = $i + 1 -lt $resetModes.Count
        if (!(Reset-TFX1ToApplication $deviceArgs $reset $mode) -and $canRetry) { continue }
        Write-FlashMessage 'Waiting for the same display to report its running firmware over USB.'
        $waitSeconds = if ($canRetry) { 12 } else { 25 }
        $boot = Read-TFX1Boot $selected $mac -AllowPortChange:$usbSerialJtag -WaitSeconds $waitSeconds
        if ($boot) { break }
        if ($canRetry) {
            Write-FlashMessage "No application reply after $mode. Trying another reset without rewriting flash." Yellow
        }
    }
    if (Confirm-TFX1Boot $boot $manifest.version) { exit 0 }
    Write-FlashMessage 'The write passed checksum verification. Use Verify-TF-X1.bat before flashing again.' Yellow
    $showFailureLog = $true
    exit 2
} catch {
    $showFailureLog = $true
    Write-FlashMessage $_.Exception.Message Red
    if (!$writeStarted) {
        Write-FlashMessage 'No firmware was written.'
    } elseif (!$releaseRom) {
        Write-FlashMessage "The original backup is at $backup. Re-enter ROM download mode before recovery if needed."
    }
    Write-FlashMessage 'Close serial apps and check the USB data cable before retrying.'
    exit 1
} finally {
    try {
        if ($releaseRom) {
            foreach ($mode in (Get-TFX1ApplicationResetModes $reset $usbSerialJtag)) {
                if (Reset-TFX1ToApplication $deviceArgs $reset $mode) { break }
            }
        }
        if ($partialBackup -and (Test-Path -LiteralPath $partialBackup)) { Remove-Item -LiteralPath $partialBackup -Force }
        if ($privateImage -and (Test-Path -LiteralPath $privateImage)) { Remove-Item -LiteralPath $privateImage -Force }
    } finally {
        if ($showFailureLog) { Show-FlashDiagnostics 'Update or verification did not complete. Recent diagnostics:' }
        Write-FlashLog "Log saved to $logPath"
        $logStream.Dispose()
        if ([IO.Directory]::Exists($runtimeDir)) {
            try { [IO.Directory]::Delete($runtimeDir) } catch [System.IO.IOException] { }
        }
    }
}
