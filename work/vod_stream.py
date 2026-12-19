"""Download Twitch HLS in bounded batches and checkpoint complete MP4 fragments."""
from ui_language import tr
import hashlib
import json
import math
import os
import re
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from urllib.parse import urljoin, urlsplit, urlunsplit

import m3u8
import yt_dlp
from yt_dlp.networking import Request
from yt_dlp.networking.exceptions import HTTPError, TransportError

BEST = "Найкраща доступна"
JOB_ID = r"(?:[0-9]+(?:_clip_[0-9]+_(?:[0-9]+|end))?|file_[0-9a-f]{32})"


def open_twitch(cookies):
    return yt_dlp.YoutubeDL({"cookiefile": cookies or None, "quiet": True, "no_warnings": True,
                             "socket_timeout": 30, "noplaylist": True})


def is_active_vod(client, video_id):
    """Match the playing broadcast to this VOD. Missing archive metadata is inconclusive."""
    query = """query VodBroadcast($id: ID!) {
        video(id: $id) { id broadcastType owner { stream { archiveVideo { id } } } }
    }"""
    extractor = client.get_info_extractor("TwitchVod")
    reply = extractor._download_base_gql(video_id, {"query": query, "variables": {"id": video_id}},
                                         "Checking Twitch broadcast status")
    video = (reply.get("data") or {}).get("video")
    if reply.get("errors") or not video or video.get("id") != video_id:
        raise RuntimeError(tr('Twitch не підтвердив стан цього VOD. Незавершений запис збережено.'))
    if video.get("broadcastType") in ("HIGHLIGHT", "UPLOAD"):
        return False
    owner = video.get("owner") or {}
    if "stream" not in owner:
        return None
    if owner["stream"] is None:
        return False
    current = (owner["stream"].get("archiveVideo") or {}).get("id")
    return current == video_id if current else None


def variants(client, url):
    info = client.extract_info(url, download=False)
    formats = [dict(f, vod_title=info.get("title"), vod_date=info.get("upload_date"),
                    vod_duration=info.get("duration"),
                    vod_live=info.get("is_live") is True or info.get("live_status") == "is_live")
               for f in info["formats"] if f.get("protocol", "").startswith("m3u8") and f.get("height")
               and f.get("acodec") != "none" and f.get("vcodec") != "none"]
    if not formats:
        raise ValueError(tr('Twitch не надав HLS із відео та звуком.'))
    return sorted(formats, key=lambda f: (f["height"], f.get("fps") or 0, f.get("tbr") or 0), reverse=True)


def label(fmt):
    fps = fmt.get("fps")
    return f'{fmt["height"]}p' + (f"{fps:g}" if fps else "")


def timecode(value):
    if not value.strip():
        return None
    fields = value.strip().split(":")
    if len(fields) > 3 or any(not re.fullmatch("[0-9]{1,7}", v) for v in fields):
        raise ValueError(tr('Введіть секунди або час у форматі ГГ:ХХ:СС.'))
    seconds = int(fields[0])
    for field in fields[1:]:
        if int(field) >= 60:
            raise ValueError(tr('Хвилини та секунди після двокрапки мають бути менші за 60.'))
        seconds = seconds * 60 + int(field)
    return seconds


def boxes(data, start=0, end=None):
    end = len(data) if end is None else end
    while start < end:
        length = int.from_bytes(data[start:start + 4], "big")
        if length < 8 or start + length > end:
            raise ValueError(tr('Неповний блок фрагментованого MP4.'))
        yield bytes(data[start + 4:start + 8]), start + 8, start + length
        start += length


def number(data, pos):
    return int.from_bytes(data[pos:pos + 4], "big")


