"""Console installer for the Ukrainian localization of Sorry We're Closed.

The distributed archive bundles CPython and a self-contained
`AssemblyPatcher.exe`, so the target machine needs neither Python nor the
.NET SDK.  The installer patches the player's own copy of the game; it never
downloads or ships game files.

    install.cmd                  patch the game found on this computer
    install.cmd --game-dir DIR   use this game folder
    install.cmd --check          dry run: show what would change
    install.cmd --restore        undo the localization
"""

from __future__ import annotations

import argparse
import ctypes
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TOOLS_DIR = ROOT / "tools"
TRANSLATIONS_DIR = ROOT / "translations"

EXE_NAME = "Sorry We're Closed.exe"
DATA_DIRNAME = "Sorry We're Closed_Data"
TESTED_VERSION = "1.0.7"
MIN_FREE_BYTES = 1500 * 1024 * 1024

sys.path.insert(0, str(Path(__file__).resolve().parent))

import detect  # noqa: E402  (local module next to this file)


# --------------------------------------------------------------------------
# Console helpers
# --------------------------------------------------------------------------

def say(message: str = "") -> None:
    print(message, flush=True)


def is_admin() -> bool:
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


def can_write(folder: Path) -> bool:
    """Check that we may create files in `folder`."""
    probe = folder / ".swc_write_probe"
    try:
        probe.write_bytes(b"")
        probe.unlink()
        return True
    except OSError:
        return False


def relaunch_elevated(argv: list[str]) -> int:
    """Ask Windows for administrator rights and start over."""
    say("Потрібні права адміністратора, щоб змінити файли гри.")
    say("Зараз з'явиться запит UAC — підтвердьте його.")
    say()
    script = str(Path(__file__).resolve())
    params = subprocess.list2cmdline([script, *argv, "--elevated"])
    try:
        result = ctypes.windll.shell32.ShellExecuteW(
            None, "runas", sys.executable, params, str(ROOT), 1
        )
    except Exception as exc:  # pragma: no cover - defensive
        say(f"! Не вдалося підвищити права: {exc}")
        return 2
    if result <= 32:
        say("! Запит на права адміністратора скасовано.")
        return 2
    return 0


# --------------------------------------------------------------------------
# Game discovery
# --------------------------------------------------------------------------

def clean_path(raw: str) -> Path:
    text = raw.strip().strip('"').strip("'").strip()
    return Path(os.path.expandvars(text)).expanduser()


def ask_for_game_dir() -> Path | None:
    while True:
        try:
            raw = input("Папка гри (можна перетягнути сюди): ")
        except (EOFError, KeyboardInterrupt):
            say()
            return None
        if not raw.strip():
            return None
        candidate = clean_path(raw)
        if detect.is_game_root(candidate):
            return candidate.resolve()
        say(f"  ! У цій папці немає «{EXE_NAME}» і «{DATA_DIRNAME}».")


def choose_game(args) -> Path | None:
    if args.game_dir:
        candidate = clean_path(str(args.game_dir))
        if detect.is_game_root(candidate):
            return candidate.resolve()
        say(f"! У папці {candidate} не знайдено встановленої гри.")
        return None

    env_root = os.environ.get("SWC_ROOT")
    if env_root and detect.is_game_root(Path(env_root)):
        return Path(env_root).resolve()

    found = detect.candidates()
    if len(found) == 1:
        launcher, path = found[0]
        say(f"Гру знайдено ({launcher}): {path}")
        return path

    if found:
        say("Знайдено кілька копій гри:")
        for index, (launcher, path) in enumerate(found, 1):
            say(f"  {index}. {path}   [{launcher}]")
        say()
        try:
            answer = input(f"Виберіть номер [1] або введіть інший шлях: ").strip()
        except (EOFError, KeyboardInterrupt):
            say()
            return None
        if not answer:
            return found[0][1]
        if answer.isdigit() and 1 <= int(answer) <= len(found):
            return found[int(answer) - 1][1]
        candidate = clean_path(answer)
        if detect.is_game_root(candidate):
            return candidate.resolve()
        say(f"! У папці {candidate} не знайдено встановленої гри.")
        return None

    say("Не вдалося знайти гру автоматично (Epic Games Store або Steam).")
    return ask_for_game_dir()


# --------------------------------------------------------------------------
# Preflight
# --------------------------------------------------------------------------

def game_version(game: Path) -> str | None:
    info = game / DATA_DIRNAME / "app.info"
    try:
        lines = info.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return None
    return lines[2].strip() if len(lines) >= 3 and lines[2].strip() else None


