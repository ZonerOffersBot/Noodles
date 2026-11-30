"""Telegram AI automation bot: assistant, channel auto-post, reminders, daily summary, group moderation."""
import asyncio, json, logging, os, re, uuid
from collections import defaultdict, deque
from datetime import datetime, time as dtime, timedelta
from functools import wraps
from pathlib import Path
from zoneinfo import ZoneInfo

from dotenv import load_dotenv
load_dotenv()

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.ext import (ApplicationBuilder, CallbackQueryHandler, CommandHandler,
                          ContextTypes, MessageHandler, filters)
import ai

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

TOKEN = os.environ["BOT_TOKEN"]
OWNER = int(os.environ["OWNER_ID"])
ALLOWED = {OWNER, *[int(x) for x in os.getenv("ALLOWED_IDS", "").split(",") if x.strip()]}
CHANNEL = os.getenv("CHANNEL_ID", "").strip()
TZ = ZoneInfo(os.getenv("BOT_TZ", "Asia/Kolkata"))
LANG = os.getenv("LANGUAGE", "Hinglish")
POST_TIME = os.getenv("POST_TIME", "09:00")
SUMMARY_TIME = os.getenv("SUMMARY_TIME", "21:00")
flag = lambda k, d="false": os.getenv(k, d).lower() == "true"
AUTO_PUBLISH, GROUP_REPLY, ANTI_LINKS = flag("AUTO_PUBLISH"), flag("GROUP_REPLY", "true"), flag("ANTI_LINKS")
BANNED = [w.strip().lower() for w in os.getenv("BANNED_WORDS", "").split(",") if w.strip()]

SYSTEM = (f"You are a helpful assistant inside Telegram. Reply in {LANG}, concise "
          "(under 150 words unless asked). If you are unsure of a fact, say so.")

STATE_FILE = Path("state.json")
state = (json.loads(STATE_FILE.read_text("utf-8")) if STATE_FILE.exists()
         else {"reminders": [], "topic": "", "autopost": False, "recent": []})
hist = defaultdict(lambda: deque(maxlen=10))
glog = defaultdict(lambda: {"title": "", "msgs": deque(maxlen=300)})  # in memory only


def save():
    STATE_FILE.write_text(json.dumps(state, ensure_ascii=False, indent=2), "utf-8")


async def ask(prompt):
    return await asyncio.to_thread(ai.ask, prompt, SYSTEM)


