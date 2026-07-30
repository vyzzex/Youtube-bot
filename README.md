# 🎬 YouTube Downloader Bot

Telegram-бот для скачивания видео и аудио с YouTube.
Без платных API — использует только **yt-dlp** (открытый инструмент).

---

## ✨ Возможности

| Функция | Описание |
|--------|----------|
| 📺 Видео | Скачивание в любом доступном качестве (144p – 4K) |
| 🎵 Аудио | Извлечение MP3 с выбором битрейта |
| 🖼 Превью | Показывает обложку, название, канал, длину, просмотры |
| ⚙️ Выбор качества | Интерактивная клавиатура с кнопками |
| 📊 Прогресс | Прогресс-бар скачивания в реальном времени |
| ▶️ Стриминг | Видео сразу воспроизводится в Telegram |
| 🔗 Shorts | Поддержка YouTube Shorts |

---

## 🚀 Быстрый старт

### 1. Получи токен бота

1. Открой Telegram, найди **@BotFather**
2. Отправь `/newbot` и следуй инструкциям
3. Скопируй токен вида `1234567890:AABBcc...`

### 2. Установка и запуск (локально)

```bash
# Клонируй или скачай файлы
cd youtube-bot

# Установи зависимости
pip install -r requirements.txt

# Установи ffmpeg (нужен для HD-видео)
# macOS:
brew install ffmpeg
# Ubuntu/Debian:
sudo apt install ffmpeg
# Windows: https://ffmpeg.org/download.html

# Задай токен и запусти
export BOT_TOKEN="твой_токен_здесь"
python bot.py
```

### 3. Запуск через Docker (рекомендуется для сервера)

```bash
# Скопируй и заполни .env
cp .env.example .env
nano .env   # вставь свой BOT_TOKEN

# Запусти
docker-compose up -d

# Логи
docker-compose logs -f
```

---

## 📁 Структура проекта

```
youtube_bot/
├── bot.py              # Основной код бота
├── requirements.txt    # Python-зависимости
├── Dockerfile          # Docker-образ
├── docker-compose.yml  # Оркестрация
├── .env.example        # Шаблон переменных окружения
└── README.md           # Эта документация
```

---

## ⚙️ Конфигурация

Все настройки — в начале `bot.py`:

| Параметр | По умолчанию | Описание |
|---------|------------|----------|
| `BOT_TOKEN` | (env) | Токен от BotFather |
| `MAX_FILE_SIZE_MB` | 100 | Лимит файла (MB) |
| `DOWNLOAD_DIR` | `/tmp/ytbot_downloads` | Папка для временных файлов |

---

## 🔧 Технологии

- **[python-telegram-bot](https://python-telegram-bot.org/)** v21 — асинхронная библиотека для Telegram Bot API
- **[yt-dlp](https://github.com/yt-dlp/yt-dlp)** — форк youtube-dl с активной поддержкой, обходит большинство ограничений
- **ffmpeg** — слияние видео- и аудиопотоков для HD-качества

---

## ⚠️ Ограничения

- **100 МБ** — максимальный размер файла для обычных пользователей Telegram  
  (Bot API Premium позволяет до 2 ГБ, но требует отдельной настройки)
- Видео с **возрастными ограничениями** могут требовать cookies браузера  
  (см. [yt-dlp cookies](https://github.com/yt-dlp/yt-dlp#passing-cookies-from-browser))
- **Плейлисты** не поддерживаются намеренно (только одиночные видео)

---

## 🍪 Если видео требует авторизации

Некоторые видео (18+, члены канала и т.д.) требуют cookies:

```bash
# Экспортируй cookies из браузера (расширение Get cookies.txt LOCALLY)
# Затем укажи путь в yt_dlp options в bot.py:
ydl_opts = {
    ...
    "cookiefile": "/path/to/cookies.txt",
}
```

---

## 📜 Лицензия

MIT — используй свободно в личных и коммерческих проектах.

При нахождении ошибок писать в Telegram @vyzzex