def game_running() -> bool:
    try:
        result = subprocess.run(
            ["tasklist", "/FI", f"IMAGENAME eq {EXE_NAME}", "/NH"],
            capture_output=True, text=True, timeout=30,
        )
    except OSError:
        return False
    return EXE_NAME.lower() in (result.stdout or "").lower()


def preflight(game: Path, bundle_dir: Path, managed_dir: Path,
              backup_dir: Path, restoring: bool) -> bool:
    errors: list[str] = []
    warnings: list[str] = []

    if not bundle_dir.is_dir():
        errors.append(f"немає папки з бандлами: {bundle_dir}")
    bundles = sorted(bundle_dir.glob("*.bundle")) if bundle_dir.is_dir() else []
    if bundle_dir.is_dir() and not bundles:
        errors.append("у папці бандлів немає жодного *.bundle")

    assembly = managed_dir / "Assembly-CSharp.dll"
    if not assembly.is_file():
        errors.append(f"немає файлу {assembly}")

    if game_running():
        errors.append("гра запущена — закрийте її повністю і повторіть")

    if restoring and not backup_dir.is_dir():
        errors.append("локалізація не встановлена: немає папки _uk_backup")

    version = game_version(game)
    if version and version != TESTED_VERSION:
        warnings.append(
            f"локалізацію перевірено на версії {TESTED_VERSION}, "
            f"а у вас {version}"
        )

    free = shutil.disk_usage(bundle_dir if bundle_dir.is_dir() else game).free
    if free < MIN_FREE_BYTES:
        errors.append(
            f"мало вільного місця: {free // (1024 * 1024)} МБ, "
            f"потрібно щонайменше {MIN_FREE_BYTES // (1024 * 1024)} МБ"
        )

    for warning in warnings:
        say(f"  ! {warning}")
    for error in errors:
        say(f"  ! {error}")
    return not errors


# --------------------------------------------------------------------------
# Steps
# --------------------------------------------------------------------------

def run_tool(script: str, extra: list[str], cwd: Path) -> int:
    command = [sys.executable, str(TOOLS_DIR / script), *extra]
    try:
        return subprocess.run(command, cwd=str(cwd)).returncode
    except OSError as exc:
        say(f"! Не вдалося запустити {script}: {exc}")
        return 1


def patcher_command(extra: list[str]) -> list[str]:
    candidates: list[Path] = []
    env = os.environ.get("SWC_PATCHER")
    if env:
        candidates.append(Path(env))
    candidates += [ROOT / "AssemblyPatcher.exe", TOOLS_DIR / "AssemblyPatcher.exe"]
    for candidate in candidates:
        if candidate.is_file():
            return [str(candidate), *extra]
    project = TOOLS_DIR / "AssemblyPatcher"
    return ["dotnet", "run", "--project", str(project), "-c", "Release", "--", *extra]


def patch_assembly(game: Path, managed_dir: Path) -> int:
    command = patcher_command(["--in-place", "--managed-dir", str(managed_dir)])
    try:
        return subprocess.run(command, cwd=str(game)).returncode
    except OSError as exc:
        say(f"! Не вдалося запустити AssemblyPatcher: {exc}")
        return 1


# --------------------------------------------------------------------------
# main
# --------------------------------------------------------------------------