def _avc_description(samples: bytes) -> bytes:
    """Ignore trailing Annex B padding in AVC parameter sets for comparison only."""
    # One VisualSampleEntry with a 78-byte fixed header after its box header.
    if (len(samples) < 94 or number(samples, 4) != 1 or samples[12:16] != b"avc1"
            or number(samples, 8) != len(samples) - 8):
        return samples
    for tag, start, end in boxes(samples, 94):
        if tag != b"avcC" or end - start < 7 or samples[start] != 1:
            continue
        pos = start + 5
        config = bytearray(samples[start:pos])
        for kind in (7, 8):  # sequence and picture parameter sets
            if pos >= end:
                return samples
            config.append(samples[pos])
            count = samples[pos] & (31 if kind == 7 else 255)
            pos += 1
            for _ in range(count):
                size = int.from_bytes(samples[pos:pos + 2], "big")
                pos += 2
                if size < 2 or pos + size > end or samples[pos] & 31 != kind:
                    return samples
                nal = samples[pos:pos + size].rstrip(b"\x00")
                if len(nal) < 2:
                    return samples
                config.extend(len(nal).to_bytes(2, "big"))
                config.extend(nal)
                pos += size
        config.extend(samples[pos:end])
        removed = end - start - len(config)
        if not removed:
            return samples
        return (samples[:8] + (len(samples) - 8 - removed).to_bytes(4, "big")
                + samples[12:start - 8] + (8 + len(config)).to_bytes(4, "big")
                + b"avcC" + bytes(config) + samples[end:])
    return samples


def track_signature(data, start, end):
    """Compare track IDs, time bases and sample descriptions across batches.

    Edit lists only apply at the beginning of the complete file. FFmpeg computes
    them separately for each batch, depending on its first video/audio packets.
    """
    fields = []
    def visit(start, end):
        for tag, a, b in boxes(data, start, end):
            if tag in (b"trak", b"mdia", b"minf", b"stbl"):
                visit(a, b)
            elif tag in (b"mdhd", b"tkhd"):
                offset = a + (20 if data[a] == 1 else 12)
                fields.append(tag + data[offset:offset + 4])
            elif tag == b"stsd":
                samples = _avc_description(bytes(data[a:b]))
                samples = re.sub(rb"\x00\x00\x00\x14btrt.{12}", b"btrt", samples, flags=re.S)
                samples = re.sub(rb"(\x04\x80\x80\x80.[\x40\x66-\x68]\x15...).{8}", rb"\1", samples, flags=re.S)
                fields.append(tag + samples)
    visit(start, end)
    return hashlib.sha256(b"".join(fields)).hexdigest()


def append_batch(out, data, state):
    # FFmpeg restarts each batch at zero. Advance each track by its exact sample durations.
    for name, pos, end in boxes(data):
        if name in (b"ftyp", b"moov"):
            if name == b"moov":
                # Estimated bitrate varies per batch. Ignore bitrate hints, keep codec
                # configuration, track IDs, dimensions, and time bases in the fingerprint.
                digest = track_signature(data, pos, end)
                if state.setdefault("init", digest) != digest:
                    raise ValueError(tr('Параметри доріжок змінилися під час запису.'))
            if not state["offset"]:
                out.write(data[pos-8:end])
        elif name == b"moof":
            for child, i, j in boxes(data, pos, end):
                if child == b"mfhd":
                    state["sequence"] += 1
                    data[i+4:i+8] = state["sequence"].to_bytes(4, "big")
                if child != b"traf":
                    continue
                default = 0
                for tag, a, b in boxes(data, i, j):
                    flags = number(data, a) & 0xffffff
                    if tag == b"tfhd":
                        track = str(number(data, a+4))
                        cursor = a+8 + (8 if flags & 1 else 0) + (4 if flags & 2 else 0)
                        default = number(data, cursor) if flags & 8 else 0
                    elif tag == b"tfdt":
                        width = 8 if data[a] else 4
                        data[a+4:a+4+width] = state["ticks"].get(track, 0).to_bytes(width, "big")
                    elif tag == b"trun":
                        count = number(data, a+4)
                        cursor = a+8 + (4 if flags & 1 else 0) + (4 if flags & 4 else 0)
                        stride = 4 * ((flags >> 8) & 15).bit_count()
                        if cursor + count * stride > b:
                            raise ValueError(tr('Пошкоджена таблиця кадрів MP4.'))
                        duration = (sum(number(data, cursor+k*stride) for k in range(count))
                                    if flags & 0x100 else count * default)
                        if duration <= 0:
                            raise ValueError(tr('Невідома тривалість доріжки MP4.'))
                        state["ticks"][track] = state["ticks"].get(track, 0) + duration
            out.write(data[pos-8:end])
        elif name == b"mdat":
            out.write(data[pos-8:end])


