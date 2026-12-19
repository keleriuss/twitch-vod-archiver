"""Offline setup instructions. Only the explicit website button opens a URL."""
import ui_language


SITES = {
    "Twitch": "https://dev.twitch.tv/console/apps",
    "Telegram": "https://my.telegram.org/apps",
}

HINTS = {
    "STREAMER_LOGIN": (
        "Для twitch.tv/example введіть лише example. Це канал, записи якого потрібно шукати.",
        "For twitch.tv/example enter just example. This is the channel to check for recordings."),
    "TWITCH_CLIENT_ID": (
        "У консолі Twitch відкрийте Applications → Manage і скопіюйте Client ID. Для публічного VOD за посиланням ключі не потрібні.",
        "In the Twitch console, open Applications → Manage and copy the Client ID. Public VOD links work without keys."),
    "TWITCH_CLIENT_SECRET": (
        "Використайте секрет того самого застосунку Twitch. У Manage кнопка New Secret скасовує попередній ключ. Зберігайте його в таємниці.",
        "Use the secret for the same Twitch app. New Secret under Manage invalidates the previous key. Keep it private."),
    "TWITCH_COOKIES": (
        "Для публічних VOD залиште поле порожнім. Якщо маєте доступ за підпискою, увійдіть на twitch.tv і через довірений засіб експорту cookies збережіть лише cookies цього сайту у форматі Netscape (cookies.txt). Виберіть файл тут і нікому його не передавайте.",
        "Leave blank for public VODs. If you have subscriber access, sign in to twitch.tv and use a trusted cookie exporter to save only this site’s cookies in Netscape format (cookies.txt). Select the file here and keep it private."),
    "TG_API_ID": (
        "На my.telegram.org відкрийте API development tools. Скопіюйте число з поля App api_id. Це ідентифікатор застосунку.",
        "Open API development tools at my.telegram.org. Copy the number in App api_id. This identifies your application."),
    "TG_API_HASH": (
        "Скопіюйте App api_hash з тієї ж сторінки API development tools, що й API ID. Зберігайте цей ключ у таємниці.",
        "Copy App api_hash from the same API development tools page as your API ID. Keep this key private."),
    "TG_PHONE": (
        "Введіть номер облікового запису Telegram з кодом країни, наприклад +380XXXXXXXXX. Цей обліковий запис повинен мати право публікувати в каналі.",
        "Enter the Telegram account’s phone number with country code, e.g. +380XXXXXXXXX. The account needs permission to post in the channel."),
    "TG_CHANNEL": (
        "Увійдіть у Telegram і натисніть «Вибрати канал». Можна також ввести публічне ім’я @channel або числовий ID каналу, наприклад -1001234567890. Звичайна назва та посилання-запрошення не підходять.",
        "Sign in to Telegram and click “Choose channel”. You can also enter a public @username or a numeric channel ID such as -1001234567890. Display names and invite links won’t work."),
}

GUIDES = {
    "Twitch": (
        ("Ключі потрібні для перевірки каналу й розкладу. Публічний VOD можна додати за посиланням без ключів.",
         "Keys are needed for channel checks and scheduling. You can add a public VOD by URL without keys."),
        ("Увійдіть у Twitch Developer Console. Для реєстрації потрібна двофакторна автентифікація.",
         "Sign in to the Twitch Developer Console. Registration requires two-factor authentication."),
        ("Відкрийте Applications. Якщо застосунок уже є, перейдіть до кроку 4. Інакше натисніть Register Your Application.",
         "Open Applications. If you already have an app, skip to step 4. Otherwise click Register Your Application."),
        ("Вкажіть унікальне ім’я, наприклад MyVodArchive123. У OAuth Redirect URLs додайте http://localhost:3000 кнопкою Add. Виберіть категорію, тип Confidential і натисніть Create.",
         "Enter a unique name such as MyVodArchive123. Under OAuth Redirect URLs add http://localhost:3000 using Add. Select a category, choose Confidential and click Create."),
        ("Відкрийте Manage біля застосунку. Скопіюйте Client ID у відповідне поле архіватора.",
         "Click Manage next to your app. Copy Client ID into the matching field in the archiver."),
        ("Вставте збережений Client Secret. Якщо створюєте ключ уперше, натисніть New Secret і відразу скопіюйте його.",
         "Paste your saved Client Secret. To create your first secret, click New Secret and copy it immediately."),
        ("New Secret скасовує попередній ключ. Не передавайте секретний ключ іншим.",
         "New Secret invalidates the previous secret. Never share your secret.")),
    "Telegram": (
        ("Архіватор публікує відео від вашого облікового запису. Створювати бота через BotFather не потрібно.",
         "The archiver uses your Telegram account to post videos. You don’t need to create a bot with BotFather."),
        ("Увійдіть на my.telegram.org за номером телефону з кодом країни. Підтвердьте вхід кодом із Telegram.",
         "Sign in at my.telegram.org using your phone number with country code. Enter the code sent via Telegram."),
        ("Відкрийте API development tools. Якщо вже бачите дані застосунку, перейдіть до кроку 4.",
         "Open API development tools. If your app details are already shown, skip to step 4."),
        ("Укажіть App title (наприклад, My VOD Archive), Short name (myvodarchive) і Platform (Desktop). Заповніть решту обов’язкових полів і натисніть Create application.",
         "Enter an App title (e.g. My VOD Archive), Short name (myvodarchive) and Platform (Desktop). Complete the required fields and click Create application."),
        ("Скопіюйте App api_id в API ID, а App api_hash в API Hash. Введіть номер телефону в архіваторі.",
         "Copy App api_id to API ID and App api_hash to API Hash. Enter your phone number in the archiver."),
        ("Натисніть «Увійти в Telegram», підтвердьте вхід і виберіть канал, де маєте право публікувати.",
         "Click “Sign in to Telegram”, confirm sign-in and choose a channel where you can post."),
        ("Нікому не передавайте API Hash, коди входу чи файл tg.session.",
         "Never share your API Hash, login codes or tg.session file.")),
}


def hint(key):
    return HINTS[key][ui_language.language == "en"]


def guide(service):
    return [pair[ui_language.language == "en"] for pair in GUIDES[service]]


def publishing_channels(dialogs):
    """Use the marked dialog ID and the rights already returned by Telegram."""
    result = []
    for dialog in dialogs:
        channel = dialog.entity
        if not getattr(channel, "broadcast", False) or getattr(channel, "left", False):
            continue
        rights = getattr(channel, "admin_rights", None)
        if getattr(channel, "creator", False) or getattr(rights, "post_messages", False):
            username = getattr(channel, "username", None)
            result.append((dialog.name, "@" + username if username else "", str(dialog.id)))
    return sorted(result, key=lambda row: row[0].casefold())