def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Інсталятор української локалізації Sorry We're Closed.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=(
            "Приклади:\n"
            "  install.cmd                 встановити переклад\n"
            "  install.cmd --check         перевірити, нічого не змінюючи\n"
            "  install.cmd --restore       повернути оригінальні файли\n"
        ),
    )
    parser.add_argument("--game-dir", type=Path,
                        help="папка гри (за замовчуванням шукається автоматично)")
    parser.add_argument("--check", action="store_true",
                        help="dry-run: показати, що буде змінено")
    parser.add_argument("--restore", action="store_true",
                        help="відкотити локалізацію")
    parser.add_argument("--yes", action="store_true",
                        help="не питати підтвердження")
    parser.add_argument("--elevated", action="store_true",
                        help=argparse.SUPPRESS)
    args = parser.parse_args(argv)

    if os.name != "nt":
        say("! Інсталятор розрахований на Windows.")
        return 2

    say("=" * 68)
    say("  Українська локалізація Sorry We're Closed")
    say("=" * 68)
    say()

    game = choose_game(args)
    if game is None:
        say()
        say("Нічого не змінено.")
        return 2

    data_dir = game / DATA_DIRNAME
    bundle_dir = data_dir / "StreamingAssets" / "aa" / "StandaloneWindows64"
    managed_dir = data_dir / "Managed"
    backup_dir = game / "_uk_backup"
    version = game_version(game)
    bundles = sorted(bundle_dir.glob("*.bundle")) if bundle_dir.is_dir() else []

    mode = "відкат локалізації" if args.restore else (
        "перевірка, без змін" if args.check else "встановлення"
    )
    say()
    say("Параметри:")
    say(f"  Папка гри      : {game}")
    say(f"  Версія гри     : {version or 'невідома'}")
    say(f"  Бандлів        : {len(bundles)}")
    say(f"  Резервні копії : {backup_dir}")
    say(f"  Режим          : {mode}")
    say()

    if not preflight(game, bundle_dir, managed_dir, backup_dir, args.restore):
        say()
        say("Виправте помилки вище і запустіть інсталятор ще раз.")
        return 2

    # Writing into Program Files needs an administrator token.
    if not args.check:
        writable = can_write(bundle_dir) and can_write(managed_dir)
        if not writable:
            if args.elevated or is_admin():
                say()
                say("! Немає прав на запис у папку гри навіть з правами")
                say("  адміністратора. Перевірте атрибути файлів (read-only).")
                return 2
            return relaunch_elevated(sys.argv[1:])

    if not args.yes:
        try:
            answer = input("Продовжити? [Enter — так, n — скасувати] ").strip().lower()
        except (EOFError, KeyboardInterrupt):
            answer = "n"
        if answer in ("n", "no", "н", "ні"):
            say("Скасовано. Нічого не змінено.")
            return 2
        say()

    # The Python tools resolve every path from these variables.
    os.environ["SWC_ROOT"] = str(game)
    os.environ["SWC_TRANSLATIONS"] = str(TRANSLATIONS_DIR)
    patcher = ROOT / "AssemblyPatcher.exe"
    if patcher.is_file():
        os.environ["SWC_PATCHER"] = str(patcher)

    if args.restore:
        say("=== Відкат: повертаю оригінальні файли гри ===")
        say()
        code = run_tool(
            "restore.py",
            ["--bundle-dir", str(bundle_dir),
             "--backup-dir", str(backup_dir),
             "--assembly"],
            game,
        )
        say()
        if code != 0:
            say("! Відкат не завершився. Перевірте повідомлення вище.")
            return 1
        say("Готово. Гра знову в оригінальному стані.")
        say("Папку _uk_backup можна видалити.")
        return 0

    translations = TRANSLATIONS_DIR / "uk"
    apply_args = [
        "--fonts",
        "--bundle-dir", str(bundle_dir),
        "--backup-dir", str(backup_dir),
        "--translations", str(translations),
        "--font-dir", str(translations / "fonts"),
    ]

    if args.check:
        say("=== Перевірка: нічого не записую ===")
        say()
        code = run_tool("apply.py", apply_args, game)
        say()
        if code != 0:
            say("! Перевірка не пройшла. Дивіться повідомлення вище.")
            return 1
        say("Перевірка завершена. Нічого не змінено.")
        say("Запустіть install.cmd без --check, щоб встановити переклад.")
        return 0

    say("=== 1/3  Записую український текст у бандли гри ===")
    say()
    code = run_tool("apply.py", [*apply_args, "--apply"], game)
    if code != 0:
        say()
        say("! Не вдалося записати бандли. Оригінали — у _uk_backup.")
        say("  Запустіть restore.cmd, щоб повернутися до ванільного стану.")
        return 1

    say()
    say("=== 2/3  Патчу Assembly-CSharp.dll (пункт меню мов) ===")
    say()
    code = patch_assembly(game, managed_dir)
    if code != 0:
        say()
        say("! Не вдалося пропатчити Assembly-CSharp.dll.")
        say("  Запустіть restore.cmd, щоб повернутися до ванільного стану.")
        return 1

    say()
    say("=== 3/3  Перевіряю результат ===")
    say()
    code = run_tool(
        "verify.py",
        ["--bundle-dir", str(bundle_dir), "--check-assembly"],
        game,
    )
    say()
    if code != 0:
        say("! Перевірка знайшла проблеми — дивіться звіт вище.")
        say("  Локалізацію можна відкотити командою restore.cmd.")
        return 1

    say("=" * 68)
    say("  Готово!")
    say("=" * 68)
    say()
    say("Запустіть гру та оберіть «Українська» в Settings → Language.")
    say()
    say("Відкотити зміни:  restore.cmd")
    say("Перевірити ще раз: install.cmd --check")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except KeyboardInterrupt:
        print()
        raise SystemExit(130)
