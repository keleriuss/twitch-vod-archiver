import io
import json
import subprocess
import tempfile
import unittest
from types import SimpleNamespace
from pathlib import Path
from unittest.mock import patch

import archiver_core as core
import vod_stream as stream


class LocalVod:
    def __init__(self, folder, seconds, segment=1, kind="mpegts"):
        self.folder = folder
        self.dest = folder / "vod.partial.mp4"
        self.cp = folder / "state.json"
        self.requested = []
        subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc2=size=160x90:rate=25",
                        "-f", "lavfi", "-i", "sine=sample_rate=48000", "-t", str(seconds), "-c:v", "libx264",
                        "-threads", "1", "-g", str(round(segment * 25)), "-sc_threshold", "0", "-c:a", "aac",
                        "-f", "hls", "-hls_segment_type", kind, "-hls_time", str(segment), "-hls_list_size", "0",
                        "vod.m3u8"], cwd=folder, check=True)
        self.manifest = (folder / "vod.m3u8").read_text("utf-8")
        self.info = {"formats": [dict(height=90, fps=25, protocol="m3u8_native", format_id="test",
                                      url="https://local/vod.m3u8")]}

    def extract_info(self, url, download):
        return self.info

    def urlopen(self, request):
        name = request.url.rsplit("/", 1)[-1]
        self.requested.append(name)
        return io.BytesIO(self.manifest.encode() if name == "vod.m3u8" else (self.folder / name).read_bytes())

    def record(self, options, *, active=lambda: False, save=core.write_state_file):
        return stream.record(self, "test", self.dest, self.cp, options, active=active,
                             report=lambda *_: None, space=lambda *_: None, save=save)