def finalize_duration(path, ticks):
    """Set mvhd duration in place so Windows can open and seek the completed movie."""
    with path.open("r+b") as out:
        while header := out.read(8):
            size = number(header, 0)
            if len(header) != 8 or size < 8 or header[4:] not in (b"ftyp", b"moov"):
                break
            if header[4:] == b"ftyp":
                out.seek(size - 8, os.SEEK_CUR)
                continue
            position = out.tell()
            data = out.read(size - 8)
            scales = {}
            movie = None
            for tag, a, b in boxes(data):
                if tag == b"mvhd":
                    cursor = a + (20 if data[a] else 12)
                    movie = (cursor + 4, number(data, cursor), 8 if data[a] else 4)
                elif tag == b"trak":
                    track = scale = None
                    for child, c, d in boxes(data, a, b):
                        if child == b"tkhd":
                            track = str(number(data, c + (20 if data[c] else 12)))
                        elif child == b"mdia":
                            for name, e, _ in boxes(data, c, d):
                                if name == b"mdhd":
                                    scale = number(data, e + (20 if data[e] else 12))
                    if track and scale:
                        scales[track] = scale
            if not movie or not ticks or not ticks.keys() <= scales.keys():
                break
            offset, scale, width = movie
            duration = max(round(value * scale / scales[track]) for track, value in ticks.items())
            out.seek(position + offset)
            out.write(duration.to_bytes(width, "big"))
            out.flush()
            os.fsync(out.fileno())
            return
    raise ValueError(tr('Не вдалося записати тривалість у заголовок MP4.'))


def fetch(client, url, headers, byte_range=None):
    opts = dict(headers)
    if byte_range:
        length, sep, offset = byte_range.partition("@")
        if not sep:
            raise ValueError(tr('Не вдалося визначити початок діапазону HLS.'))
        opts["Range"] = f"bytes={offset}-{int(offset)+int(length)-1}"
    with client.urlopen(Request(url, headers=opts)) as response:
        if byte_range and response.status != 206:
            raise ValueError(tr('Сервер не повернув потрібний діапазон HLS.'))
        data = response.read()
        if not data or (byte_range and len(data) != int(length)):
            raise ValueError(tr('Неповний фрагмент Twitch.'))
        return data


def fetch_segment(client, fmt, item, unmute):
    url, span = item
    headers = fmt.get("http_headers") or {}
    parsed = urlsplit(url)
    muted = "-muted." in parsed.path or "-unmuted." in parsed.path
    if muted:
        muted_path = parsed.path.replace("-unmuted.", "-muted.")
        if unmute or "-unmuted." in parsed.path:
            alternate = urlunsplit(parsed._replace(path=muted_path.replace("-muted.", "-unmuted.")))
            try:
                return fetch(client, alternate, headers, span), False
            except HTTPError as exc:
                if exc.status not in (401, 403, 404, 410):
                    raise
        url = urlunsplit(parsed._replace(path=muted_path))
    for attempt in range(31):
        try:
            return fetch(client, url, headers, span), muted
        except (TransportError, HTTPError) as exc:
            if attempt == 30 or getattr(exc, "status", None) in (401, 403):
                raise
            time.sleep(min(5, attempt+1))


