# Telegram AI Automation Bot (all free)

## What it does
- **Assistant:** chat with it privately (only you / ALLOWED_IDS).
- **Channel auto-post:** daily post on your theme. Default: draft comes to you with Post/Skip buttons.
- **Reminders:** `/remind 30m text`, `/remind 18:30 text` (survive restarts).
- **Daily group summary:** sent to you at SUMMARY_TIME (also `/summary`).
- **Group helper:** welcome message, replies when mentioned, optional link/word moderation.

## Setup (15 min)
1. Telegram: @BotFather -> /newbot -> copy token. Get your id from @userinfobot.
2. Free AI key: aistudio.google.com -> Get API key (or use Ollama: PROVIDER=ollama).
3. `pip install -r requirements.txt`, copy `.env.example` to `.env`, fill it.
4. `python bot.py`, then send /start to your bot.
5. Channel: add bot as admin with "Post messages". Group: add bot as admin to moderate.
   For summaries/replies in groups, BotFather -> /setprivacy -> Disable, then re-add the bot.

## Daily use
    /topic Interesting science facts
    /autopost on
    /postnow          (test one draft)

## Running 24/7 for free
The bot must stay running. Easiest: your PC (or an old phone/Raspberry Pi) with the script open.
Free cloud hosts exist but their limits change often, check before relying on one.

## Notes
- Group messages are kept in memory only (last 300 per group) and cleared after each summary or restart.
- Gemini free tier has rate limits; the bot waits/retries. Free models can state wrong facts, so keep
  AUTO_PUBLISH=false until you trust the output.
- Keep `.env` private; never share BOT_TOKEN or API keys.