class RecordingChecks(unittest.TestCase):
    def test_avc_padding_differs_from_a_real_parameter_change(self):
        def signature(pps, width=160):
            def box(tag, body):
                return (len(body) + 8).to_bytes(4, "big") + tag + body
            cfg = bytes.fromhex("0164000bffe1000367640b01") + len(pps).to_bytes(2, "big") + pps
            header = bytes(24) + width.to_bytes(2, "big") + bytes(52)
            entry = box(b"avc1", header + box(b"avcC", cfg) + box(b"pasp", bytes(8)))
            stsd = box(b"stsd", (1).to_bytes(8, "big") + entry)
            return stream.track_signature(stsd, 0, len(stsd))
        pps = bytes.fromhex("68ebe3cb22c0")
        self.assertEqual(signature(pps), signature(pps + bytes(1)))
        self.assertNotEqual(signature(pps), signature(pps[:-1] + b"\x80"))
        self.assertNotEqual(signature(pps), signature(pps, width=320))

    def test_interrupted_ts_and_fragmented_mp4_resume(self):
        for kind in ("mpegts","fmp4"):
            with self.subTest(kind=kind), tempfile.TemporaryDirectory() as tmp:
                vod = LocalVod(Path(tmp), 13, kind=kind)
                dest = vod.dest
                options = dict(start=1, end=12)
                def kill(path, state):
                    core.write_state_file(path,state)
                    if state.get("next"):
                        raise InterruptedError
                with self.assertRaises(InterruptedError):
                    vod.record(options, save=kill)
                with dest.open("ab") as f:
                    f.write(b"interrupted data")
                vod.requested.clear()
                res = vod.record(options)
                self.assertFalse(any(x.startswith(("vod0.", "vod1.")) for x in vod.requested))
                self.assertAlmostEqual(res["from"],1)
                self.assertAlmostEqual(res["to"],12)
                measured = core.validate_vod_file(dest)[0]
                self.assertAlmostEqual(measured,11,delta=0.2)
                for sel in ["v","a"]:
                    probe=subprocess.check_output(["ffprobe","-v","error","-select_streams",sel,"-show_packets",
                        "-show_entries","packet=dts_time","-of","json",str(dest)])
                    stamps=[float(p["dts_time"]) for p in json.loads(probe)["packets"]]
                    self.assertTrue(all(a<b for a,b in zip(stamps,stamps[1:])))

    def test_short_playlist_keeps_only_stable_prefix_and_resumes(self):
        with tempfile.TemporaryDirectory() as tmp:
            vod = LocalVod(Path(tmp), 60)
            full = vod.manifest
            vod.manifest = "#EXTINF:".join(full.split("#EXTINF:")[:7])
            vod.info["duration"] = 60
            with patch.object(stream, "finalize_duration") as finalize:
                with self.assertRaises(ValueError):
                    vod.record({"track": False})
                state = json.loads(vod.cp.read_text("utf-8"))
                self.assertEqual(state["next"], 5)
                self.assertEqual(state["offset"], vod.dest.stat().st_size)
                self.assertNotIn("vod5.ts", vod.requested)
                vod.manifest += "#EXT-X-ENDLIST\n"
                del vod.info["duration"]
                with self.assertRaises(ValueError):
                    vod.record({"track": False})
                finalize.assert_not_called()
            vod.requested.clear()
            vod.manifest = full
            self.assertEqual(vod.record({})["to"], 60)
            self.assertNotIn("vod4.ts", vod.requested)
            self.assertIn("vod5.ts", vod.requested)
            self.assertAlmostEqual(core.validate_vod_file(vod.dest)[0], 60, delta=0.2)

    def test_open_playlist_needs_evidence_but_can_supply_a_clip(self):
        with tempfile.TemporaryDirectory() as tmp:
            vod = LocalVod(Path(tmp), 6)
            vod.manifest = vod.manifest.replace("#EXT-X-ENDLIST", "")
            with self.assertRaises(RuntimeError):
                vod.record({"start": 1})
            self.assertNotIn("vod5.ts", vod.requested)
            with self.assertRaises(ValueError):
                vod.record({"start": 1, "expected_seconds": 60})
            vod.info["duration"] = 60
            vod.cp = vod.folder / "clip.json"
            vod.dest = vod.folder / "clip.partial.mp4"
            clip = vod.record({"start": 1, "end": 6})
            self.assertEqual((clip["from"], clip["to"]), (1, 6))
            self.assertAlmostEqual(core.validate_vod_file(vod.dest)[0], 5, delta=0.2)

    def test_only_current_non_live_duration_can_confirm_open_playlist(self):
        with tempfile.TemporaryDirectory() as tmp:
            vod = LocalVod(Path(tmp), 6)
            vod.manifest = vod.manifest.replace("#EXT-X-ENDLIST", "")
            vod.info.update(duration=6, is_live=True)
            with self.assertRaises(RuntimeError):
                vod.record({})
            vod.info.update(duration=None, is_live=False)
            with self.assertRaises(RuntimeError):
                vod.record({})
            self.assertNotIn("vod5.ts", vod.requested)
            self.assertEqual(vod.record({"expected_seconds": 6})["to"], 6)
            self.assertEqual(vod.requested.count("vod5.ts"), 1)

    def test_live_refresh_and_resume_reject_stable_but_short_endlist(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(stream.time, "sleep"):
            vod = LocalVod(Path(tmp), 6)
            vod.info["duration"] = 6

            def active():
                live = vod.info["duration"] == 6
                vod.info["duration"] = 60  # The next metadata refresh sees the full length.
                return live

            with self.assertRaises(ValueError):
                vod.record({"track": True}, active=active)
            self.assertNotIn("vod5.ts", vod.requested)
            self.assertEqual(json.loads(vod.cp.read_text("utf-8"))["vod_duration"], 60)
            vod.requested.clear()
            del vod.info["duration"]
            with self.assertRaises(ValueError):
                vod.record({"track": True})
            self.assertGreater(vod.requested.count("vod.m3u8"), 1)
            self.assertFalse(any(name.endswith(".ts") for name in vod.requested))

    def test_fractional_segment_boundaries(self):
        for segment, count, options, first, last in ((9.6, 11, {"end": 96}, 0, 10),
                                                     (0.8, 21, {"start": 16}, 20, 21)):
            with self.subTest(segment=segment), tempfile.TemporaryDirectory() as tmp:
                vod = LocalVod(Path(tmp), round(segment * count, 1), segment)
                state = vod.record(options)
                self.assertCountEqual([n for n in vod.requested if n.endswith(".ts")],
                                      [f"vod{i}.ts" for i in range(first, last)])
                self.assertEqual(state["from"], first * segment)
                self.assertEqual(state["to"], last * segment)
                self.assertAlmostEqual(core.validate_vod_file(vod.dest)[0], (last - first) * segment, delta=0.2)

    def test_public_vod_matches_active_broadcast_without_helix(self):
        from unittest.mock import Mock
        client = Mock()
        gql = client.get_info_extractor.return_value._download_base_gql
        for stream_info, expected in (({"archiveVideo": {"id": "123"}}, True),
                                      ({"archiveVideo": {"id": "999"}}, False),
                                      (None, False), ({"archiveVideo": None}, None)):
            gql.return_value = {"data": {"video": {"id": "123", "broadcastType": "ARCHIVE",
                                                  "owner": {"stream": stream_info}}}}
            self.assertIs(stream.is_active_vod(client, "123"), expected)
        gql.return_value = {"data": {"video": None}, "errors": [{"message": "failed"}]}
        with self.assertRaises(RuntimeError):
            stream.is_active_vod(client, "123")

    def test_growing_playlist_waits_for_final_tail(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            fmt = dict(height=720, fps=50, protocol="m3u8_native", format_id="source", url="playlist")
            rows = [(n,n+1,(f"https://test/{n}.ts", None), None,False) for n in range(6)]
            snapshots = [rows[:3], rows[:4], rows, rows, rows, rows]
            fetched, progress = [], []
            def fetch(_, fmt, item, unmute):
                fetched.append(item[0])
                return b"test", False
            def append(out, data, state):
                out.write(data)
                state["sequence"] += 1
            with patch.object(stream, "variants", return_value=[fmt]), \
                    patch.object(stream, "playlist", side_effect=[(s,True) for s in snapshots]), \
                    patch.object(stream, "fetch_segment", side_effect=fetch), \
                    patch.object(stream, "finalize_duration"), patch.object(stream, "append_batch", side_effect=append), \
                    patch.object(stream.subprocess, "run", return_value=SimpleNamespace(returncode=0, stdout=b"data")), \
                    patch.object(stream.time, "sleep"):
                live = iter([True,False,False,False,False,False])
                state = stream.record(None, "url", folder/"vod.mp4", folder/"cp.json", {"track":True},
                    active=lambda:next(live), report=lambda msg,_:progress.append(msg),
                    save=core.write_state_file, space=lambda *_:None)
            self.assertEqual(sorted(fetched), [r[2][0] for r in rows])
            self.assertEqual(state["to"], 6)
            self.assertIn("Очікування нових фрагментів Twitch", progress)

    def test_unmute_falls_back_without_losing_segment(self):
        response = SimpleNamespace(status=403, reason="Forbidden")
        muted = "https://test/7-muted.ts"
        with patch.object(stream, "fetch", side_effect=[stream.HTTPError(response),b"quiet"]) as fetch:
            self.assertEqual(stream.fetch_segment(None, {}, (muted,None), True), (b"quiet",True))
            self.assertEqual([call.args[1] for call in fetch.call_args_list],
                             ["https://test/7-unmuted.ts",muted])
        with patch.object(stream, "fetch", return_value=b"sound") as fetch:
            self.assertEqual(stream.fetch_segment(None, {}, (muted,None), True), (b"sound",False))
            self.assertEqual(fetch.call_count, 1)
