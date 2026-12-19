"""Formatting shared by the native and WebView2 interfaces."""
import math
import re


def duration_text(entry, clip):
    seconds = entry.get("clip_seconds")
    if seconds is None and not clip:
        raw = str(entry.get("duration") or "")
        m = re.fullmatch(r"(?:(\d+)h)?(?:(\d+)m)?(?:(\d+)s)?",raw)
        if raw and m:
            h, minute, sec = (int(n or 0) for n in m.groups())
            seconds = h*3600+minute*60+sec
    if isinstance(seconds,(int,float)) and math.isfinite(seconds) and seconds>=0:
        h, rem = divmod(int(seconds),3600)
        return f"{h:02}:{rem//60:02}:{rem%60:02}"
    return ""
