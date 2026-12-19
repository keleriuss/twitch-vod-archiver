"""Smoke-test a copy of the actual Linux renderer under Xvfb with demo data only."""
from pathlib import Path
import json
import select
import shutil
import subprocess
import sys
import tempfile


def run(folder, language, theme):
    proc = subprocess.Popen(["./ArchiveWindow", "Twitch VOD Archiver · Linux UI test"],
                            cwd=folder, bufsize=0, stdin=subprocess.PIPE, stdout=subprocess.PIPE)
    try:
        def receive():
            if not select.select([proc.stdout], [], [], 25)[0]:
                raise TimeoutError("No renderer response")
            raw = proc.stdout.readline()
            assert raw, proc.poll()
            return json.loads(raw)

        def send(data):
            proc.stdin.write(json.dumps(data).encode() + b"\n")
            proc.stdin.flush()

        assert receive()["cmd"] == "ready"
        send(dict(settings=dict(language=language, theme=theme, STREAMER_LOGIN="example",
                                ARCHIVE_MODE="disk", VOD_QUALITY="best", daily_time="09:00"),
                  protected={}, labels={}, hints={}, guides={}))
        send(dict(schedule=dict(linux=True, enabled=True, time="09:00", info=dict(timer="active"))))
        send(dict(records=[]))
        send(dict(transfer=dict(active=False, paused=False, stage="", title="", phase="")))
        assert receive()["cmd"] == "presented"
        reply = receive()
        assert reply.get("cmd") == "uitest" and reply["ok"], reply
        print("WebKitGTK desktop passed", language, theme, flush=True)
        proc.stdin.write(b"exit\n")
        proc.stdin.flush()
        assert proc.wait(8) == 0
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait()


with tempfile.TemporaryDirectory() as tmp:
    target = Path(tmp) / "desktop"
    shutil.copytree(Path(sys.argv[1]), target)
    with (target / "view" / "linux.js").open("a", encoding="utf8") as script:
        script.write(r"""
window.addEventListener("DOMContentLoaded", () => {
  const post = window.chrome.webview.postMessage;
  window.chrome.webview.postMessage = m => {
    post(m);
    if (m !== "present") return;
    setTimeout(() => {
      try {
        const main = document.querySelector('main');
        if (!main.innerText.includes("systemd") || !main.innerText.includes("example"))
          throw Error("schedule: "+main.innerText.slice(0,160));
        for (const i of [0,2,3,1]) {
          document.querySelector('[data-act="nav:'+i+'"]').click();
          if(!main.innerText.trim() || main.scrollWidth > main.clientWidth+3)
            throw Error("layout: "+i+" "+main.innerText.slice(0,90));
        }
        document.querySelector('[data-act="nav:0"]').click();
        document.querySelector('[data-act="add"]').click();
        if(!document.querySelector('#modal').open) throw Error('add recording');
        post({cmd:"uitest",ok:true});
      } catch(e) { post({cmd:"uitest",ok:false,error:String(e)}); }
    }, 100);
  };
});
""")
    for lang, theme in [("uk", "dark"), ("en", "light")]:
        run(target, lang, theme)
