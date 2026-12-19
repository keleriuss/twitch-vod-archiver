"""Desktop notifications for the Windows scheduler running in the user's session."""
import _winapi
import hashlib
import os
import subprocess
import winreg
from contextlib import contextmanager
from pathlib import Path


APP_ID = "TwitchVODArchiver"


def _window_event(folder: Path) -> str:
    # Portable copies may have independent schedules and data directories.
    path = os.path.normcase(str(folder.resolve()))
    return "Local\\TwitchVODArchiver.UI." + hashlib.sha256(os.fsencode(path)).hexdigest()


@contextmanager
def window_open(folder: Path):
    """Windows releases the last handle even if the GUI process crashes."""
    try:
        handle = _winapi.CreateEventW(0, True, True, _window_event(folder))
    except OSError:
        # An unavailable notification service must not prevent the UI from opening.
        yield
        return
    try:
        yield
    finally:
        _winapi.CloseHandle(handle)


def gui_running(folder: Path) -> bool:
    try:
        handle = _winapi.OpenEventW(_winapi.SYNCHRONIZE, False, _window_event(folder))
    except FileNotFoundError:
        return False
    if handle is None:
        return False
    _winapi.CloseHandle(handle)
    return True


# No stream metadata is interpreted as PowerShell or XML. Check the window
# again just before Show, since the user may open it while PowerShell starts.
_SHOW_TOAST = r"""
$ErrorActionPreference = 'Stop'
[Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime] > $null
[Windows.Data.Xml.Dom.XmlDocument, Windows.Data.Xml.Dom.XmlDocument, ContentType = WindowsRuntime] > $null
$xml = [Windows.Data.Xml.Dom.XmlDocument]::new()
$xml.LoadXml('<toast><visual><binding template="ToastGeneric"><text/><text/></binding></visual></toast>')
$lines = $xml.GetElementsByTagName('text')
$lines.Item(0).InnerText = $env:VOD_NOTICE_HEADING
$lines.Item(1).InnerText = $env:VOD_NOTICE_TITLE
$toast = [Windows.UI.Notifications.ToastNotification]::new($xml)
$notifier = [Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier($env:VOD_NOTICE_APP)
$event = $null
if ([Threading.EventWaitHandle]::TryOpenExisting($env:VOD_NOTICE_EVENT, [ref]$event)) {
    $event.Dispose()
    exit 0
}
$notifier.Show($toast)
"""


def show_download(folder: Path, heading: str, title: str) -> None:
    if gui_running(folder):
        return
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, "Software\\Classes\\AppUserModelId\\" + APP_ID) as key:
        winreg.SetValueEx(key, "DisplayName", 0, winreg.REG_SZ, "Twitch VOD Archiver")
    shell = Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
    env = dict(os.environ, VOD_NOTICE_APP=APP_ID, VOD_NOTICE_HEADING=heading,
               VOD_NOTICE_TITLE=" ".join(title.split())[:220], VOD_NOTICE_EVENT=_window_event(folder))
    subprocess.run([shell, "-NoProfile", "-NonInteractive", "-Command", _SHOW_TOAST],
                   env=env, creationflags=subprocess.CREATE_NO_WINDOW, check=True,
                   stdin=subprocess.DEVNULL, capture_output=True, timeout=10)
