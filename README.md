# Twitch VOD Archiver · v1.2.0

[Українська](#українська) · [English](#english)

## Українська

Зберігайте записи Twitch повністю або уривками на диску, у Telegram чи в обох місцях. Для відео з диска можна вибрати весь файл або часовий проміжок і надіслати його в Telegram без посилання на Twitch.

**[Посібник користувача](work/README.md)** · [Як зібрати з коду](BUILD.md) · [Ліцензія](LICENSE)

### Що нового у v1.2.0

- **Спільний інтерфейс для Windows і Linux.** Програма відкриває розклад. У бібліотеці є пошук, фільтри, сортування та деталі запису. Черга й поточний етап обробки завжди під рукою.
- **Додавання запису.** В одному вікні можна вставити посилання Twitch або вибрати файл із диска. Для уривка вкажіть години, хвилини й секунди. Зміни для одного запису не змінюють типових параметрів.
- **Telegram.** Якщо сервіс просить зачекати, програма витримує вказану паузу й продовжує з першого непідтвердженого блока. Повторні паузи не вичерпують мережеві спроби.
- **Зв’язок із проєктом.** У розділі «Про програму» є [новини](https://t.me/TwitchVODArchiver) і [приватні повідомлення](https://t.me/TwitchVODArchiver?direct). Підтримка проєкту має окремий розділ у налаштуваннях.

Для нового інтерфейсу Windows потрібен Microsoft Edge WebView2 Runtime, для Linux — WebKitGTK 4.1 (від 2.40). У Debian 12 його можна встановити командою `sudo apt install libwebkit2gtk-4.1-0`. Без цієї бібліотеки Linux відкриває класичний інтерфейс.

Для оновлення з v1.1.0 відкрийте **Налаштування → Про програму → Перевірити оновлення**. Якщо кнопки встановлення немає, скористайтеся [посібником](work/README.md).

### Завантаження

| Пакунок | Як запустити |
| --- | --- |
| [Windows x64 · ZIP](https://github.com/keleriuss/twitch-vod-archiver/releases/download/v1.2.0/TwitchVODArchiver-v1.2.0-Windows-x64.zip) | Розпакуйте всю папку й запустіть `TwitchVODArchiver.exe`. |
| [Linux x86-64 · TAR.GZ](https://github.com/keleriuss/twitch-vod-archiver/releases/download/v1.2.0/TwitchVODArchiver-v1.2.0-Linux-x86_64.tar.gz) | Потрібні glibc 2.36+ та X11 або XWayland. Виконайте команди нижче без `sudo`. |
| [Вихідний код · ZIP](https://github.com/keleriuss/twitch-vod-archiver/releases/download/v1.2.0/TwitchVODArchiver-v1.2.0-source.zip) | Код для обох систем, тести й сценарії збірки. |
| [Контрольні суми SHA-256](https://github.com/keleriuss/twitch-vod-archiver/releases/download/v1.2.0/SHA256SUMS.txt) | Для перевірки трьох архівів вище. |

```bash
tar -xzf TwitchVODArchiver-v1.2.0-Linux-x86_64.tar.gz
./TwitchVODArchiver/TwitchVODArchiver
```

**FFmpeg і FFprobe вже в обох пакунках.** Розпакуйте програму в папку, доступну для запису. Залиште `bin` та `_internal` поруч із нею. Для перемикання мови відкрийте **Налаштування → Мова**.

### Перший запуск

1. Для тесту без публікації відкрийте **Налаштування → Збереження**. Увімкніть збереження оригіналу на диску й вимкніть надсилання в Telegram.
2. Відкрийте **Бібліотека → Додати запис → Посилання на Twitch** і вставте посилання на публічний запис. Виберіть повний запис або уривок. Ключі Twitch для цього не потрібні.
3. Для публікації підключіть свій обліковий запис Telegram і виберіть канал із правом публікації. Для щоденної перевірки вкажіть логін каналу Twitch і ключі застосунку. Підказки доступні в налаштуваннях кожного сервісу.

### Можливості

#### Записи Twitch і файли з диска

- Зберігайте повний запис або уривок за початковим і кінцевим часом. Для публічного VOD достатньо посилання. Для записів за підпискою можна підключити cookies облікового запису з доступом.
- Задайте типову якість відео або виберіть її для конкретного запису. Для заглушених фрагментів можна спробувати відновити звук, якщо доступна відповідна аудіодоріжка.
- Докачуйте активний VOD до завершення ефіру. Після переривання програма може продовжити завантаження зі збережених фрагментів.
- Надсилайте в Telegram цілий локальний файл або уривок без посилання на Twitch. За бажанням прив’яжіть файл до VOD, щоб після успішного надсилання пропустити повну версію під час автоматичної перевірки.

#### Збереження й бібліотека

- Зберігайте записи Twitch на диску, надсилайте в Telegram або поєднуйте обидва способи. Файли архіву отримують дату й назву стріму.
- Вибирайте окремі папки для архіву й тимчасових файлів. Програма перевіряє вільне місце та цілісність відео. За вашим вибором вона очищає тимчасові файли після підтвердження надсилання.
- Фільтруйте бібліотеку за чергою, повними записами, уривками й помилками. Переглядайте тривалість, стан, шлях і кількість надісланих частин. Відкривайте збережені оригінали.
- Додавайте завдання під час обробки. Черга переходить до наступного запису автоматично. Зупиняйте всю чергу й відновлюйте її вручну навіть після перезапуску. Повторюйте завдання, прибирайте їх із черги чи бібліотеки зі збереженням відео на диску.

#### Публікація в Telegram

- Увійдіть зі свого облікового запису й виберіть публічний або приватний канал із правом публікації. Доступні пошук у списку каналів, публічне ім’я та числовий ID.
- Задайте цільовий і граничний розмір частин. Поки нарізаються наступні частини, програма перевіряє готові й по черзі передає їх у Telegram.
- Один файл публікується як відео, кілька — альбомами до 10 відео. Кожен альбом з’являється після перевірки нарізки й завантаження всіх його файлів. Підпис містить назву, дату, загальну тривалість і номери частин для багаточастинного запису.
- За потреби програма перепаковує окремий MP4 для швидкого початку відтворення без перекодування. Оригінал залишається без змін.
- Після збою програма повторює спроби й перевіряє попередні публікації, щоб уникнути дублікатів. Передавання можна продовжити з останнього підтвердженого блока, доки Telegram зберігає його.

#### Розклад і керування

- Перевіряйте канал вручну або щодня за місцевим часом через Планувальник завдань Windows чи користувацький таймер systemd у Linux. Вибирайте, чи додавати наявні записи під час першої перевірки й чи докачувати активні VOD.
- Відстежуйте поточний етап і прогрес, переглядайте журнал та результати запусків. Після тимчасової помилки запуск за розкладом повторюється до трьох разів.
- Отримуйте сповіщення Windows про початок планового завантаження, коли вікно закрите, і повідомлення в Telegram про проблеми з автоматичною обробкою.
- Вибирайте українську або англійську мову в налаштуваннях. Світлу й темну теми можна перемикати у верхній панелі.

### Оновлення й приватність

Перед оновленням дочекайтеся завершення роботи або зупиніть чергу й закрийте інші копії програми. Для ручного оновлення спочатку закрийте програму й зробіть резервну копію папки. Збережіть налаштування, бібліотеку, сесію, чергу та відео. Після зміни шляху повторно ввімкніть розклад. Зберігайте лише матеріали, на які маєте право. Не публікуйте ключі, cookies, сесію або робочу папку.

### Перевірка та ліцензія

Перевірки охоплюють обидві мови, підготовку відео, оновлення та відновлення попередньої збірки. Для перевірки оновлення використовується ізольована копія програми й тестовий пакунок. Telegram імітується, без публікації в реальному каналі.

Код архіватора поширюється за GNU GPL версії 3 (`GPL-3.0-only`), без гарантій у межах, дозволених законом. Сторонні компоненти мають власні ліцензії. Вихідні матеріали FFmpeg 8.1.4 та x264 і сценарії збірки є в `licenses/FFmpeg` для Windows та в `licenses` для Linux.

## English

Save entire Twitch recordings or clips to disk, Telegram or both. For a local video, send the full file or a time range to Telegram without a Twitch link.

**[User guide](work/GUIDE.en.md)** · [Build from source](BUILD.en.md) · [License](LICENSE)

### What’s new in v1.2.0

- **A shared desktop interface for Windows and Linux.** The app opens on Schedule. Search, filter and sort the library or expand a recording for details. The queue and current processing stage stay in view.
- **Add recording.** Paste a Twitch link or select a local file in the same dialog. Enter hours, minutes and seconds for a clip. Changes for one recording leave your defaults intact.
- **Telegram uploads.** When Telegram requests a pause, the app waits for the specified time and resumes at the first unconfirmed block. Repeated pauses do not use up network retries.
- **Contact the project.** Open About for [news](https://t.me/TwitchVODArchiver) and [direct messages](https://t.me/TwitchVODArchiver?direct). Project support has its own section in Settings.

The new interface requires Microsoft Edge WebView2 Runtime on Windows or WebKitGTK 4.1 (2.40 or later) on Linux. On Debian 12, run `sudo apt install libwebkit2gtk-4.1-0`. Without this library Linux opens the classic interface.

To update from v1.1.0, open **Settings → About → Check for updates**. If the install button is missing, see the [guide](work/GUIDE.en.md).

### Downloads

| Package | How to start |
| --- | --- |
| [Windows x64 · ZIP](https://github.com/keleriuss/twitch-vod-archiver/releases/download/v1.2.0/TwitchVODArchiver-v1.2.0-Windows-x64.zip) | Extract the entire folder and run `TwitchVODArchiver.exe`. |
| [Linux x86-64 · TAR.GZ](https://github.com/keleriuss/twitch-vod-archiver/releases/download/v1.2.0/TwitchVODArchiver-v1.2.0-Linux-x86_64.tar.gz) | Requires glibc 2.36+ and X11 or XWayland. Run the commands below without `sudo`. |
| [Source code · ZIP](https://github.com/keleriuss/twitch-vod-archiver/releases/download/v1.2.0/TwitchVODArchiver-v1.2.0-source.zip) | Source, tests and build scripts for both platforms. |
| [SHA-256 checksums](https://github.com/keleriuss/twitch-vod-archiver/releases/download/v1.2.0/SHA256SUMS.txt) | Verify the three archives above. |

```bash
tar -xzf TwitchVODArchiver-v1.2.0-Linux-x86_64.tar.gz
./TwitchVODArchiver/TwitchVODArchiver
```

**Both packages include FFmpeg and FFprobe.** Extract the app to a writable directory. Keep `bin` and `_internal` next to the executable. Change the language in **Settings → Language**.

### First run

1. To test without posting, open **Settings → Storage**. Enable **Keep the original on disk** and disable **Send to Telegram**.
2. Open **Library → Add recording → Twitch link** and paste a public recording link. Choose a full recording or a clip. No Twitch API credentials are required.
3. To post, connect your Telegram account and choose a channel where you can publish. For daily checks, enter the Twitch channel login and application credentials. Both services have setup instructions under Settings.

### Features

#### Twitch recordings and local files

- Save a full recording or a clip by start and end time. Public VODs need only a link. For subscriber-only recordings, you can use cookies from an account with access.
- Set a default video quality or select it per recording. For muted segments, the app can try to recover sound when the corresponding audio is available.
- Keep downloading an active VOD until the stream ends. After an interruption, the app can continue from saved segments.
- Send a whole local file or a clip to Telegram without a Twitch link. Optionally link the file to a VOD to skip the full recording during automatic checks after a successful upload.

#### Storage and library

- Save Twitch recordings to disk, send them to Telegram or do both. Archive filenames include the date and stream title.
- Choose separate archive and temporary folders. The app checks available space and video integrity. Optionally clean up temporary files after Telegram confirms publication.
- Filter your library by queued jobs, full recordings, clips and errors. View duration, status, file path and the number of parts sent. Open saved originals.
- Add jobs during processing. The queue advances automatically. Pause the entire queue and resume it manually, even after restarting. Retry jobs, remove them from the queue or delete their library entries while keeping videos on disk.

#### Publishing to Telegram

- Sign in with your account and select a public or private channel where you can post. Search the channel list or enter a public username or numeric ID.
- Set target and maximum part sizes. While the next parts are being cut, the app verifies completed parts and uploads them in order.
- A single file appears as a video. Multiple files appear in albums of up to 10 videos each. Each album is published once splitting has been verified and all its files have uploaded. Captions include the title, date, total duration and part numbers for multipart recordings.
- When needed, the app repackages a single MP4 for faster playback startup without re-encoding. The original remains unchanged.
- After a failure, the app retries and checks previous posts to avoid duplicates. Uploads can resume from the last acknowledged block while Telegram retains it.

#### Scheduling and controls

- Check a channel manually or daily at a local time using Windows Task Scheduler or a systemd user timer on Linux. Choose whether to include existing recordings on the first check and keep downloading active VODs.
- Follow the current stage and progress, review logs and check run results. Scheduled runs retry up to three times after a temporary failure.
- Get Windows notifications when scheduled downloads start with the window closed, and Telegram alerts about problems with automatic processing.
- Choose Ukrainian or English in Settings. Switch between light and dark themes in the top bar.

### Updates and privacy

Before updating, finish processing or pause the queue and close other copies of the app. For a manual update, close the app and back up its folder first. Keep settings, library, session, queue and videos. Re-enable scheduling if the path changes. Only archive material you are authorized to use. Never publish credentials, cookies, your session or your working folder.

### Verification and license

Tests cover both languages, video preparation, in-place updates and rollback. Update tests use an isolated installation and a test package. Telegram is simulated without posting to a live channel.

The archiver is licensed under GNU GPL version 3 only (`GPL-3.0-only`), without warranty to the extent permitted by law. Third-party components retain their own licenses. The FFmpeg 8.1.4 and x264 sources and build scripts are under `licenses/FFmpeg` on Windows and `licenses` on Linux.
