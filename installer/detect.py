"""Find an installed copy of Sorry We're Closed.

Both launchers keep a manifest we can read without touching the game:

  * Epic Games Store -> %ProgramData%\\Epic\\EpicGamesLauncher\\Data\\Manifests
  * Steam            -> registry + steamapps\\libraryfolders.vdf

Run this file directly to see what it finds on the current machine.
"""

from __future__ import annotations

import json
import os
import re
from pathlib import Path

EXE_NAME = "Sorry We're Closed.exe"
DATA_DIRNAME = "Sorry We're Closed_Data"
STEAM_APP_ID = "1796580"

# Substrings that identify the game in launcher manifests.
NAME_HINTS = (
    "sorry we're closed",
    "sorry were closed",
    "sorrywereclosed",
    "sorry-we-re-closed",
)


def is_game_root(path: Path) -> bool:
    """True when `path` looks like the folder that holds the game .exe."""
    try:
        path = Path(path)
    except TypeError:
        return False
    return (path / EXE_NAME).is_file() and (path / DATA_DIRNAME).is_dir()


def _matches(name: str) -> bool:
    lowered = name.lower().replace("\u2019", "'")
    return any(hint in lowered for hint in NAME_HINTS)


# --------------------------------------------------------------------------
# Epic Games Store
# --------------------------------------------------------------------------

def _epic_manifest_dir() -> Path:
    program_data = os.environ.get("ProgramData") or r"C:\ProgramData"
    return Path(program_data) / "Epic" / "EpicGamesLauncher" / "Data" / "Manifests"


def epic_roots() -> list[Path]:
    found: list[Path] = []
    manifest_dir = _epic_manifest_dir()
    if manifest_dir.is_dir():
        for manifest in sorted(manifest_dir.glob("*.item")):
            try:
                data = json.loads(manifest.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            label = f"{data.get('DisplayName', '')} {data.get('AppName', '')}"
            if not _matches(label):
                continue
            location = data.get("InstallLocation")
            if not location:
                continue
            candidate = Path(location)
            if is_game_root(candidate):
                found.append(candidate.resolve())

    # Fallback for a manifest that was removed after the install.
    for candidate in (
        Path(r"C:\Program Files\Epic Games\SorryWeClosed"),
        Path(r"C:\Program Files\Epic Games\Sorry We're Closed"),
    ):
        if is_game_root(candidate):
            found.append(candidate.resolve())

    return found


# --------------------------------------------------------------------------
# Steam
# --------------------------------------------------------------------------

def _steam_install_dirs() -> list[Path]:
    roots: list[Path] = []
    try:
        import winreg
    except ImportError:
        return roots

    keys = (
        (winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam", "SteamPath"),
        (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Valve\Steam", "InstallPath"),
        (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Valve\Steam", "InstallPath"),
    )
    for hive, key, value in keys:
        try:
            with winreg.OpenKey(hive, key) as handle:
                path, _ = winreg.QueryValueEx(handle, value)
        except OSError:
            continue
        if path:
            roots.append(Path(path))
    return roots


def _steam_libraries(steam_dir: Path) -> list[Path]:
    libraries = [steam_dir]
    vdf = steam_dir / "steamapps" / "libraryfolders.vdf"
    if not vdf.is_file():
        return libraries
    try:
        text = vdf.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return libraries

    # Modern format: "path"  "D:\\SteamLibrary"
    for match in re.finditer(r'"path"\s*"([^"]+)"', text):
        libraries.append(Path(match.group(1).replace("\\\\", "\\")))
    # Legacy format: "1"  "D:\\SteamLibrary"
    for match in re.finditer(r'^\s*"\d+"\s*"([^"]+)"', text, re.MULTILINE):
        libraries.append(Path(match.group(1).replace("\\\\", "\\")))

    return libraries


def steam_roots() -> list[Path]:
    found: list[Path] = []
    for steam_dir in _steam_install_dirs():
        for library in _steam_libraries(steam_dir):
            steamapps = library / "steamapps"
            if not steamapps.is_dir():
                continue
            names: list[str] = []
            appmanifest = steamapps / f"appmanifest_{STEAM_APP_ID}.acf"
            if appmanifest.is_file():
                try:
                    text = appmanifest.read_text(encoding="utf-8", errors="replace")
                except OSError:
                    text = ""
                match = re.search(r'"installdir"\s*"([^"]+)"', text)
                if match:
                    names.append(match.group(1))
            names.append("Sorry We're Closed")
            for name in names:
                candidate = steamapps / "common" / name
                if is_game_root(candidate):
                    found.append(candidate.resolve())
    return found


# --------------------------------------------------------------------------
# Public helper
# --------------------------------------------------------------------------

def candidates() -> list[tuple[str, Path]]:
    """Return `(launcher, game folder)` pairs, one per installed copy."""
    result: list[tuple[str, Path]] = []
    seen: set[str] = set()
    for launcher, roots in (("Epic Games", epic_roots()), ("Steam", steam_roots())):
        for root in roots:
            key = str(root).lower()
            if key in seen:
                continue
            seen.add(key)
            result.append((launcher, root))
    return result


if __name__ == "__main__":
    for launcher, path in candidates():
        print(f"{launcher:12s} {path}")
