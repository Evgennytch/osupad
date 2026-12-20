"""Refresh an existing Windows startup installation when a newer EXE runs."""
import base64
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile


def version_tuple(text):
    try:
        parts = tuple(int(part) for part in text.strip().split("."))
        return parts if parts and all(part >= 0 for part in parts) else (0,)
    except ValueError:
        return (0,)


def read_version(path):
    try:
        return path.read_text(encoding="utf-8-sig").strip()
    except OSError:
        return "0"


def ps_quote(value):
    return "'" + str(value).replace("'", "''") + "'"


def refresh_startup():
    # Development runs never change the user's startup installation.
    if sys.platform != "win32" or not getattr(sys, "frozen", False):
        return
    local = os.environ.get("LOCALAPPDATA")
    roaming = os.environ.get("APPDATA")
    if not local or not roaming:
        return
    directory = Path(local) / "Programs" / "osupad"
    startup = Path(roaming) / "Microsoft/Windows/Start Menu/Programs/Startup"
    shortcut = startup / "osu! keypad.lnk"
    legacy = startup / "osupad.lnk"
    if not (shortcut.exists() or legacy.exists()):
        return  # The user has not enabled startup.

    installed = directory / "osupad.exe"
    marker = directory / "version.txt"
    source = Path(sys.executable).resolve()
    version = read_version(Path(sys._MEIPASS) / "version.txt")
    stage = None
    try:
        directory.mkdir(parents=True, exist_ok=True)
        if source != installed.resolve() and (not installed.exists() or version_tuple(version) > version_tuple(read_version(marker))):
            fd, name = tempfile.mkstemp(prefix="osupad-update-", suffix=".tmp", dir=directory)
            os.close(fd)
            stage = Path(name)
            shutil.copyfile(source, stage)
        elif not installed.exists():
            return

        # Windows locks a running EXE. The helper waits for it to be released,
        # then replaces it atomically and repairs the startup shortcut.
        replacement = ""
        if stage:
            replacement = f"""
$stage = {ps_quote(stage)}
try {{
    $done = $false
    for ($i = 0; $i -lt 43200; $i++) {{
        try {{
            if ([IO.File]::Exists($exe)) {{
                $backup = $stage + '.bak'
                try {{
                    [IO.File]::Replace($stage, $exe, $backup)
                }} catch {{
                    $replaceCode = $_.Exception.GetBaseException().HResult -band 0xffff
                    if ($replaceCode -ne 87) {{ throw }}
                    # Some filesystems do not support ReplaceFile.
                    [IO.File]::Move($exe, $backup)
                    try {{ [IO.File]::Move($stage, $exe) }}
                    catch {{ [IO.File]::Move($backup, $exe); throw }}
                }}
                try {{ if ([IO.File]::Exists($backup)) {{ [IO.File]::Delete($backup) }} }} catch {{}}
            }}
            else {{ [IO.File]::Move($stage, $exe) }}
            $done = $true
            break
        }} catch [IO.IOException] {{
            $code = $_.Exception.GetBaseException().HResult -band 0xffff
            if ($code -notin @(32, 33, 5)) {{ throw }}
            Start-Sleep -Seconds 2
        }}
    }}
    if (-not $done) {{ throw 'Update timed out' }}
    [IO.File]::WriteAllText({ps_quote(marker)}, {ps_quote(version)})
}} finally {{
    if ([IO.File]::Exists($stage)) {{ [IO.File]::Delete($stage) }}
}}
"""
        script = f"""
$ErrorActionPreference = 'Stop'
$exe = {ps_quote(installed)}
try {{
    {replacement}
    $shell = New-Object -ComObject WScript.Shell
    $link = $shell.CreateShortcut({ps_quote(shortcut)})
    $link.TargetPath = $exe
    $link.WorkingDirectory = {ps_quote(directory)}
    $link.Description = 'osu! keypad configurator'
    $link.Save()
    if ([IO.File]::Exists({ps_quote(legacy)})) {{ [IO.File]::Delete({ps_quote(legacy)}) }}
}} catch {{
    [IO.File]::AppendAllText({ps_quote(directory / 'startup-update.log')}, $_.ToString() + [Environment]::NewLine)
}}
"""
        encoded = base64.b64encode(script.encode("utf-16le")).decode("ascii")
        subprocess.Popen(
            ["powershell.exe", "-NoProfile", "-NonInteractive", "-EncodedCommand", encoded],
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
    except OSError:
        if stage:
            stage.unlink(missing_ok=True)