def playlist(client, fmt):
    url = fmt["url"]
    manifest = m3u8.loads(fetch(client, url, fmt.get("http_headers") or {}).decode("utf-8-sig"), uri=url)
    if manifest.media_sequence != 0:
        raise ValueError(tr('Плейлист не починається з початку VOD.'))
    items = []
    elapsed = Decimal(0)
    last_url, next_offset = None, 0
    for seg in manifest.segments:
        if (seg.key and seg.key.method != "NONE") or getattr(seg, "gap_tag", False):
            raise ValueError(tr('Зашифрований або пропущений фрагмент VOD.'))
        uri = urljoin(url, seg.uri)
        span = seg.byterange
        if span:
            if "@" not in span:
                if uri != last_url:
                    raise ValueError(tr('Помилка діапазону HLS.'))
                span += f"@{next_offset}"
            length, offset = map(int, span.split("@"))
            next_offset = offset + length
        last_url = uri
        init = seg.init_section
        # Sum decimal EXTINF values before converting boundaries to JSON-compatible seconds.
        start = float(elapsed)
        elapsed += Decimal(str(seg.duration))
        items.append((start, float(elapsed), (uri, span),
                      (urljoin(url, init.uri), init.byterange) if init else None, seg.discontinuity))
    return items, manifest.is_endlist


