"""Private local pipe between the local renderer and the archive controller."""
from pathlib import Path
import sys,json,subprocess,threading,queue,re,time,base64
from datetime import datetime
import connection_help, about, ui_language, updater
from ui_language import tr,display_saved_message
from recording import duration_text
from windows_ui import native_error

LOG_ENTRY = re.compile(r"^(.*?\d\d:\d\d:\d\d)(?:[,.]\d+)?[ \t]+(DEBUG|INFO|WARNING|ERROR|CRITICAL)[ \t]+(.*)")


def log_rows(text, today):
    rows=[]
    for line in text.splitlines():
        match=LOG_ENTRY.match(line)
        if match:
            stamp,level,msg=match.groups()
            if stamp.startswith(today):stamp=stamp[-8:]
            rows.append([stamp,{"WARNING":"warn","ERROR":"error","CRITICAL":"error"}.get(level,"info"),display_saved_message(msg)])
        elif rows:rows[-1][2]+="\n"+line
        elif line.strip():rows.append(["—","info",line])
    return rows[::-1]


def can_install(release):
    return bool(isinstance(release, about.Release) and release.download
                and re.fullmatch(r"sha256:[0-9a-f]{64}", release.digest or "")
                and 0 < release.size <= updater.MAX_DOWNLOAD)


