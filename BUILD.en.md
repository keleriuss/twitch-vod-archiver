# Build v1.2.1 from source

[Українська](BUILD.md) · [User guide](work/GUIDE.en.md)

For Windows tests, add the `bin` folder from the extracted Windows v1.2.1 release to PATH. On Linux, use the system FFmpeg and FFprobe for tests.

Run these commands from the extracted project root, in a new folder without settings, credentials or sessions. The application needs FFmpeg and FFprobe.

In `work/app.py`, `VERSION` sets the public version and `BUILD` tracks the internal build number. To verify Linux, you can also run **Actions → Linux x86-64 → Run workflow** manually on GitHub. It builds and tests an archive. Publication is a separate step.

## Windows x64

Windows uses CPython 3.14.11 x64, OpenSSL 3.5.10 and WebView2. The tests require Tk and Pillow, which are excluded from the Windows bundle. Install Microsoft Edge WebView2 Runtime. The PowerShell script downloads Microsoft.Web.WebView2 SDK 1.0.4402.50 from NuGet, verifies SHA-256 and builds the host with the .NET Framework 4.x compiler.

```powershell
py -3.14 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r work\requirements-windows.txt
.\work\build_windows_window.ps1
.\.venv\Scripts\python.exe -m unittest discover -s work -p 'test_*.py'
.\.venv\Scripts\python.exe -m PyInstaller --workpath build --distpath dist work\TwitchVODArchiver.spec
```

Open `dist\TwitchVODArchiver`. Keep `_internal` next to the executable. Copy the `bin` directory from the v1.2.1 Windows package or build the media tools as described below. When distributing, include LICENSE, the manuals, third-party notices, corresponding sources and build scripts. Keep your settings and session separate.

### FFmpeg and FFprobe for Windows

The Windows x64 build uses FFmpeg 8.1.4 and x264. The exact source archives are under `licenses/FFmpeg` in the Windows package and `licenses` in the Linux package. The script verifies both checksums. On Debian 12 x86-64, run the following from the source tree root.

```bash
sudo apt-get install make gcc gcc-mingw-w64-x86-64-posix binutils-mingw-w64-x86-64 mingw-w64-x86-64-dev nasm pkg-config xz-utils bzip2 tar gzip coreutils libc6-dev
bash work/build_ffmpeg_windows.sh /path/to/TwitchVODArchiver/licenses/FFmpeg win-tools
```

Find `ffmpeg.exe` and `ffprobe.exe` in `win-tools`. The application can also use both tools from PATH when run from source.

## Linux x86-64

The build script compiles the GTK 3 window with WebKitGTK 4.1. The new interface requires the system library libwebkit2gtk-4.1-0. Tk provides a fallback if the library is absent.

The portable build script targets Debian 12 with glibc 2.36. It creates a Python environment, builds FFmpeg with libx264 and includes their source archives in the package. The build requires a network connection.

```bash
sudo apt-get install python3-venv python3-tk libpython3.11 gcc make libc6-dev nasm pkg-config binutils fonts-dejavu-core libwebkit2gtk-4.1-dev dbus-x11 curl ca-certificates xz-utils
bash work/build_linux.sh dist-linux
```

For source tests, also install FFmpeg, Xvfb and xauth.

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r work/requirements-linux.txt cryptg==0.6.0
xvfb-run -a .venv/bin/python -m unittest discover -s work -p 'test_*.py'
```

Before publishing, test the extracted application in a clean directory. Exclude test data and local configuration files from the release.