def owner_only(fn):
    @wraps(fn)
    async def wrapper(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
        if update.effective_user and update.effective_user.id == OWNER:
            return await fn(update, ctx)
    return wrapper


def hhmm(s):
    h, m = s.split(":")
    return dtime(int(h), int(m), tzinfo=TZ)


# ---------- assistant (private chat) ----------
async def private_chat(update: Update, ctx):
    uid = update.effective_user.id
    if uid not in ALLOWED:
        await update.message.reply_text("Ye private bot hai.")
        return
    hist[uid].append(f"User: {update.message.text}")
    try:
        reply = await ask("\n".join(hist[uid]) + "\nAssistant:")
    except Exception as e:
        reply = f"AI error: {e}"
    hist[uid].append(f"Assistant: {reply}")
    await update.message.reply_text(reply[:4000])


# ---------- groups: log, moderate, reply ----------
async def is_admin(chat, uid):
    if uid == OWNER:
        return True
    try:
        return (await chat.get_member(uid)).status in ("administrator", "creator")
    except Exception:
        return False


async def group_text(update: Update, ctx):
    m, chat, user = update.effective_message, update.effective_chat, update.effective_user
    if not m or not m.text or not user or user.is_bot:
        return
    d = glog[chat.id]
    d["title"] = chat.title or str(chat.id)
    d["msgs"].append(f"{user.first_name}: {m.text}")

    if (ANTI_LINKS or BANNED) and not await is_admin(chat, user.id):
        low = m.text.lower()
        if (ANTI_LINKS and re.search(r"https?://|t\.me/|www\.", low)) or any(w in low for w in BANNED):
            try:
                await m.delete()
                await ctx.bot.send_message(chat.id, f"{user.first_name}, ye message allowed nahi hai.")
            except Exception as e:
                logging.warning("moderation failed (bot admin hai?): %s", e)
            return

    if GROUP_REPLY:
        mentioned = f"@{ctx.bot.username}".lower() in m.text.lower()
        replied = bool(m.reply_to_message and m.reply_to_message.from_user
                       and m.reply_to_message.from_user.id == ctx.bot.id)
        if mentioned or replied:
            try:
                q = m.text.replace(f"@{ctx.bot.username}", "").strip()
                await m.reply_text((await ask(f"User: {q}\nAssistant:"))[:4000])
            except Exception as e:
                await m.reply_text(f"AI error: {e}")


async def welcome(update: Update, ctx):
    names = ", ".join(u.first_name for u in update.message.new_chat_members if not u.is_bot)
    if names:
        await update.message.reply_text(f"Welcome {names}! 👋 Group ke rules padh lena.")


# ---------- channel auto-post ----------
async def post_flow(ctx, force=False):
    if not force and not state["autopost"]:
        return
    if not state["topic"]:
        await ctx.bot.send_message(OWNER, "Pehle /topic <theme> set karo.")
        return
    avoid = "; ".join(p[:60] for p in state["recent"][-8:])
    try:
        text = await ask(
            f"Write ONE engaging Telegram channel post (60-110 words) on this theme: {state['topic']}. "
            f"Pick a fresh specific angle. Do not repeat these earlier posts: {avoid or 'none'}. "
            "Only include facts you are sure about. End with one short question.")
    except Exception as e:
        await ctx.bot.send_message(OWNER, f"Post banane mein error: {e}")
        return
    if AUTO_PUBLISH and CHANNEL:
        await ctx.bot.send_message(CHANNEL, text)
        state["recent"] = (state["recent"] + [text])[-20:]
        save()
    else:
        did = uuid.uuid4().hex[:8]
        ctx.bot_data[did] = text
        kb = InlineKeyboardMarkup([[InlineKeyboardButton("✅ Post", callback_data=f"post:{did}"),
                                    InlineKeyboardButton("❌ Skip", callback_data=f"skip:{did}")]])
        await ctx.bot.send_message(OWNER, f"📝 Draft:\n\n{text}", reply_markup=kb)


async def on_button(update: Update, ctx):
    q = update.callback_query
    await q.answer()
    if q.from_user.id != OWNER:
        return
    action, did = q.data.split(":", 1)
    text = ctx.bot_data.pop(did, None)
    if text is None:
        await q.edit_message_text("Draft expire ho gaya (bot restart hua).")
    elif action == "post":
        try:
            await ctx.bot.send_message(CHANNEL, text)
            state["recent"] = (state["recent"] + [text])[-20:]
            save()
            await q.edit_message_text("✅ Posted:\n\n" + text)
        except Exception as e:
            await q.edit_message_text(f"Post fail (CHANNEL_ID / bot admin check karo): {e}")
    else:
        await q.edit_message_text("❌ Skipped")


# ---------- reminders ----------
def parse_when(s):
    now = datetime.now(TZ)
    m = re.fullmatch(r"(\d+)([mhd])", s.lower())
    if m:
        n = int(m[1])
        return now + {"m": timedelta(minutes=n), "h": timedelta(hours=n), "d": timedelta(days=n)}[m[2]]
    m = re.fullmatch(r"(\d{1,2}):(\d{2})", s)
    if m and int(m[1]) < 24 and int(m[2]) < 60:
        t = now.replace(hour=int(m[1]), minute=int(m[2]), second=0, microsecond=0)
        return t if t > now else t + timedelta(days=1)
    return None


async def fire(ctx):
    r = ctx.job.data
    await ctx.bot.send_message(r["chat"], f"⏰ Reminder: {r['text']}")
    state["reminders"] = [x for x in state["reminders"] if x["id"] != r["id"]]
    save()


def schedule(jq, r):
    when = max(datetime.fromisoformat(r["when"]), datetime.now(TZ) + timedelta(seconds=5))
    jq.run_once(fire, when=when, data=r, name=r["id"])


@owner_only
async def cmd_remind(update: Update, ctx):
    if len(ctx.args) < 2 or (when := parse_when(ctx.args[0])) is None:
        await update.message.reply_text("Use: /remind 30m doodh lao   ya   /remind 18:30 meeting")
        return
    r = {"id": uuid.uuid4().hex[:6], "chat": update.effective_chat.id,
         "when": when.isoformat(), "text": " ".join(ctx.args[1:])}
    state["reminders"].append(r)
    save()
    schedule(ctx.job_queue, r)
    await update.message.reply_text(f"✅ Set: {when:%d %b %H:%M}")


@owner_only
async def cmd_reminders(update: Update, ctx):
    rs = state["reminders"]
    await update.message.reply_text("\n".join(
        f"{r['id']}  {datetime.fromisoformat(r['when']):%d %b %H:%M}  {r['text']}" for r in rs) or "Koi reminder nahi.")


# ---------- daily summary ----------
async def do_summary(ctx):
    sent = False
    for cid, d in list(glog.items()):
        if not d["msgs"]:
            continue
        chat_text = "\n".join(list(d["msgs"])[-150:])
        try:
            s = await ask("Summarize this Telegram group chat in 5 short bullets "
                          f"(key topics, decisions, open questions):\n{chat_text}")
            await ctx.bot.send_message(OWNER, f"📋 {d['title']}\n\n{s}"[:4000])
            d["msgs"].clear()
            sent = True
        except Exception as e:
            await ctx.bot.send_message(OWNER, f"Summary error ({d['title']}): {e}")
    return sent


# ---------- owner commands ----------
@owner_only
async def cmd_start(update: Update, ctx):
    await update.message.reply_text(
        "Commands:\n/topic <theme> - channel post ka theme\n/autopost on|off\n/postnow - abhi draft banao\n"
        "/remind 30m text | /remind 18:30 text\n/reminders\n/summary - groups ka summary abhi\n/clear - chat memory reset\n\n"
        "Private mein kuch bhi poocho. Groups mein mention karo.")


@owner_only
async def cmd_topic(update: Update, ctx):
    state["topic"] = " ".join(ctx.args)
    save()
    await update.message.reply_text(f"Topic set: {state['topic'] or '(khaali)'}")


@owner_only
async def cmd_autopost(update: Update, ctx):
    on = bool(ctx.args) and ctx.args[0].lower() == "on"
    state["autopost"] = on
    save()
    await update.message.reply_text(f"Auto-post {'ON ✅' if on else 'OFF'} (roz {POST_TIME})")


@owner_only
async def cmd_postnow(update: Update, ctx):
    await post_flow(ctx, force=True)


@owner_only
async def cmd_summary(update: Update, ctx):
    if not await do_summary(ctx):
        await update.message.reply_text("Koi naye group messages nahi mile.")


@owner_only
async def cmd_clear(update: Update, ctx):
    hist.pop(update.effective_user.id, None)
    await update.message.reply_text("Memory clear.")


async def on_error(update, ctx):
    logging.error("Error: %s", ctx.error)


async def job_post(ctx):
    await post_flow(ctx)


async def job_summary(ctx):
    await do_summary(ctx)


async def post_init(app):
    for r in state["reminders"]:
        schedule(app.job_queue, r)
    app.job_queue.run_daily(job_post, time=hhmm(POST_TIME), name="daily_post")
    app.job_queue.run_daily(job_summary, time=hhmm(SUMMARY_TIME), name="daily_summary")


def main():
    app = ApplicationBuilder().token(TOKEN).post_init(post_init).build()
    for name, fn in [("start", cmd_start), ("help", cmd_start), ("topic", cmd_topic),
                     ("autopost", cmd_autopost), ("postnow", cmd_postnow), ("remind", cmd_remind),
                     ("reminders", cmd_reminders), ("summary", cmd_summary), ("clear", cmd_clear)]:
        app.add_handler(CommandHandler(name, fn))
    app.add_handler(CallbackQueryHandler(on_button))
    app.add_handler(MessageHandler(filters.StatusUpdate.NEW_CHAT_MEMBERS, welcome))
    app.add_handler(MessageHandler(filters.ChatType.GROUPS & filters.TEXT & ~filters.COMMAND, group_text))
    app.add_handler(MessageHandler(filters.ChatType.PRIVATE & filters.TEXT & ~filters.COMMAND, private_chat))
    app.add_error_handler(on_error)
    app.run_polling()


if __name__ == "__main__":
    main()
