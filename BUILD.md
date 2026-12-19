# Збірка v1.2.0 з вихідного коду

[English](BUILD.en.md) · [Посібник](work/README.md)

Для тестів Windows додайте до PATH папку `bin` із розпакованої Windows-версії v1.2.0. Для тестів Linux підходять системні FFmpeg та FFprobe.

Виконуйте команди з кореня розпакованого архіву в новій папці без налаштувань, ключів і сесій. Для запуску потрібні FFmpeg та FFprobe.

У `work/app.py` публічну версію визначає `VERSION`, а порядковий номер внутрішньої збірки — `BUILD`. Для перевірки Linux можна також вручну запустити **Actions → Linux x86-64 → Run workflow** на GitHub. Ця дія готує архів і перевіряє його, публікація виконується окремо.

## Windows x64

Збірка Windows використовує CPython 3.14.11 x64, OpenSSL 3.5.10 і WebView2. Для тестів потрібні Tk та Pillow, у готовий Windows-пакет вони не входять. Встановіть Microsoft Edge WebView2 Runtime. Сценарій PowerShell завантажує SDK Microsoft.Web.WebView2 1.0.4402.50 з NuGet, звіряє SHA-256 і компілює вікно за допомогою .NET Framework 4.x.

```powershell
py -3.14 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r work\requirements-windows.txt
.\work\build_windows_window.ps1
.\.venv\Scripts\python.exe -m unittest discover -s work -p 'test_*.py'
.\.venv\Scripts\python.exe -m PyInstaller --workpath build --distpath dist work\TwitchVODArchiver.spec
```

Відкрийте `dist\TwitchVODArchiver`. Залиште папку `_internal` поруч із програмою. Скопіюйте папку `bin` із Windows-пакунка v1.2.0 або зберіть медіаінструменти за інструкцією нижче. Під час поширення додайте LICENSE, посібник, ліцензії залежностей, відповідний вихідний код і сценарії збірки. Зберігайте робочі налаштування та сесію окремо.

### FFmpeg і FFprobe для Windows

Для Windows x64 використано FFmpeg 8.1.4 та x264. Точні вихідні архіви лежать у `licenses/FFmpeg` Windows-пакунка та в `licenses` Linux-пакунка. Сценарій збірки перевіряє обидві контрольні суми. Для відтворення в Debian 12 x86-64 з кореня вихідного коду виконайте

```bash
sudo apt-get install make gcc gcc-mingw-w64-x86-64-posix binutils-mingw-w64-x86-64 mingw-w64-x86-64-dev nasm pkg-config xz-utils bzip2 tar gzip coreutils libc6-dev
bash work/build_ffmpeg_windows.sh /path/to/TwitchVODArchiver/licenses/FFmpeg win-tools
```

У папці `win-tools` з’являться `ffmpeg.exe` і `ffprobe.exe`. Версія з вихідного коду також може використовувати обидва інструменти з PATH.

## Linux x86-64

Сценарій компілює вікно GTK 3 з WebKitGTK 4.1. Для нового інтерфейсу потрібна системна бібліотека libwebkit2gtk-4.1-0. Якщо вона відсутня, запускається запасний інтерфейс Tk.

Скрипт переносної збірки розрахований на Debian 12 з glibc 2.36. Він створює окреме середовище Python, збирає FFmpeg із libx264 та додає їхні вихідні архіви до пакунка. Для збірки потрібне мережеве підключення.

```bash
sudo apt-get install python3-venv python3-tk libpython3.11 gcc make libc6-dev nasm pkg-config binutils fonts-dejavu-core libwebkit2gtk-4.1-dev dbus-x11 curl ca-certificates xz-utils
bash work/build_linux.sh dist-linux
```

Для перевірок вихідного коду встановіть також FFmpeg, Xvfb та xauth.

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r work/requirements-linux.txt cryptg==0.6.0
xvfb-run -a .venv/bin/python -m unittest discover -s work -p 'test_*.py'
```

Перед публікацією перевірте розпаковану програму з чистої папки. Не включайте у випуск тестові дані або локальні файли конфігурації.
