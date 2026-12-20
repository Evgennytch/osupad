param(
    [ValidateSet('Install', 'Remove')]
    [string]$Action = 'Install'
)

$ErrorActionPreference = 'Stop'
$appDirectory = Join-Path $env:LOCALAPPDATA 'Programs\osupad'
$installedExe = Join-Path $appDirectory 'osupad.exe'
$startupDirectory = Join-Path $env:APPDATA 'Microsoft\Windows\Start Menu\Programs\Startup'
$startupShortcut = Join-Path $startupDirectory 'osu! keypad.lnk'
$legacyShortcut = Join-Path $startupDirectory 'osupad.lnk'

if ($Action -eq 'Install') {
    $sourceExe = Join-Path $PSScriptRoot 'osupad.exe'
    if (-not (Test-Path -LiteralPath $sourceExe -PathType Leaf)) {
        throw "EXE not found next to this script: $sourceExe"
    }

    $running = Get-Process -Name 'osupad' -ErrorAction SilentlyContinue
    if ($running) {
        throw 'Close the running osupad.exe, then run the installer again.'
    }

    New-Item -ItemType Directory -Path $appDirectory -Force | Out-Null
    Copy-Item -LiteralPath $sourceExe -Destination $installedExe -Force
    $versionFile = Join-Path $PSScriptRoot 'version.txt'
    $installedVersion = Join-Path $appDirectory 'version.txt'
    if (Test-Path -LiteralPath $versionFile -PathType Leaf) {
        Copy-Item -LiteralPath $versionFile -Destination $installedVersion -Force
    } else {
        Remove-Item -LiteralPath $installedVersion -Force -ErrorAction SilentlyContinue
    }
    New-Item -ItemType Directory -Path $startupDirectory -Force | Out-Null

    # Remove known previous startup entries so Windows does not launch two copies.
    Remove-Item -LiteralPath $startupShortcut, $legacyShortcut -Force -ErrorAction SilentlyContinue

    $shell = New-Object -ComObject WScript.Shell
    $shortcut = $shell.CreateShortcut($startupShortcut)
    $shortcut.TargetPath = $installedExe
    $shortcut.WorkingDirectory = $appDirectory
    $shortcut.Description = 'osu! keypad configurator'
    $shortcut.Save()

    Write-Host 'Done. osupad was installed and added to Windows startup.'
    Write-Host "Installed path: $installedExe"
    Write-Host 'To remove startup and the installed copy, run this script with -Action Remove.'
}
else {
    Remove-Item -LiteralPath $startupShortcut, $legacyShortcut -Force -ErrorAction SilentlyContinue

    $running = Get-Process -Name 'osupad' -ErrorAction SilentlyContinue
    if ($running) {
        throw 'Close the running osupad.exe, then run the uninstaller again.'
    }

    Remove-Item -LiteralPath $installedExe -Force -ErrorAction SilentlyContinue
    Remove-Item -LiteralPath (Join-Path $appDirectory 'version.txt') -Force -ErrorAction SilentlyContinue
    if (Test-Path -LiteralPath $appDirectory -PathType Container) {
        $remaining = Get-ChildItem -LiteralPath $appDirectory -Force
        if (-not $remaining) {
            Remove-Item -LiteralPath $appDirectory -Force
        }
    }
    Write-Host 'Startup entry and installed osupad copy were removed.'
}