def record(client, url, dest, checkpoint, options, *, active, report, save, space, check_pause=None):
    """Publish only complete batches; a crash before the JSON commit rolls the file back."""
    start = options.get("start", 0)
    stop = options.get("end")
    follow = options.get("track", False)
    state = (json.loads(checkpoint.read_text("utf-8")) if checkpoint.exists() else
             {"offset": 0, "next": None, "sequence": 0, "ticks": {}, "muted": 0})
    if dest.is_symlink() or (state["offset"] and (not dest.exists() or dest.stat().st_size < state["offset"])):
        raise ValueError(tr('Файл незавершеного запису пошкоджено.'))
    if not checkpoint.exists() and dest.exists():
        raise FileExistsError(tr('Знайдено сторонній незавершений файл: {0}').format(dest))
    if state.setdefault("destination", str(dest.resolve())) != str(dest.resolve()):
        raise ValueError(tr('Поверніть попередню папку для продовження запису.'))
    save(checkpoint, state)
    choices = variants(client, url)
    quality = options.get("quality", BEST)
    candidates = [f for f in choices if (quality == BEST or label(f) == quality or
                  quality == str(f["height"])+"p") and
                  ("format" not in state or f["format_id"] == state["format"])]
    if not candidates:
        raise ValueError(tr('Вибрана якість {0} недоступна.').format(quality))
    fmt = candidates[0]
    state.update(vod_title=fmt.get("vod_title"), vod_date=fmt.get("vod_date"))
    state["format"] = fmt["format_id"]
    stable = 0
    previous_tail = None
    with dest.open("r+b" if dest.exists() else "w+b") as out, ThreadPoolExecutor(max_workers=8) as pool:
        out.truncate(state["offset"])
        out.seek(state["offset"])
        while True:
            items, ended = playlist(client, fmt)
            if not items:
                raise ValueError(tr('Плейлист порожній.'))
            idx = state["next"]
            if idx is None:
                idx = next((i for i, row in enumerate(items) if row[1] > start), len(items))
            if idx > len(items):
                raise ValueError(tr('Twitch повернув коротший плейлист під час відновлення.'))
            if idx and state.get("last"):
                last = items[idx-1]
                if [urlsplit(last[2][0]).path, last[2][1], round(last[1], 3)] != state["last"]:
                    raise ValueError(tr('Змінилися межі раніше записаних фрагментів.'))
                state["to"] = last[1]
            live = active() if follow else fmt.get("vod_live", False)
            was_live = state.get("was_live", False) or live is not False
            # A previous duration is a lower bound, not proof that a growing archive has ended.
            current = max((v for v in (fmt.get("vod_duration"), options.get("expected_seconds"))
                           if type(v) in (int, float) and math.isfinite(v) and v > 0), default=0)
            expected = max(current, state.get("vod_duration", 0))
            if expected != state.get("vod_duration") or was_live != state.get("was_live"):
                state.update(vod_duration=expected, was_live=was_live)
                save(checkpoint, state)
            length = items[-1][1]
            tail = (len(items), round(length, 3), urlsplit(items[-1][2][0]).path, items[-1][2][1])
            stable = stable + 1 if live is False and previous_tail == tail else 0
            if follow:
                finalized = live is False and (stable >= 3 or (ended and not was_live))
            elif stop is not None:
                finalized = stop <= length + 0.5
            else:
                finalized = not live and (ended or (current > 0 and abs(current - length) <= 1))
            short = stop is None and expected - length > min(expected * 0.1, max(10, expected * 0.01))
            # Never commit a mutable tail, even if this snapshot incorrectly has ENDLIST.
            available = len(items) - int(not finalized or short)
            if idx < available:
                seconds_left = min(stop or items[-1][1], items[-1][1]) - items[idx][0]
                space(dest.parent, int(max(0, seconds_left) * (fmt.get("tbr") or 0) * 125))
            while idx < available and (stop is None or items[idx][0] < stop):
                if check_pause:
                    check_pause()
                batch = [items[idx]]
                for row in items[idx+1:min(idx+8, available)]:
                    if row[3] != batch[0][3] or row[4] or (stop is not None and row[0] >= stop):
                        break
                    batch.append(row)
                space(dest.parent, 0)
                source = bytearray()
                if batch[0][3]:
                    init_url, init_range = batch[0][3]
                    source.extend(fetch(client, init_url, fmt.get("http_headers") or {}, init_range))
                downloads = pool.map(lambda row: fetch_segment(client, fmt, row[2], options.get("unmute")), batch)
                for row, (data, muted) in zip(batch, downloads):
                    source.extend(data)
                    state["muted"] += int(muted)
                    if not muted and any(marker in urlsplit(row[2][0]).path for marker in ("-muted.", "-unmuted.")):
                        state["restored"] = state.get("restored", 0) + 1
                result = subprocess.run(["ffmpeg","-nostdin","-v","error","-xerror","-i","pipe:0","-map","0:v:0",
                    "-map","0:a?","-c","copy","-bsf:a","aac_adtstoasc","-movflags",
                    "delay_moov+default_base_moof+frag_keyframe+skip_trailer","-movie_timescale","1000","-f","mp4","pipe:1"],
                    input=source, capture_output=True, creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
                if result.returncode:
                    raise ValueError(result.stderr.decode("utf-8","replace")[-400:])
                before = state["sequence"]
                append_batch(out, bytearray(result.stdout), state)
                if state["sequence"] == before:
                    raise ValueError(tr('FFmpeg не повернув медіафрагментів.'))
                out.flush()
                os.fsync(out.fileno())
                idx += len(batch)
                state.setdefault("from", batch[0][0])
                state.update(next=idx, offset=out.tell(), to=batch[-1][1],
                             last=[urlsplit(batch[-1][2][0]).path,batch[-1][2][1],round(batch[-1][1],3)])
                save(checkpoint, state)
                report(tr('Завантаження VOD'), min(99,int(100*(state["to"]-start) /
                       max(1,min(stop or items[-1][1],items[-1][1])-start))))
            reached = stop is not None and state.get("to", 0) >= stop
            if reached or finalized or not follow:
                if short:
                    raise ValueError(tr('Тривалість плейлиста {0:.1f} с, Twitch повідомляє {1:.1f} с. Незавершений запис збережено.').format(length, expected))
                if stop is None and not finalized:
                    raise RuntimeError(tr('Twitch не підтвердив стан цього VOD. Незавершений запис збережено.'))
                break
            previous_tail = tail
            report(tr('Очікування нових фрагментів Twitch'), None)
            for _ in range(30):
                if check_pause:
                    check_pause()
                time.sleep(1)
            # Signed playlist URLs may expire during a long broadcast.
            fmt = next(f for f in variants(client,url) if f["format_id"] == state["format"])
    if state.get("to",0) <= start or (stop is not None and stop > items[-1][1]+0.5):
        raise ValueError(tr('Вибраний діапазон виходить за межі доступного запису.'))
    finalize_duration(dest, state["ticks"])
    return state


