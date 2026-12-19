# Twitch VOD Archiver · v1.1.0

[Українська](#українська) · [English](#english)

## Українська

Зберігайте записи Twitch повністю або уривками на диску, у Telegram чи в обох місцях. Для відео з диска можна вибрати весь файл або часовий проміжок і надіслати його в Telegram без посилання на Twitch.

**[Посібник користувача](work/README.md)** · [Як зібрати з коду](BUILD.md) · [Ліцензія](LICENSE)

### Що нового у v1.1.0

У **Налаштування → Про програму** тепер можна перевірити оновлення, повідомити про помилку й підтримати проєкт.

- **Версія та оновлення.** Коли ви відкриваєте програму, вона перевіряє останній стабільний випуск GitHub не частіше ніж раз на 24 години. Під час роботи за розкладом перевірки немає. Можна вибрати **Пізніше** або будь-коли натиснути **Перевірити оновлення** вручну. Коли доступний пакунок новішої версії для вашої системи, натисніть **Оновити** й підтвердьте перезапуск. Програма звірить SHA-256, замінить власні файли й збереже налаштування, бібліотеку, сесію Telegram та чергу.
- **Зворотний зв’язок.** Окремі форми для помилок і пропозицій відкриваються на GitHub мовою інтерфейсу. Програма підставляє версію, номер збірки й ОС. Ви перевіряєте текст і публікуєте його самостійно. Звернення публічні. Журнали та налаштування автоматично не додаються.
- **Подяка.** Можна добровільно підтримати проєкт через [банку monobank](https://send.monobank.ua/jar/AeGTwjxReX) або відкрити [репозиторій](https://github.com/keleriuss/twitch-vod-archiver) і натиснути **Star**.
- **Довідка.** На цій самій сторінці є посібник вибраною мовою, посилання на GitHub, ліцензія й інформація про сторонні компоненти.

Для переходу з v1.0.0 або початкової збірки 68 завантажте архів вручну. Надалі програма пропонуватиме лише новіші публічні версії.

### Завантаження

| Пакунок | Як запустити |
| --- | --- |
| [Windows x64 · ZIP](https://github.com/keleriuss/twitch-vod-archiver/releases/download/v1.1.0/TwitchVODArchiver-v1.1.0-Windows-x64.zip) | Розпакуйте всю папку й запустіть `TwitchVODArchiver.exe`. |
| [Linux x86-64 · TAR.GZ](https://github.com/keleriuss/twitch-vod-archiver/releases/download/v1.1.0/TwitchVODArchiver-v1.1.0-Linux-x86_64.tar.gz) | Потрібні glibc 2.36+ та X11 або XWayland. Виконайте команди нижче без `sudo`. |
| [Вихідний код · ZIP](https://github.com/keleriuss/twitch-vod-archiver/releases/download/v1.1.0/TwitchVODArchiver-v1.1.0-source.zip) | Код для обох систем, тести й сценарії збірки. |
| [Контрольні суми SHA-256](https://github.com/keleriuss/twitch-vod-archiver/releases/download/v1.1.0/SHA256SUMS.txt) | Для перевірки трьох архівів вище. |

```bash
tar -xzf TwitchVODArchiver-v1.1.0-Linux-x86_64.tar.gz
./TwitchVODArchiver/TwitchVODArchiver
```

**FFmpeg і FFprobe вже в обох пакунках.** Розпакуйте програму в папку, доступну для запису. Залиште `bin` та `_internal` поруч із нею. Для перемикання мови відкрийте **Налаштування → Мова**.

### Перший запуск

1. Для тесту без публікації відкрийте **Налаштування → Збереження**. Увімкніть збереження оригіналу на диску й вимкніть надсилання в Telegram.
2. Відкрийте **Бібліотека → Додати VOD** і вставте посилання на публічний запис. Виберіть якість, повний запис або уривок. Для цього не потрібні ключі Twitch.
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
- Фільтруйте бібліотеку за чергою, повними записами, уривками й помилками. Переглядайте тривалість, стан, шлях і кількість надісланих частин. Відкривайте збережені оригінали або імпортуйте дані з попередньої папки.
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
- Перемикайте українську й англійську мови, світлу й темну теми. У Windows можна використовувати системну тему. У налаштуваннях є покрокові підказки для отримання ключів Twitch і Telegram.

### Оновлення й приватність

Перед оновленням дочекайтеся завершення роботи або зупиніть чергу й закрийте інші копії програми. Для ручного оновлення спочатку закрийте програму й зробіть резервну копію папки. Збережіть налаштування, бібліотеку, сесію, чергу та відео. Після зміни шляху повторно ввімкніть розклад. Зберігайте лише матеріали, на які маєте право. Не публікуйте ключі, cookies, сесію або робочу папку.

### Перевірка та ліцензія

Перевірки охоплюють обидві мови, підготовку відео, оновлення та відновлення попередньої збірки. Для перевірки оновлення використовується ізольована копія програми й тестовий пакунок. Telegram імітується, без публікації в реальному каналі.

Код архіватора поширюється за GNU GPL версії 3 (`GPL-3.0-only`), без гарантій у межах, дозволених законом. Сторонні компоненти мають власні ліцензії. Вихідні матеріали FFmpeg 8.1.4 та x264 і сценарії збірки є в `licenses/FFmpeg` для Windows та в `licenses` для Linux.

## English

Save entire Twitch recordings or clips to disk, Telegram or both. For a local video, send the full file or a time range to Telegram without a Twitch link.

**[User guide](work/GUIDE.en.md)** · [Build from source](BUILD.en.md) · [License](LICENSE)

### What’s new in v1.1.0

Open **Settings → About** to check for updates, report a bug or support the project.

- **Version and updates.** Opening the app checks GitHub for a stable release at most once every 24 hours. Scheduled jobs skip this check. Choose **Later** to dismiss the notice or use **Check for updates** manually at any time. When a newer package is available for your system, click **Update** and confirm the restart. The app verifies SHA-256 and replaces its program files while keeping your settings, library, Telegram session and queue.
- **Feedback.** Separate GitHub forms for bugs and suggestions open in your interface language. The app fills in the version, build number and operating system. You review and submit the text yourself. Issues are public. Logs and settings are never attached automatically.
- **Support the project.** Optionally contribute via the [monobank jar](https://send.monobank.ua/jar/AeGTwjxReX) or open the [repository](https://github.com/keleriuss/twitch-vod-archiver) and click **Star**.
- **Help.** The same page provides the guide in your language, GitHub links, the license and third-party information.

If you have v1.0.0 or the original build 68, download the archive manually. Future checks will offer only newer public versions.

### Downloads

| Package | How to start |
| --- | --- |
| [Windows x64 · ZIP](https://github.com/keleriuss/twitch-vod-archiver/releases/download/v1.1.0/TwitchVODArchiver-v1.1.0-Windows-x64.zip) | Extract the entire folder and run `TwitchVODArchiver.exe`. |
| [Linux x86-64 · TAR.GZ](https://github.com/keleriuss/twitch-vod-archiver/releases/download/v1.1.0/TwitchVODArchiver-v1.1.0-Linux-x86_64.tar.gz) | Requires glibc 2.36+ and X11 or XWayland. Run the commands below without `sudo`. |
| [Source code · ZIP](https://github.com/keleriuss/twitch-vod-archiver/releases/download/v1.1.0/TwitchVODArchiver-v1.1.0-source.zip) | Source, tests and build scripts for both platforms. |
| [SHA-256 checksums](https://github.com/keleriuss/twitch-vod-archiver/releases/download/v1.1.0/SHA256SUMS.txt) | Verify the three archives above. |

```bash
tar -xzf TwitchVODArchiver-v1.1.0-Linux-x86_64.tar.gz
./TwitchVODArchiver/TwitchVODArchiver
```

**Both packages include FFmpeg and FFprobe.** Extract the app to a writable directory. Keep `bin` and `_internal` next to the executable. Change the language in **Settings → Language**.

### First run

1. To test without posting, open **Settings → Storage**. Enable **Keep the original on disk** and disable **Send to Telegram**.
2. Open **Library → Add VOD** and paste a public recording link. Choose the quality and either a full recording or a clip. No Twitch keys are required for this step.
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
- Filter your library by queued jobs, full recordings, clips and errors. View duration, status, file path and the number of parts sent. Open saved originals or import data from a previous folder.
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
- Switch between Ukrainian and English and between light and dark themes. Windows also offers a system theme option. Settings include step-by-step instructions for getting Twitch and Telegram keys.

### Updates and privacy

Before updating, finish processing or pause the queue and close other copies of the app. For a manual update, close the app and back up its folder first. Keep settings, library, session, queue and videos. Re-enable scheduling if the path changes. Only archive material you are authorized to use. Never publish credentials, cookies, your session or your working folder.

### Verification and license

Tests cover both languages, video preparation, in-place updates and rollback. Update tests use an isolated installation and a test package. Telegram is simulated without posting to a live channel.

The archiver is licensed under GNU GPL version 3 only (`GPL-3.0-only`), without warranty to the extent permitted by law. Third-party components retain their own licenses. The FFmpeg 8.1.4 and x264 sources and build scripts are under `licenses/FFmpeg` on Windows and `licenses` on Linux.
