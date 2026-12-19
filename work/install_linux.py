"""Install the desktop app for the current Linux user."""

from importlib.util import find_spec
import os
import shlex
import shutil
import subprocess
import sys
import venv
from pathlib import Path


def desktop_entry(command: list[str]) -> str:
    if "=" in command[0]:
        raise ValueError("The executable path cannot contain '=' in a desktop launcher.")

    def quote(arg: str) -> str:
        # Exec quoting is parsed after Desktop Entry string escapes.
        if any(ord(char) < 32 or ord(char) == 127 for char in arg):
            raise ValueError("The installation path contains control characters.")
        escaped = "".join("\\" + char if char in '\\"`$' else char for char in arg)
        return '"' + escaped.replace("\\", "\\\\").replace("%", "%%") + '"'

    executable = " ".join(quote(arg) for arg in command)
    return ("[Desktop Entry]\nType=Application\nName=Twitch VOD Archiver\n"
            f"Exec={executable}\nIcon=video-x-generic\nTerminal=false\nCategories=AudioVideo;\n")


def create_environment(path: Path) -> None:
    # Arch packages the pip bootstrap separately from the standard venv module.
    if find_spec("virtualenv") is not None:
        subprocess.run([sys.executable, "-m", "virtualenv", "--no-periodic-update", str(path)], check=True)
    else:
        venv.EnvBuilder(with_pip=True).create(path)


def install(source: Path, data_home: Path) -> list[str]:
    target = data_home / "twitch-vod-archiver"
    environment = target / ".venv"
    python = str(environment / "bin" / "python")
    command = [python, str(target / "app.py")]
    launcher_content = desktop_entry(command)
    target.mkdir(mode=0o700, parents=True, exist_ok=True)
    create_environment(environment)
    subprocess.run([python, "-m", "pip", "install", "-r", str(source / "requirements-linux.txt")], check=True)
    for name in ("windows_ui.py", "desktop_bridge.py", "updater.py", "about.py", "app.py", "tk_ui.py", "recording.py", "archiver_core.py", "vod_stream.py", "library_ui.py", "studio_ui.py", "transport_ui.py", "ui_language.py",
                 "private_settings.py", "windows_notifications.py", "connection_help.py"):
        src, dst = source / name, target / name
        if src != dst:
            temp = dst.with_suffix(".py.new")
            shutil.copyfile(src, temp)
            temp.replace(dst)
    subprocess.run(["bash", str(source / "build_linux_window.sh"), str(target / "desktop")], check=True)
    launcher = data_home / "applications" / "twitch-vod-archiver.desktop"
    launcher.parent.mkdir(mode=0o755, parents=True, exist_ok=True)
    launcher.write_text(launcher_content, encoding="utf-8")
    return command


def main() -> None:
    if sys.platform != "linux" or sys.version_info < (3, 10):
        sys.exit("This installer requires Linux and Python 3.10 or newer.")
    if os.geteuid() == 0:
        sys.exit("Run the installer as your desktop user, without sudo.")
    try:
        import sqlite3
        import tkinter
    except ImportError:
        sys.exit("Tkinter or SQLite is missing. Install the system packages listed in README.md.")
    missing = [name for name in ("ffmpeg", "ffprobe", "xdg-open", "gcc", "pkg-config", "bash") if not shutil.which(name)]
    if missing:
        sys.exit(f"Missing system tools: {', '.join(missing)}. See README.md.")
    os.umask(0o077)
    data_home = Path(os.environ.get("XDG_DATA_HOME", ""))
    if not data_home.is_absolute():
        data_home = Path.home() / ".local" / "share"
    try:
        command = install(Path(__file__).resolve().parent, data_home)
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        sys.exit(f"Installation failed: {exc}\nCheck the system dependencies in README.md.")
    print("Installed. Open Twitch VOD Archiver from the applications menu, or run:")
    print(shlex.join(command))


if __name__ == "__main__":
    main()