class Desktop:
    def __init__(self,ui,api):
        self.u,self.a=ui,api
        self.ready=False
        self.initialized=threading.Event()
        self.responses={}
        self.last={}
        self.events=queue.Queue()
        self.ready_deadline=time.monotonic()+35
        self.serial=0
        self.ids={}
        self.thumb_keys=set()
        self.loading=set()
        self.picking=None
        self.chosen=None
        self.last_list=None
        self.messages=[]
        self.progress_at=0
        folder=Path(getattr(sys,"_MEIPASS",Path(__file__).resolve().parent))/"desktop"
        if api.WINDOWS:
            command = [str(folder / "ArchiveWindow.exe")]
            options = {"creationflags": subprocess.CREATE_NO_WINDOW, "stderr": subprocess.DEVNULL}
        else:
            command = [str(folder / "ArchiveWindow"), "Twitch VOD Archiver · " + api.version_label()]
            options = {"env": api.linux_host_environment()}
        self.proc = subprocess.Popen(command, cwd=folder, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                     encoding="utf-8", bufsize=1, **options)
        def read():
            try:
                for line in self.proc.stdout:
                    try:
                        if line.startswith("picked:"):
                            path=base64.b64decode(line[7:].strip(),validate=True).decode("utf-8")
                            self.events.put({"cmd":"picked","path":path})
                            continue
                        item=json.loads(line)
                        if isinstance(item,dict) and item.get("cmd")=="picked":
                            continue  # Only a native picker may supply a local path.
                        if isinstance(item,dict):self.events.put(item)
                    except ValueError:continue
            finally:self.events.put({"cmd":"exit"})
        threading.Thread(target=read,daemon=True).start()
        ui.root.after(25,self.pump)
        ui.root.after(200,self.watch)

    def shutdown(self):
        if self.proc.poll() is None:
            try:self.proc.stdin.write("exit\n");self.proc.stdin.flush()
            except (OSError,ValueError):pass
            try:self.proc.wait(3)
            except subprocess.TimeoutExpired:self.proc.terminate()

    def send(self,payload):
        if not self.ready:return
        try:
            self.proc.stdin.write(json.dumps(payload,ensure_ascii=False,allow_nan=False,separators=(",",":"))+"\n")
            self.proc.stdin.flush()
        except (OSError,ValueError):pass

    def changed(self,name,data):
        if data!=self.last.get(name):
            self.send({name:data})
            self.last[name]=data

    def prompt(self,title,message,kind="notice",choices=None):
        if not self.ready:return None
        self.serial+=1
        key=str(self.serial)
        done=threading.Event()
        box=[done,None]
        self.responses[key]=box
        self.send({"prompt":dict(id=key,title=title,message=message,kind=kind,choices=choices)})
        self.u.root.mainloop(until=done)
        self.responses.pop(key,None)
        return box[1]

    def pump(self):
        u=self.u
        u.root.after(35,self.pump)
        try:m=self.events.get_nowait()
        except queue.Empty:return
        cmd=m.get("cmd")
        if cmd in ("exit","failed"):
            for v,_ in self.responses.values():v.set()
            if not self.ready or cmd=="failed":
                if sys.platform != "win32":
                    native_error("WebKitGTK",tr("Не вдалося запустити інтерфейс Linux. Перевірте WebKitGTK 4.1."))
                else:
                    native_error("WebView2",tr("Не вдалося запустити новий інтерфейс. Перевірте Microsoft Edge WebView2 Runtime."))
            self.ready=False
            u.root.destroy()
            return
        if cmd=="answer":
            box=self.responses.get(str(m.get("id")))
            if box:
                box[1]=m.get("value")
                box[0].set()
            return
        if self.responses:return
        try:self.dispatch(cmd,m)
        except (KeyError,ValueError,TypeError,OSError,RuntimeError) as exc:
            if self.ready:self.send({"error":str(exc) or tr("Перевірте введені дані.")})

        finally:
            # Validation, cancelled confirmations and exceptions must all unlock the form.
            if cmd in ("submit","local") and self.ready:self.send({"submissionFinished":True})

    def settings(self):
        u=self.u
        data=u._collect()
        hidden={k:bool(data.pop(k,None)) for k in self.a.PRIVATE_FIELDS}
        data.update(language=u.language,theme=u.active_theme)
        self.send({"settings":data,"protected":hidden,"labels":{k:tr(v) for k,v in self.a.FIELDS.items()},
                   "hints":{k:connection_help.hint(k) for k in connection_help.HINTS},
                   "guides":{k:connection_help.guide(k) for k in connection_help.SITES}})
        if u.language=="en":self.send({"dictionary":{k:v for k,v in ui_language.ENGLISH.items() if isinstance(v,str) and len(k)<170}})

    def apply(self,data):
        u=self.u
        # Validate the complete edit before changing any controller fields.
        if "ARCHIVE_MODE" in data and data["ARCHIVE_MODE"] not in ("both", "disk", "telegram"):
            raise ValueError(tr("Вибери принаймні одне місце збереження: диск або Telegram."))
        if "ALBUM_SIZE" in data and not re.fullmatch(r"[1-9]|10", str(data["ALBUM_SIZE"])):
            raise ValueError(tr("Кількість частин в альбомі має бути цілим числом від 1 до 10."))
        for k,v in data.items():
            if k in u.vars and isinstance(v,str):
                u.vars[k].set(tr(v) if k=="VOD_QUALITY" else v)
        if data.get("ARCHIVE_MODE") in ("both","disk","telegram"):
            u.save_original.set(data["ARCHIVE_MODE"]!="telegram")
            u.send_telegram.set(data["ARCHIVE_MODE"]!="disk")
        if "ALBUM_SIZE" in data:u.data["ALBUM_SIZE"]=str(data["ALBUM_SIZE"])

    def dispatch(self,cmd,m):
        u,a=self.u,self.a
        if cmd=="ready":
            self.ready=True
            self.last={};self.last_list=None
            self.settings()
            self.watch_now()
            if a.WINDOWS:
                self.initialized.set()
        elif cmd=="presented" and self.ready:
            self.initialized.set()
        elif cmd=="close":
            if u.telegram_busy:
                self.prompt("Telegram",tr("Зачекайте, триває підключення до Telegram."));return
            try:
                self.apply(m.get("changes",{}))
            except ValueError as exc:
                if not self.prompt(tr("Налаштування"),tr("{0}\n\nЗакрити без збереження змін?").format(exc),"confirm"):
                    return
            u._close()
        elif cmd=="theme" and m.get("value") in ("system","light","dark"):
            u.theme_mode.set(m["value"]);u._choose_theme()
        elif cmd=="language" and m.get("value") in ("en","uk"):
            self.apply(m.get("changes",{}))
            u._choose_language(m["value"])
            self.last.clear();self.last_list=None;self.settings()
        elif cmd=="save":
            self.apply(m["changes"])
            if u._save():
                self.settings();self.send({"saved":True})
        elif cmd=="browse":
            field=m.get("key")
            if field not in ("DOWNLOAD_DIR","ARCHIVE_DIR","TWITCH_COOKIES"):return
            self.pick(field)
        elif cmd=="login":
            self.apply(m.get("changes",{}));u._login(choose=m.get("choose") is True)
        elif cmd=="pickFile":
            self.pick("video")
        elif cmd=="picked":
            field,self.picking=self.picking,None
            if field and m["path"]:
                if field=="video":
                    file=Path(m["path"]).resolve(strict=True)
                    size=file.stat().st_size
                    self.chosen=file
                    self.send({"file":{"name":file.name,"size":size}})
                else:self.send({"picked":{field:m["path"]}})
        elif cmd=="probe":
            url=m.get("value","").strip()
            u.vod_url.set(url if u._video_id(url) else "")
        elif cmd=="submit":
            d=m["draft"]
            video=u._video_id(d["url"])
            if not video:raise ValueError(tr("Вставте посилання на запис Twitch."))
            start,end=self.times(d)
            key=f"{video}_clip_{start}_{end or 'end'}" if start or end else video
            opts=dict(start=start,end=end,track=bool(d["track"]),unmute=bool(d["sound"]),
                      quality=d["quality"],archive_mode={"both":"both","disk":"disk","tg":"telegram"}[d["dest"]])
            if d["clip"]:opts["skip_full"]=bool(d.get("skip")) and opts["archive_mode"]!="disk"
            if u._queue_vod(key,opts):
                u.vod_url.set("");self.send({"submitted":True})
        elif cmd=="local":
            if not self.chosen:raise ValueError(tr("Спочатку виберіть файл."))
            d=m["draft"]
            start,end=self.times(d)
            error=a.validate({**u._collect(),"ARCHIVE_MODE":"telegram"})
            if error:raise ValueError(error)
            excerpt={"start":start,"end":end} if d["clip"] else None
            if u._enqueue_local(self.chosen,excerpt,d["url"] if d["skip"] else None):
                u._refresh_history()
                self.chosen=None;self.send({"submitted":True})
        elif cmd=="pause":
            if u.paused_display:u._resume_displayed()
            elif u.active_display:u._pause_active()
        elif cmd in ("retry","open","remove","delete","resume","thumb"):
            key=self.ids.get(m.get("id"))
            if not key or key not in u.table.rows or not re.fullmatch(r"(?:[0-9]+(?:_clip_[0-9]+_(?:end|[0-9]+))?|file_[0-9a-f]{32})",key):return
            if cmd=="thumb":
                path=u.state_snapshot.get("seen",{}).get(key,{}).get("original_path")
                if path:self.thumb_keys.add((m["id"],path))
                return
            u.table.current=key
            if cmd=="retry":u._retry_vod()
            elif cmd=="open":u._open_original()
            elif cmd=="resume":u._resume_job(key)
            else:u._remove_selected(from_library=cmd=="delete")
        elif cmd=="log":u._refresh_log()
        elif cmd=="schedule":
            action=m["action"]
            if action=="refresh":u._check_schedule();return
            self.apply(m["changes"])
            if action=="toggle":u._toggle_schedule()
            elif action=="apply":
                if u.schedule_enabled:u._schedule()
                elif u._save(update_schedule=False):u.schedule_time=u.vars["daily_time"].get();self.send({"saved":True})
            elif action=="channel":u._run()
            elif action=="preferences":
                data=u._collect()
                a.save_config({**a.read_config(),**{k:data[k] for k in ("FIRST_RUN_DOWNLOADS","VOD_TRACK")}})
                for k in ("FIRST_RUN_DOWNLOADS","VOD_TRACK"):u.saved_settings[k]=data[k]
                self.send({"saved":True})
        elif cmd=="about":
            key=m["key"]
            if key=="update":u._check_update()
            elif key=="later":u._dismiss_update()
            elif key=="install":
                if u._installing or u._update_pending or not can_install(u._update_result):return
                self.apply(m.get("changes",{}))
                u._install_update()
            elif key=="licenses":u._about_licenses()
            elif key in ("bug","idea"):u._about_link(about.feedback_url(key,u.language,a.VERSION,a.BUILD))
            elif key=="project_chat":u._about_link(about.PROJECT_CHAT)
            elif key=="project_channel":u._about_link(about.PROJECT_CHANNEL)
            elif key=="jar":u._about_link(about.JAR)
            elif key in ("star","github"):u._about_link(about.REPO)
            elif key=="manual":u._about_link(about.guide_url(u.language))
            elif key=="license":u._about_link(about.REPO+"/blob/main/LICENSE")
            elif key in connection_help.SITES:u._about_link(connection_help.SITES[key])
            elif key=="notes" and isinstance(getattr(u,"_update_result",None),about.Release):u._about_link(u._update_result.url)
        elif cmd=="cancelFile":self.chosen=None;self.picking=None

    @staticmethod
    def times(d):
        if not d["clip"]:return 0,None
        def parse(t):
            if not t.strip():return None
            match=re.fullmatch(r"(\d{1,3}):([0-5]\d):([0-5]\d)",t.strip())
            if not match:raise ValueError(tr("Перевірте час"))
            h,m,s=map(int,match.groups());return h*3600+m*60+s
        start,end=parse(d["from"]) or 0,parse(d["to"])
        if (not start and end is None) or (end is not None and end<=start):raise ValueError(tr("Перевірте час"))
        return start,end

    def library(self):
        u=self.u
        seen=u.state_snapshot.get("seen",{})
        pending=getattr(u,"pending_requests",())
        now=u._now_key
        default_mode=u._collect()["ARCHIVE_MODE"]
        folder,channel,quality=(u.vars[k].get() for k in ("ARCHIVE_DIR","TG_CHANNEL","VOD_QUALITY"))
        defaults=(default_mode,u.language,folder,channel,quality)
        signature=(defaults,id(u.state_snapshot),id(u.table.rows),tuple(pending),bool(u.active_display),bool(u.paused_display),now)
        if signature==self.last_list:return
        previous=self.last.get("records") if self.last.get("recordsLanguage")==u.language else None
        cache=self.last.get("recordInputs",{}) if self.last_list and self.last_list[0]==defaults else {}
        pending=set(pending)
        ids={k:i for i,k in self.ids.items()}
        items,inputs={},{}
        for key,row in u.table.rows.items():
            v=seen.get(key,{})
            if key not in ids:
                i=len(self.ids)+1
                self.ids[i]=key;ids[key]=i
            index=ids[key]
            # The controller replaces snapshots. Reuse formatted rows across unrelated writes.
            inputs[index]=(row,v,key in pending,key==now,bool(key==now and u.active_display),bool(key==now and u.paused_display))
            if previous is not None and inputs[index]==cache.get(index):
                items[index]=previous[index]
                continue
            local=key.startswith("file_")
            status=v.get("status","queued")
            if key in pending:status="queued"
            state={"ok":"done","local":"done","clip_sent":"done","queued":"queued","paused":"paused",
                   "failed":"error","skipped":"error","restricted":"error","invalid":"error","unavailable":"error"}.get(status,"other")
            if key==now and u.active_display:state="active"
            if key==now and u.paused_display:state="paused"
            clip="_clip_" in key or bool(v.get("local_clip"))
            opts=v.get("stream_options") or {}
            mode=v.get("archive_mode") or ("disk" if status=="local" else "telegram" if local else default_mode)
            sent=v.get("status") in ("ok","clip_sent") or bool(v.get("telegram_done"))
            telegram=sent or (status!="local" and mode!="disk")
            peer=v.get("telegram_peer_id")
            target=str(peer) if peer else tr("Канал невідомий") if sent else channel
            original=v.get("original_path")
            created=str(v.get("created_at") or "")
            items[index]=dict(id=index,title=row[1],channel=v.get("channel") or (tr("Локальний файл") if local else "Twitch"),
                created=created,local=local,clip=clip,duration=duration_text(v,clip),state=state,label=row[2],
                retry=status not in ("ok","paused","queued","clip_sent") and (status!="local" or default_mode!="disk"),
                disk=bool(original) or (state!="done" and mode!="telegram") or status=="local",
                tg=telegram,file=bool(original),
                size=None,folder=original or folder,target=target if telegram else "",
                quality=opts.get("quality") or quality,sound=opts.get("unmute"),track=opts.get("track"),
                error=display_saved_message(str(v.get("error") or "")),parts=row[4],current=key==now)
        if previous is None:
            self.send({"records":list(items.values())})
        else:
            changed=[item for i,item in items.items() if item is not previous.get(i) and item!=previous.get(i)]
            removed=list(previous.keys()-items.keys())
            patch=dict(upsert=changed,removed=removed)
            if list(items)!=list(previous):patch["order"]=list(items)
            if changed or removed or "order" in patch:self.send({"recordsPatch":patch})
        self.last.update(records=items,recordInputs=inputs,recordsLanguage=u.language)
        self.last_list=signature

    def logs(self):
        u=self.u
        text=u.log_text
        identity=getattr(u,"log_file_id",None)
        today=datetime.now().date().isoformat()
        source=(identity[:2] if identity else None,u.language,today)
        old=self.last.get("log") if self.last.get("logSource")==source else None
        if text==old:return
        growth=identity[2]-self.last["logSize"] if identity and old else None
        tail=None
        drop=0
        if old is not None and (not old or old.endswith("\n")) and (growth is None or growth>0):
            if text.startswith(old):
                tail=text[len(old):]
            elif growth:
                # app.py retains a sliding UTF-8 window. Verify overlap before evicting rows.
                overlap=text.encode("utf-8")[:-growth].decode("utf-8",errors="replace")
                if overlap and old.endswith(overlap) and LOG_ENTRY.match(overlap):
                    tail=text[len(overlap):]
                    drop=len(log_rows(old[:-len(overlap)],today))
        if tail and LOG_ENTRY.match(tail):
            self.send({"logsPatch":dict(prepend=log_rows(tail,today),drop=drop)})
        else:
            self.send({"logs":log_rows(text,today)})
        self.last.update(log=text,logSource=source,logSize=identity[2] if identity else None)

    def watch_now(self):
        u=self.u
        self.library()
        self.changed("schedule",dict(linux=not self.a.WINDOWS,enabled=u.schedule_enabled,info=u.schedule_values,
                                     message=u.schedule_error or u.schedule_status.get(),time=u.schedule_time))
        self.changed("status",u.status.get())
        self.changed("diskFree",u.disk_status.get())
        self.changed("quality",dict(values=u.qualities,message=u.vod_status.get(),url=u.vod_url.get()))
        self.changed("transfer",dict(paused=bool(u.paused_display),active=bool(u.active_display),phase=u._meter_data[0][0] if u._meter_data[0] else "",
            title=u._meter_data[0][1] if u._meter_data[0] else "",percent=u._meter_data[1],
            speed=u._meter_data[2].get("speed_bps"),eta=u._meter_data[2].get("eta_s"),stage=u.stage.get()))
        self.changed("appearance",dict(theme=u.active_theme))
        release=getattr(u,"_update_result",None)
        self.changed("update",dict(text=u.update_status,version=getattr(release,"version",""),
            download=can_install(release),offer=bool(u._startup_offer and can_install(release)),
            installing=u._installing,busy=bool(u._installing or u._update_pending)))
        self.logs()
        for item in list(self.thumb_keys):
            if len(self.loading)>=2:break
            self.thumb_keys.discard(item)
            if item in self.loading:continue
            record=self.last["records"].get(item[0])
            if not record or not record["file"] or record["folder"]!=item[1]:continue
            self.loading.add(item)
            folder=u.vars["ARCHIVE_DIR"].get()
            threading.Thread(target=self._preview,args=(item,folder),daemon=True).start()

    def pick(self, field):
        if self.picking is not None:return
        self.picking=field
        try:
            self.proc.stdin.write("picker:"+field+":"+self.u.language+"\n")
            self.proc.stdin.flush()
        except (OSError,ValueError):
            self.picking=None
            raise

    def _preview(self, item, folder):
        """FFmpeg emits a bounded JPEG directly. No GUI objects cross threads."""
        _,path=item
        data,size="",None
        try:
            if Path(folder).drive.startswith(chr(92)):return
            target=self.a.archive_video_path(path,folder)
            if not target:return
            size=target.stat().st_size
            tool=self.a.ROOT/"bin"/("ffmpeg.exe" if self.a.WINDOWS else "ffmpeg")
            proc=subprocess.run([str(tool) if tool.is_file() else "ffmpeg","-nostdin","-v","error",
                "-protocol_whitelist","file","-format_whitelist","mov,matroska,webm,mpegts",
                "-threads","1","-ss","1","-i",str(target),"-an","-sn","-frames:v","1",
                "-vf","scale=88:50:force_original_aspect_ratio=decrease,pad=88:50:(ow-iw)/2:(oh-ih)/2",
                "-pix_fmt","yuvj420p","-c:v","mjpeg","-q:v","3","-f","image2pipe","pipe:1"],
                stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,timeout=5,creationflags=self.a.HIDDEN_PROCESS)
            if not proc.returncode and proc.stdout.startswith(b"\xff\xd8\xff"):
                data="data:image/jpeg;base64,"+base64.b64encode(proc.stdout).decode()
        except (OSError,RuntimeError,ValueError,subprocess.SubprocessError):
            pass
        finally:
            self.u.root.after(0,self._preview_ready,item,folder,size,data)

    def _preview_ready(self,item,folder,size,data):
        self.loading.discard(item)
        index,path=item
        entry=self.u.state_snapshot.get("seen",{}).get(self.ids.get(index),{})
        if entry.get("original_path")==path and self.u.vars["ARCHIVE_DIR"].get()==folder:
            self.send({"thumb":{"id":index,"size":size,"src":data}})

    def watch(self):
        if self.ready:
            try:self.watch_now()
            finally:self.u.root.after(450,self.watch)
        elif time.monotonic()<self.ready_deadline:self.u.root.after(200,self.watch)
        else:self.shutdown()
