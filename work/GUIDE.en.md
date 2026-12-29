# Twitch VOD Archiver v1.2.2 · User guide

[Українська](README.md) · [Download v1.2.2](https://github.com/keleriuss/twitch-vod-archiver/releases/tag/v1.2.2)

Windows requires Microsoft Edge WebView2 Runtime. The app uses native Windows file and folder dialogs. If WebView2 is unavailable, install or repair it and restart the app. The Linux interface uses Tkinter. Start `TwitchVODArchiver.exe` in the build folder. On Windows, the app opens **Schedule**. To add a recording manually, go to **Library**.

## 1. Save your first recording without posting it

1. Extract the application to a writable folder. Keep `bin` and `_internal` next to the executable. Both prebuilt packages include FFmpeg and FFprobe.
2. Open **Settings → Storage**. Enable **Keep the original on disk** and disable **Send to Telegram**. Choose an archive folder outside the downloads folder. You do not need Telegram credentials for this test.
3. Select **Library → Add recording → Twitch link**. Paste the URL of a public recording longer than one minute, choose **Clip**, enter `00:00:00` to `00:01:00` and select **Add to queue**.
4. Follow progress at the bottom of the window. Select the completed item in the library and click **Open original**. Twitch clips may start or end slightly outside the requested range because the app downloads whole stream segments.

## 2. Startup and language

**Windows x64.** Extract all of `TwitchVODArchiver-v1.2.2-Windows-x64.zip` and run `TwitchVODArchiver.exe`. Drag the window by the title or an empty area of the top bar. The window controls are on the same bar.

**Linux x86-64.** You need glibc 2.36 or later and X11 or XWayland. For the new desktop interface, install WebKitGTK 4.1 (2.40 or later). On Debian 12, run `sudo apt install libwebkit2gtk-4.1-0`. From your downloads directory, run the following commands without `sudo`. To open saved files, install `xdg-open` and set a default video player.

```bash
tar -xzf TwitchVODArchiver-v1.2.2-Linux-x86_64.tar.gz
./TwitchVODArchiver/TwitchVODArchiver
```

The first launch selects Ukrainian for Ukrainian or Russian Windows and English for other languages. Change the language in **Settings → Language**. Use the sun or moon in the top bar to switch themes.

**Settings → About** shows the public version and the local build number, **1.2.2 (85)**.

### About

- **Startup check.** When you open the app, it checks GitHub for the latest stable release in the background at most once every 24 hours. Scheduled jobs skip this check. No notification appears if there is no update or GitHub is unavailable.
- **Update** asks you to confirm installation and restart. **Later** hides the notice until the next automatic check. You can still install the available version from **Settings → About** before then.
- **Check for updates** lets you check manually at any time. When running from source, **Download** opens the archive in your browser. See section 10 for details.
- **Telegram.** [Message the developer](https://t.me/TwitchVODArchiver?direct) opens a private chat with the project channel without a GitHub account. Follow the [Telegram channel](https://t.me/TwitchVODArchiver) for news and release notes. The app downloads updates from GitHub. Neither link changes where your videos are uploaded.
- **GitHub feedback** opens a draft bug report or suggestion on GitHub. The app fills in the version, build and operating system. Sign in to GitHub to submit. Issues are public. Review your text and screenshots before submitting. Leave out keys, cookies, passwords and session files. The app does not attach logs or settings.
- **Help and project** contains the guide in your language and the GitHub repository. **Licenses** covers the application license and third-party components.

### Settings → Support the project

**Support the project** opens the [monobank jar](https://send.monobank.ua/jar/AeGTwjxReX) or the [repository](https://github.com/keleriuss/twitch-vod-archiver). To star the project, sign in to GitHub and click **Star**. Both actions are optional.

## 3. Disk storage and temporary files

Select disk, Telegram or both in **Settings → Storage**. This selection applies to manual and scheduled Twitch downloads. Local files go to Telegram. Save and distribute only material you are authorized to use.

- **Full recordings folder** stores your archive. Choose an absolute path outside the temporary downloads directory. The default folder is `archive`. New files follow the pattern `YYYY-MM-DD — Stream title.mp4`. The job ID distinguishes duplicate names. Missing titles fall back to the ID, and missing dates to the save date.
- **Downloads folder** stores working files, including Telegram parts. It defaults to `downloads` next to the program. Allow space for the original, the parts and an intermediate copy. The app checks the actual file size before splitting or copying to a different drive.
- Cleanup removes temporary files after all albums are confirmed. The archive and any local file you selected remain on disk. If another application has a file open, cleanup is retried on the next run without resending the video. Keep the downloads path unchanged.

## 4. Twitch and Telegram

Open **Settings → Twitch** or **Settings → Telegram** and select **Where do I get keys?**. Click the information icon beside a field name for help. Both instructions and field hints stay open while you type or paste. Click the same control again to close them.

**Twitch.** You only need a link to download a public VOD manually. For automatic discovery, enter the streamer's login without the website address, a Client ID and a Client Secret. Create or open an application in the [Twitch Developer Console](https://dev.twitch.tv/console/apps). Under **Manage**, copy the Client ID. Use your saved secret if you have it. Generating a new secret revokes the previous one.

For subscriber-only recordings, you can select a `cookies.txt` file from a browser signed into an account with access. Leave this field blank for public VODs. Protect the file like a password.

**Telegram.** The app publishes from your user account. You do not need a bot. Sign in to [my.telegram.org](https://my.telegram.org/apps), open **API development tools** and create an application if needed. Copy the numeric API ID and the API Hash. Enter both in the app, add your phone number with its country code and select **Sign in to Telegram**. Enter the login code and your two-step verification password if requested.

If the channel field is blank, signing in opens a list of channels where you can post. Use **Choose channel** to search by title, public username or ID. For manual entry, use the public channel's `@username` or a numeric ID. For private channels, choosing from the list is easier. Selecting a channel does not post anything. Check the destination before sending.

Settings are saved when you start an archive job, sign in successfully with a channel selected, enable a schedule or close the window with the required fields filled in.

## 5. Full recordings and clips

**Windows and Linux.** Select **Add recording** in the library. The form opens in the center of the app window. Choose the source and recording range. Select **Add to queue** to create a job. **Cancel** or Esc closes the form without adding it.

For both sources, the start and end of a clip have separate hours, minutes and seconds fields. You can paste a time such as `01:23:45` into any field of the corresponding group. Blank units count as zero. Leave all three end fields empty to continue to the end of the recording.

**Twitch link.** Paste the VOD URL. The default quality and destination appear below **Full recording** and **Clip**. Select **Change options** to choose the quality and destination (disk, Telegram or both) for this recording, attempt audio recovery or follow a live VOD until the stream ends. The next recording uses your saved defaults again. Leave the end time blank for an open-ended clip. Following a live VOD manually does not require personal Twitch keys.

**Local file.** Select **Choose file** and check the filename and Telegram channel. For a **Clip**, enter at least one limit. A blank start or end means the beginning or end of the file. The clip is created separately and the original stays on disk. A Twitch link is only needed to associate the file with a specific VOD.

**Linux without WebKitGTK.** If the library is unavailable, the app opens the classic interface automatically. The library retains **New download** with quality and destination controls and a separate **Local file** action. Expand the clip options in the local file dialog.

**Skip the full VOD after sending.** Use this when a clip or local file should replace the automatic download of that recording. For a local file, supply the exact VOD link. While a linked clip is pending, the automatic full download is deferred. Once Telegram confirms delivery, scheduled checks skip it. Add the full recording manually if you need it later.

## 6. Queue, pause and deletion

Adding a job opens **Library → In queue**. If the archiver is busy, the next recording starts after the current one. You can close the window and leave the computer on. Closing the window does not stop background processing.

- The pause button to the left of the title pauses the entire queue, including new jobs. Restarting the app, checking the channel manually or running a scheduled check does not clear the pause. Files remain on disk.
- **Resume** returns to the interrupted recording first, then the rest of the queue. The app validates a completed split and repeats an unfinished one. Uploads resume after the last confirmed block while Telegram still accepts the saved blocks. Expired blocks may require uploading that part again.
- **Remove from queue** keeps the item in your library. **Delete from library** removes the entry and its queued task while keeping your video files. To send a disk-only recording, enable Telegram under **Storage**, save, expand the recording and select **Retry**. The archiver reuses the saved original if available.
- To save a VOD already sent to Telegram, add the same link and select disk storage. The app will not publish it again. To change quality or live tracking, add the link again before the download starts. Resume partial recordings with their original settings.

## 7. How Telegram receives videos

In **Settings → Video processing**, enter positive whole numbers in MB for the target and maximum part sizes. The defaults are 1700 and 1950. The target must be smaller than the maximum, which cannot exceed 1950. Actual sizes vary because cuts follow keyframes.

When a single MP4 fits the limit, the app checks its structure. For a fragmented MP4 or one with its index at the end, it creates a copy with the index at the beginning without re-encoding. This may require roughly one extra video's worth of disk space. Existing Telegram posts are unchanged.

For a large video, the app verifies each completed part before uploading it. Verified parts upload in order while the next parts are being cut. If the network is faster than splitting, the uploader waits for the next part. The app checks the combined duration at the end.

Set the album size to a whole number from 1 to 10 in **Settings → Video processing**. Each album contains up to 10 videos. For example, 12 parts produce two albums of 10 and 2 videos with the default settings. Parts become visible once splitting has been verified and all files for that album are uploaded. A single file is posted as one video. The caption includes the title, date without a time, total duration and part numbers for multipart recordings.

When Telegram asks the app to wait, the upload pauses for the requested time and resumes at the first unconfirmed block. There is no limit on these pauses. You can press **Stop** while waiting. Temporary network failures still allow up to three attempts per operation. Before reposting, it checks the channel, history and document order. Keep the destination unchanged during a job. If it cannot verify an album or an older version did not store the channel ID, compare the posted parts manually. Adding the same video as a separate new job can create a duplicate.

## 8. Schedule

Under **Schedule**, enter a local time such as `09:00` and enable **Daily VOD check**. To change an active schedule, click **Apply** or press Enter. Automatic discovery needs all three Twitch fields described in section 4.

- In **Download settings**, decide before the first check whether to include existing recordings. With this option off, the first check records them as already seen and later checks look for new ones. A separate option lets automatic checks keep downloading active VODs.
- **Check channel** starts discovery and queue processing. **Check schedule** only refreshes the scheduler card. A temporary scheduled failure can trigger up to three retries at five-minute intervals.

Telegram alerts show the local date, time and UTC offset of the failure. If delivery succeeds during a later successful run, its completion time is shown separately. The archiver removes the alert from the queue once Telegram confirms delivery.

**Windows.** Task Scheduler runs when the computer is on and you are signed in. In addition to the daily run, it checks one minute after sign-in. The task waits for a network connection and can catch up on a missed run. If this copy's window is closed, a notification with the stream title appears when a scheduled download starts. If the window is open or minimized, check progress there. After the first notification, change preferences in **System → Notifications → Twitch VOD Archiver**.

**Linux.** Scheduling requires `systemd --user`. The timer works with the window closed while your user service manager is running and can catch up on a missed run. The installer does not create a schedule or enable unattended operation after logout. Inspect the timer and service log with these commands.

```bash
systemctl --user status twitch-vod-archiver.timer
journalctl --user -u twitch-vod-archiver.service
```

## 9. Status, log and troubleshooting

The progress bar shows a percentage when available. The current stage and last update appear below it. A second line appears when needed. Brief confirmations disappear after six seconds. The **Log** shows one entry when a VOD download starts, the part numbers as they are prepared and one completion entry per uploaded part with elapsed time.

| What you see | What to do |
| --- | --- |
| Percentage stays the same | Check the current stage and latest log entry. Audio and video validation can take time without visible progress. If the process exits without saving a result, the app marks the run as interrupted. |
| Job is waiting | Check whether another video is active or the entire queue is paused. Click **Resume** if available. Review the log before adding the same recording again. |
| **Unavailable** | Check your access to the Twitch VOD. If the recording has disappeared, previously prepared local parts may still be usable. |
| **Invalid** | Two failed checks of fresh downloads remove the recording from the automatic queue. Check the source, free space and log, then click **Retry**. Inspect a damaged archive original manually. |
| Telegram cannot play an older video | Check the local file. The repackaging step applies to new uploads. Use a separate test channel to verify playback. Sending again does not replace an earlier post. |

Before processing, the app checks FFmpeg and FFprobe and, when using Telegram, sign-in and channel access. If a stream segment remains unavailable after retries, the download stops. FFprobe reads metadata and FFmpeg checks video and audio through the end. When Twitch provides a duration, a full recording may differ by 1% or 10 seconds, whichever is greater. An invalid temporary download may be removed.

Telegram error notifications default to on for new configurations. They cover the first permanent scheduled failure, invalid recordings and four consecutive temporary scheduled failures. Manual runs do not count. If Telegram is unreachable, the alert can arrive during a later run.

## 10. Backup and updates

Wait for processing to finish or click the pause button and wait for the queue to pause. Close other copies of the app. Open **Settings → About → Check for updates**. When a newer version is available, click **Update** and confirm the restart.

The app downloads the archive from GitHub, checks its size and SHA-256 digest and replaces the program files in the same folder. Settings, library, Telegram session, queue and videos stay in place. A paused queue waits for **Resume**. If the new version fails to start, the app attempts to restore the previous one.

### Manual updates

Use this method to switch from v1.0.0 or the original build 68, or when **Update** is unavailable. Open the [release list](https://github.com/keleriuss/twitch-vod-archiver/releases) and download the archive for your system. The check compares public versions, so it will not offer another build of the same version.

1. Wait for processing to finish or click the pause button and wait for the pause to be confirmed. Close the app. Make sure the background process has exited. Back up the entire folder and any external video directories.
2. Update the executable, the `bin`, `_internal` and `licenses` folders and the documentation. On Linux, also update `fonts`. Preserve the private data listed below. Do not run two copies with the same jobs.
3. If the path changed, disable and re-enable the schedule. Saved paths to originals are absolute. Check them before removing an old folder. For the legacy script, use **Settings → Storage → Import from an old folder**.

| File or folder, if present | Why to keep it |
| --- | --- |
| `config.json`, `tg.session*`, `cookies.txt` | Settings and access. Windows protects some credentials for your user account. A different PC or Linux may require signing in and entering credentials again. |
| `state.json`, `state.json.bak`, `requests` | Library, backup state, queue and pause. Damaged requests receive an `.invalid` extension while the rest of the queue continues. |
| `archive`, `downloads`, `upload-cursor.json`, `upload-staging.json` | Originals, working videos and upload recovery data. Keep all parts and checkpoints until the job finishes. |
| `archiver.log`, `last-run.json`, `progress.json` | Log, last run result and progress data. Redact private information before sharing logs for support. |

Do not publish the working folder, credentials, session or cookies. For testing, use a clean copy with separate folders, scheduling off and a test channel. Changing the channel in your working copy does not isolate the history.

## 11. Installing from source on Linux

This is optional. You need Python 3.10 or later, Tk, FFmpeg, FFprobe and `xdg-open`. On Debian or Ubuntu, install the prerequisites with this command.

```bash
sudo apt install python3 python3-tk python3-venv ffmpeg xdg-utils gcc pkg-config libwebkit2gtk-4.1-dev
```

On Fedora, use `sudo dnf install python3 python3-tkinter ffmpeg-free xdg-utils gcc pkgconf-pkg-config webkit2gtk4.1-devel`. Check for libx264 support for local clips. On Arch, use `sudo pacman -Syu python python-virtualenv sqlite tk ffmpeg xdg-utils gcc pkgconf webkit2gtk-4.1`.

Extract `TwitchVODArchiver-v1.2.2-source.zip`. Run the command below from the extracted project root without `sudo`. The installer creates a virtual environment and an application menu entry. You can also use the launch command it prints.

```bash
python3 work/install_linux.py
```

The default application and data directory is `${XDG_DATA_HOME:-$HOME/.local/share}/twitch-vod-archiver`. To update, wait for archiving to finish, close the window and run the new installer. It preserves settings, history and the session. You can optionally install `cryptg` in the application's `.venv` environment to speed up transfers.

## 12. License and sources

Twitch VOD Archiver is licensed under GNU GPL version 3 only (`GPL-3.0-only`), without warranty to the extent permitted by law. See LICENSE for the full terms. Find the source code and build instructions for v1.2.2 on the [releases page](https://github.com/keleriuss/twitch-vod-archiver/releases/tag/v1.2.2).

Third-party components retain their own licenses. Find the FFmpeg 8.1.4 and x264 source archives, license notices and build script in `licenses/FFmpeg` on Windows and `licenses` on Linux.
