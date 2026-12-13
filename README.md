# INK AI — Telegram + VPS Starter

This is a **dataset collection and backup starter**, not a completed or trained image AI model.

It provides:
- Private Telegram control panel
- Image uploads (Telegram photo or image document)
- Direct HTTPS image URL import
- Human-written descriptions/captions
- SQLite metadata database
- Local image storage
- Dataset statistics
- One-click ZIP export when the archive fits Telegram's document limit
- Model-info placeholder that clearly reports when no model is installed

## Important hardware and model limitations

Your VPS has 4 GB RAM, CPU only, and 20 GB storage. This is appropriate for collecting a small dataset and running tiny experiments. It is not enough to train a competitive modern text-to-image or general-purpose vision-language model from scratch.

Uploading an image and writing what it contains **stores a labelled example**. It does not automatically teach a neural network or create a working image-understanding model. A separate model architecture, training pipeline, validation set, and evaluation process must be implemented and tested.

This starter deliberately does not pretend that a model is already trained. `/modelinfo` reports that honestly.

## Requirements

- Linux VPS (Ubuntu/Debian recommended)
- Python 3.10+
- A Telegram bot token from the official BotFather
- Your numeric Telegram user ID
- At least a few GB of free disk space

## 1. Upload and extract

Upload this ZIP to your VPS using your VPS provider's file manager/SFTP, then:

```bash
unzip INK-AI-Telegram-VPS.zip
cd INK-AI-Telegram-VPS
```

## 2. Create a virtual environment

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
pip install -r requirements.txt
```

If `venv` is unavailable on Ubuntu/Debian:
```bash
sudo apt update
sudo apt install -y python3-venv python3-pip
```

## 3. Configure secrets

```bash
cp .env.example .env
nano .env
```

Set:
- `BOT_TOKEN`: your BotFather token
- `OWNER_IDS`: your numeric Telegram user ID

Do not share `.env`, bot tokens, SSH keys, or VPS passwords. Do not put `.env` in a ZIP backup.

## 4. Run

```bash
source .venv/bin/activate
python bot.py
```

Open your bot and send `/start`.

## 5. Run persistently with systemd

Edit `ink-ai.service` and replace `/opt/INK-AI-Telegram-VPS` with the actual absolute project path. Then:

```bash
sudo cp ink-ai.service /etc/systemd/system/ink-ai.service
sudo systemctl daemon-reload
sudo systemctl enable --now ink-ai
sudo systemctl status ink-ai
```

View logs:
```bash
journalctl -u ink-ai -f
```

## Using the bot

1. Press **Add image** or send a photo.
2. After the bot confirms receipt, send a natural-language description.
3. Use **Add image URL** for a direct HTTPS image URL.
4. Use **Dataset** and **Statistics** to review saved samples.
5. Use **Export ZIP** to create a backup.

Use images you own or have permission to use. Avoid uploading private or sensitive images of other people without their permission.

## Telegram file-size notes

Telegram's hosted Bot API has file-size limits. Large media may fail to download, and very large ZIP backups may not be sendable as one Telegram document. This starter limits URL imports and reports when a ZIP is too large to send. For large backups, use SFTP or your VPS provider's secure file transfer/download feature. Do not expose a public unauthenticated file server.

## Storage notes

The dataset is stored in `data/`:
- `data/media/`: uploaded images
- `data/ink_ai.sqlite3`: captions and metadata
- `data/exports/`: ZIP backups
- `data/logs/`: bot logs

Check disk space regularly:
```bash
df -h
du -sh data
```

## Next development stage

Before claiming INK AI can understand images or generate images, implement and validate a real model pipeline. For image understanding, begin with a small supervised classifier on a limited set of categories. For text-to-image generation from random initialization, expect extremely low quality on this hardware; use a GPU machine for meaningful experiments.
