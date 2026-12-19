# Twitch VOD Archiver · r67

[Українська](#українська) · [English](#english)

## Українська

Зберігайте записи Twitch повністю або уривками на диску, у Telegram чи в обох місцях. Для відео з диска можна вибрати весь файл або часовий проміжок і надіслати його в Telegram без посилання на Twitch.

**[Посібник користувача](work/README.md)** · [Як зібрати з коду](BUILD.md) · [Ліцензія](LICENSE)

### Завантаження

| Пакунок | Як запустити |
| --- | --- |
| [Windows x64 · ZIP](https://github.com/keleriuss/twitch-vod-archiver/releases/download/r67/TwitchVODArchiver-Windows-x64-r67.zip) | Розпакуйте всю папку й запустіть `TwitchVODArchiver.exe`. |
| [Linux x86-64 · TAR.GZ](https://github.com/keleriuss/twitch-vod-archiver/releases/download/r67/TwitchVODArchiver-Linux-x86_64-r67.tar.gz) | Потрібні glibc 2.36+ та X11 або XWayland. Виконайте команди нижче без `sudo`. |
| [Вихідний код · ZIP](https://github.com/keleriuss/twitch-vod-archiver/releases/download/r67/TwitchVODArchiver-r67-source.zip) | Код для обох систем, тести й сценарії збірки. |
| [Контрольні суми SHA-256](https://github.com/keleriuss/twitch-vod-archiver/releases/download/r67/SHA256SUMS.txt) | Для перевірки трьох архівів вище. |

```bash
tar -xzf TwitchVODArchiver-Linux-x86_64-r67.tar.gz
./TwitchVODArchiver/TwitchVODArchiver
```

**FFmpeg і FFprobe вже в обох пакунках.** Розпакуйте програму в папку, доступну для запису. Залиште `bin` та `_internal` поруч із нею. Для перемикання мови відкрийте **Налаштування → Мова**.

### Перший запуск

1. Для тесту без публікації відкрийте **Налаштування → Збереження**. Увімкніть збереження оригіналу на диску й вимкніть надсилання в Telegram.
2. Відкрийте **Бібліотека → Додати VOD** і вставте посилання на публічний запис. Виберіть якість, повний запис або уривок. Для цього не потрібні ключі Twitch.
3. Для публікації підключіть свій обліковий запис Telegram і виберіть канал із правом публікації. Для щоденної перевірки вкажіть логін каналу Twitch і ключі застосунку. Підказки доступні в налаштуваннях кожного сервісу.

### Можливості r67

- Черга обробляє записи по черзі. **Зупинити** призупиняє всю чергу до натискання **Продовжити**, навіть після перезапуску.
- Кожна готова частина проходить перевірку перед передаванням, поки нарізаються наступні. Telegram отримує альбоми до 10 відео. Підпис містить назву, дату, тривалість і номери частин.
- Для сумісності з програвачами програма перепаковує однофайлові фрагментовані MP4 та MP4 з індексом у кінці без перекодування. Потрібне місце для тимчасової копії. Старі дописи залишаються без змін.
- Виправлено хибне розпізнавання зміни параметрів H.264 та копіювання модулів інсталятором Linux. Поле Twitch-каналу в чистій копії порожнє. Під смугою прогресу видно поточний етап, додаткові повідомлення з’являються за потреби.

### Оновлення й приватність

Завершіть роботу або зупиніть чергу, закрийте програму й зробіть резервну копію папки. Збережіть налаштування, бібліотеку, сесію, чергу та відео. Після зміни шляху повторно ввімкніть розклад. Зберігайте лише матеріали, на які маєте право. Не публікуйте ключі, cookies, сесію або робочу папку.

### Перевірка та ліцензія

На Windows пройшли 129 тестів. На Debian 12 пройшли 122, ще 7 стосуються Windows. Перевірено запуск обох пакунків. Тести Telegram виконано з імітацією сервісу. Відтворення нового MP4 у реальному каналі ще не перевірено.

Код архіватора поширюється за GNU GPL версії 3 (`GPL-3.0-only`), без гарантій у межах, дозволених законом. Сторонні компоненти мають власні ліцензії. Вихідні матеріали FFmpeg 8.1.4 та x264 і сценарії збірки є в `licenses/FFmpeg` для Windows та в `licenses` для Linux.

## English

Save entire Twitch recordings or clips to disk, Telegram or both. For a local video, send the full file or a time range to Telegram without a Twitch link.

**[User guide](work/GUIDE.en.md)** · [Build from source](BUILD.en.md) · [License](LICENSE)

### Downloads

| Package | How to start |
| --- | --- |
| [Windows x64 · ZIP](https://github.com/keleriuss/twitch-vod-archiver/releases/download/r67/TwitchVODArchiver-Windows-x64-r67.zip) | Extract the entire folder and run `TwitchVODArchiver.exe`. |
| [Linux x86-64 · TAR.GZ](https://github.com/keleriuss/twitch-vod-archiver/releases/download/r67/TwitchVODArchiver-Linux-x86_64-r67.tar.gz) | Requires glibc 2.36+ and X11 or XWayland. Run the commands below without `sudo`. |
| [Source code · ZIP](https://github.com/keleriuss/twitch-vod-archiver/releases/download/r67/TwitchVODArchiver-r67-source.zip) | Source, tests and build scripts for both platforms. |
| [SHA-256 checksums](https://github.com/keleriuss/twitch-vod-archiver/releases/download/r67/SHA256SUMS.txt) | Verify the three archives above. |

```bash
tar -xzf TwitchVODArchiver-Linux-x86_64-r67.tar.gz
./TwitchVODArchiver/TwitchVODArchiver
```

**Both packages include FFmpeg and FFprobe.** Extract the app to a writable directory. Keep `bin` and `_internal` next to the executable. Change the language in **Settings → Language**.

### First run

1. To test without posting, open **Settings → Storage**. Enable **Keep the original on disk** and disable **Send to Telegram**.
2. Open **Library → Add VOD** and paste a public recording link. Choose the quality and either a full recording or a clip. No Twitch keys are required for this step.
3. To post, connect your Telegram account and choose a channel where you can publish. For daily checks, enter the Twitch channel login and application credentials. Both services have setup instructions under Settings.

### Features in r67

- Jobs run in sequence. **Stop** pauses the whole queue until you click **Resume**, even after restarting the app.
- Each part is checked before uploading while the next parts are being cut. Telegram albums hold up to 10 videos. Captions include the title, date, duration and part numbers.
- To improve playback compatibility, the app repackages single-file fragmented MP4s and MP4s with an index at the end without re-encoding. Allow space for a temporary copy. Existing posts are unchanged.
- Fixed false H.264 parameter changes and missing modules in the Linux source installer. The Twitch channel field starts empty. The current stage appears below the progress bar, with extra messages only when needed.

### Updates and privacy

Finish processing or pause the queue, close the app and back up its folder. Keep settings, library, session, queue and videos. Re-enable scheduling if the path changes. Only archive material you are authorized to use. Never publish credentials, cookies, your session or your working folder.

### Verification and license

All 129 tests passed on Windows. On Debian 12, 122 passed and 7 Windows-specific tests were skipped. Both packages were launched. Telegram tests used a simulated service. Playback of the repackaged MP4 in a live channel has not been verified.

The archiver is licensed under GNU GPL version 3 only (`GPL-3.0-only`), without warranty to the extent permitted by law. Third-party components retain their own licenses. The FFmpeg 8.1.4 and x264 sources and build scripts are under `licenses/FFmpeg` on Windows and `licenses` on Linux.
