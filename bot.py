"""Main Telegram Bot & Scheduler for the Creator AI Agent System."""

from __future__ import annotations

import asyncio
import datetime as dt
import logging
import os
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from dotenv import load_dotenv
from telegram import Update
from telegram.ext import (
    Application,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    filters,
)

import agents
import db

load_dotenv()

logging.basicConfig(
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
    level=logging.INFO,
)
logger = logging.getLogger("creator_ai_bot")

TELEGRAM_MAX_LEN = 4000


def _get_timezone() -> ZoneInfo:
    tz_name = os.getenv("TIMEZONE", "Asia/Kolkata").strip() or "Asia/Kolkata"
    return ZoneInfo(tz_name)


def _get_admin_ids() -> set[int]:
    raw = os.getenv("ADMIN_TELEGRAM_ID", "").strip()
    ids: set[int] = set()
    for part in raw.replace(";", ",").split(","):
        part = part.strip()
        if part.isdigit():
            ids.add(int(part))
    return ids


def _is_admin(user_id: int | None) -> bool:
    if user_id is None:
        return False
    return user_id in _get_admin_ids()


def _get_hour(env_name: str, default: int) -> int:
    raw = os.getenv(env_name, str(default)).strip()
    try:
        val = int(raw)
        if 0 <= val <= 23:
            return val
    except ValueError:
        pass
    return default


def _split_message(text: str, limit: int = TELEGRAM_MAX_LEN) -> list[str]:
    text = text.strip()
    if len(text) <= limit:
        return [text] if text else []
    chunks: list[str] = []
    remaining = text
    while remaining:
        if len(remaining) <= limit:
            chunks.append(remaining)
            break
        split_at = remaining.rfind("\n", 0, limit)
        if split_at == -1:
            split_at = remaining.rfind(" ", 0, limit)
        if split_at == -1:
            split_at = limit
        chunks.append(remaining[:split_at].strip())
        remaining = remaining[split_at:].strip()
    return [c for c in chunks if c]


async def _send_long_chat(bot: Any, chat_id: int, text: str) -> None:
    for chunk in _split_message(text):
        await bot.send_message(chat_id=chat_id, text=chunk)


async def _reply_long(update: Update, text: str) -> None:
    if not update.effective_message:
        return
    for chunk in _split_message(text):
        await update.effective_message.reply_text(chunk)


def _ensure_client(update: Update) -> dict[str, Any]:
    chat_id = update.effective_chat.id  # type: ignore[union-attr]
    user = update.effective_user
    name = (user.full_name if user else "") or ""
    username = (user.username if user else "") or ""
    return db.upsert_client(chat_id=chat_id, name=name, username=username)


# ---------------------------------------------------------------------------
# Core Agent Delivery Helpers (used by both scheduler and manual /run_* cmds)
# ---------------------------------------------------------------------------


async def deliver_sunday_plan(bot: Any, client: dict[str, Any]) -> None:
    chat_id = client["chat_id"]
    plan = await asyncio.to_thread(agents.run_agent1_weekly_plan, client)
    db.update_client_field(chat_id, weekly_plan=plan)
    header = "SUNDAY RESEARCH & 7-DAY CONTENT PLAN (Agent 1)\n" + "=" * 32 + "\n\n"
    await _send_long_chat(bot, chat_id, header + plan)


async def deliver_daily_reminder(bot: Any, client: dict[str, Any]) -> None:
    chat_id = client["chat_id"]
    tz = _get_timezone()
    weekday_name = dt.datetime.now(tz).strftime("%A")
    reminder = await asyncio.to_thread(
        agents.run_agent1_daily_reminder, client, weekday_name
    )
    header = f"DAILY REMINDER - {weekday_name.upper()} (Agent 1)\n" + "-" * 32 + "\n\n"
    await _send_long_chat(bot, chat_id, header + reminder)


async def deliver_daily_brand_email(bot: Any, client: dict[str, Any]) -> bool:
    """Send 1 unused brand email to the client. Returns True if sent, False if queue empty."""
    chat_id = client["chat_id"]
    brand = db.get_next_unsent_brand(chat_id)
    if not brand:
        await _send_long_chat(
            bot,
            chat_id,
            "DAILY BRAND COLLAB (Agent 3)\n\n"
            "No new brand emails are left in your queue right now. "
            "Ask your manager to add the next batch of brands!",
        )
        return False

    email_draft = await asyncio.to_thread(agents.run_agent3_brand_email, client, brand)
    db.mark_brand_sent(chat_id, brand["id"])
    db.update_client_field(chat_id, last_brand_email=email_draft)
    remaining = db.count_brands_remaining(chat_id)
    header = (
        f"DAILY BRAND COLLAB PITCH (Agent 3)\n"
        f"Brands remaining in queue: {remaining}\n"
        + "-" * 32
        + "\n\n"
    )
    await _send_long_chat(bot, chat_id, header + email_draft)
    return True


async def deliver_wednesday_coach(bot: Any, client: dict[str, Any]) -> None:
    chat_id = client["chat_id"]
    report = await asyncio.to_thread(agents.run_agent4_coach, client)
    header = "WEDNESDAY PROFILE ANALYSIS & COACH (Agent 4)\n" + "=" * 32 + "\n\n"
    await _send_long_chat(bot, chat_id, header + report)


# ---------------------------------------------------------------------------
# Scheduled Jobs
# ---------------------------------------------------------------------------


async def job_sunday_plan(context: ContextTypes.DEFAULT_TYPE) -> None:
    clients = db.get_all_clients(active_only=True)
    logger.info("Running Sunday Agent 1 plan for %d clients", len(clients))
    for client in clients:
        try:
            await deliver_sunday_plan(context.bot, client)
        except Exception:
            logger.exception("Failed Sunday plan for chat_id=%s", client["chat_id"])


async def job_daily_reminder(context: ContextTypes.DEFAULT_TYPE) -> None:
    clients = db.get_all_clients(active_only=True)
    logger.info("Running Daily Agent 1 reminder for %d clients", len(clients))
    for client in clients:
        try:
            await deliver_daily_reminder(context.bot, client)
        except Exception:
            logger.exception("Failed daily reminder for chat_id=%s", client["chat_id"])


async def job_daily_brand(context: ContextTypes.DEFAULT_TYPE) -> None:
    clients = db.get_all_clients(active_only=True)
    logger.info("Running Daily Agent 3 brand email for %d clients", len(clients))
    for client in clients:
        try:
            await deliver_daily_brand_email(context.bot, client)
        except Exception:
            logger.exception("Failed daily brand email for chat_id=%s", client["chat_id"])


async def job_wednesday_coach(context: ContextTypes.DEFAULT_TYPE) -> None:
    clients = db.get_all_clients(active_only=True)
    logger.info("Running Wednesday Agent 4 coach for %d clients", len(clients))
    for client in clients:
        try:
            await deliver_wednesday_coach(context.bot, client)
        except Exception:
            logger.exception("Failed Wednesday coach for chat_id=%s", client["chat_id"])


# ---------------------------------------------------------------------------
# Creator Commands & 24/7 Listener
# ---------------------------------------------------------------------------


async def cmd_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    client = _ensure_client(update)
    admin_note = (
        "\n\nAdmin commands enabled for your account. Send /help to view them."
        if _is_admin(update.effective_user.id if update.effective_user else None)
        else ""
    )
    msg = (
        f"Hi {client['name'] or 'Creator'}! Welcome to your AI Creator Team.\n\n"
        "Here is your weekly schedule:\n"
        "- Sunday: Agent 1 sends trends & your 7-day content plan\n"
        "- Every Day: Agent 1 sends today's task reminder\n"
        "- Every Day: Agent 3 sends 1 personalized brand collab email\n"
        "- Wednesday: Agent 4 sends profile analysis & coaching advice\n"
        "- Anytime: Message me for video scripts or ideas (Agent 2)\n\n"
        "First step: set up your profile using:\n"
        "/setup @yourhandle | your niche | audience | tone | goal\n\n"
        "Example:\n"
        "/setup @fitrahul | home fitness | beginners in India | friendly Hinglish | 50k followers\n\n"
        "Send /help anytime for commands."
        + admin_note
    )
    await _reply_long(update, msg)


async def cmd_help(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    msg = (
        "CREATOR COMMANDS\n"
        "/start - Register & see welcome guide\n"
        "/setup handle | niche | audience | tone | goal - Save your profile\n"
        "/plan - View your saved weekly plan\n"
        "/today - Get today's reminder right now\n"
        "/script <topic> - Ask Agent 2 for a Reel script\n"
        "/brand - Re-read your latest brand pitch email\n"
        "/help - Show this help message\n\n"
        "Or just send any normal message and Agent 2 will reply!"
    )
    if _is_admin(update.effective_user.id if update.effective_user else None):
        msg += (
            "\n\nADMIN COMMANDS (Only You)\n"
            "/clients - List all registered clients & IDs\n"
            "/add_research <chat_id> | <raw trends & competitor data>\n"
            "/add_insights <chat_id> | <raw IG profile stats>\n"
            "/add_brands (put one brand per line: Name, email, niche, notes)\n"
            "/brands_left - Check remaining brands per client\n"
            "/run_sunday <chat_id> - Send Agent 1 weekly plan now\n"
            "/run_daily <chat_id> - Send Agent 1 daily reminder now\n"
            "/run_brand <chat_id> - Send 1 Agent 3 brand email now\n"
            "/run_wednesday <chat_id> - Send Agent 4 report now"
        )
    await _reply_long(update, msg)


async def cmd_setup(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    client = _ensure_client(update)
    raw = update.effective_message.text.partition(" ")[2].strip() if update.effective_message else ""
    if not raw:
        await _reply_long(
            update,
            "Current profile:\n"
            f"Handle: {client.get('ig_handle') or 'Not set'}\n"
            f"Niche: {client.get('niche') or 'Not set'}\n"
            f"Audience: {client.get('audience') or 'Not set'}\n"
            f"Tone: {client.get('tone') or 'Not set'}\n"
            f"Goal: {client.get('goal') or 'Not set'}\n\n"
            "To update, send:\n"
            "/setup @handle | niche | audience | tone | goal",
        )
        return

    parts = [p.strip() for p in raw.split("|")]
    updates: dict[str, str] = {}
    keys = ["ig_handle", "niche", "audience", "tone", "goal", "competitors"]
    for idx, key in enumerate(keys):
        if idx < len(parts) and parts[idx]:
            updates[key] = parts[idx]

    db.update_client_field(client["chat_id"], **updates)
    updated = db.get_client(client["chat_id"]) or client
    await _reply_long(
        update,
        "Profile saved!\n"
        f"Handle: {updated.get('ig_handle') or '-'}\n"
        f"Niche: {updated.get('niche') or '-'}\n"
        f"Audience: {updated.get('audience') or '-'}\n"
        f"Tone: {updated.get('tone') or '-'}\n"
        f"Goal: {updated.get('goal') or '-'}",
    )


async def cmd_plan(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    client = _ensure_client(update)
    plan = (client.get("weekly_plan") or "").strip()
    if not plan:
        await _reply_long(
            update,
            "No weekly plan is saved yet. Your next Sunday Agent 1 plan will appear here automatically!",
        )
        return
    await _reply_long(update, "YOUR SAVED WEEKLY PLAN\n\n" + plan)


async def cmd_today(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    client = _ensure_client(update)
    await _reply_long(update, "Preparing today's reminder...")
    try:
        await deliver_daily_reminder(context.bot, client)
    except Exception as exc:
        logger.exception("Error in /today")
        await _reply_long(update, f"Could not generate reminder right now: {exc}")


async def cmd_script(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    client = _ensure_client(update)
    topic = update.effective_message.text.partition(" ")[2].strip() if update.effective_message else ""
    if not topic:
        await _reply_long(
            update,
            "Tell me the topic! Example:\n/script 3 easy fat-loss breakfasts for beginners",
        )
        return
    await _reply_long(update, "Writing your script (Agent 2)...")
    try:
        history = db.get_chat_history(client["chat_id"])
        reply = await asyncio.to_thread(
            agents.run_agent2_chat_or_script,
            client,
            f"Write a complete, ready-to-shoot Instagram Reel script for this topic: {topic}",
            history,
        )
        db.append_chat_message(client["chat_id"], "user", f"/script {topic}")
        db.append_chat_message(client["chat_id"], "assistant", reply)
        await _reply_long(update, reply)
    except Exception as exc:
        logger.exception("Error in /script")
        await _reply_long(update, f"Could not write script right now: {exc}")


async def cmd_brand(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    client = _ensure_client(update)
    last_email = (client.get("last_brand_email") or "").strip()
    if not last_email:
        await _reply_long(
            update,
            "No brand pitch email has been sent to you yet. You'll receive 1 per day automatically from Agent 3!",
        )
        return
    await _reply_long(update, "LATEST BRAND PITCH EMAIL\n\n" + last_email)


async def handle_text_message(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Always-listening mode: Agent 2 replies to any regular chat message."""
    if not update.effective_message or not update.effective_message.text:
        return
    text = update.effective_message.text.strip()
    if not text:
        return

    client = _ensure_client(update)
    history = db.get_chat_history(client["chat_id"])
    try:
        reply = await asyncio.to_thread(agents.run_agent2_chat_or_script, client, text, history)
        db.append_chat_message(client["chat_id"], "user", text)
        db.append_chat_message(client["chat_id"], "assistant", reply)
        await _reply_long(update, reply)
    except Exception as exc:
        logger.exception("Error replying to message")
        await _reply_long(update, f"Sorry, I hit a temporary error: {exc}")


# ---------------------------------------------------------------------------
# Admin Commands (Phone-Friendly Data Input for Founder)
# ---------------------------------------------------------------------------


def _require_admin(update: Update) -> bool:
    user_id = update.effective_user.id if update.effective_user else None
    return _is_admin(user_id)


def _parse_id_and_payload(text: str) -> tuple[int | None, str]:
    rest = text.partition(" ")[2].strip()
    if "|" not in rest:
        return None, ""
    left, _, right = rest.partition("|")
    left = left.strip()
    if not left.lstrip("-").isdigit():
        return None, ""
    return int(left), right.strip()


def _parse_chat_id_arg(text: str) -> int | None:
    arg = text.partition(" ")[2].strip()
    if not arg or not arg.lstrip("-").isdigit():
        return None
    return int(arg)


async def cmd_clients(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not _require_admin(update):
        await _reply_long(update, "Admin only command.")
        return
    clients = db.get_all_clients(active_only=False)
    if not clients:
        await _reply_long(update, "No clients registered yet. Ask a creator to send /start to your bot.")
        return
    lines = ["REGISTERED CLIENTS:"]
    for c in clients:
        rem = db.count_brands_remaining(c["chat_id"])
        lines.append(
            f"- {c['name'] or 'Creator'} | ID: {c['chat_id']} | "
            f"Niche: {c['niche'] or 'Not set'} | Brands left: {rem}"
        )
    await _reply_long(update, "\n".join(lines))


async def cmd_add_research(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not _require_admin(update):
        await _reply_long(update, "Admin only command.")
        return
    text = update.effective_message.text if update.effective_message else ""
    chat_id, payload = _parse_id_and_payload(text)
    if chat_id is None or not payload:
        await _reply_long(
            update,
            "Usage:\n/add_research <chat_id> | <paste trending topics & competitor notes>",
        )
        return
    if not db.get_client(chat_id):
        await _reply_long(update, f"Client ID {chat_id} not found. Run /clients to check.")
        return
    db.update_client_field(chat_id, sunday_research=payload)
    await _reply_long(
        update,
        f"Saved Sunday research for client {chat_id}. "
        f"It will be used on Sunday (or send /run_sunday {chat_id} to trigger now).",
    )


async def cmd_add_insights(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not _require_admin(update):
        await _reply_long(update, "Admin only command.")
        return
    text = update.effective_message.text if update.effective_message else ""
    chat_id, payload = _parse_id_and_payload(text)
    if chat_id is None or not payload:
        await _reply_long(
            update,
            "Usage:\n/add_insights <chat_id> | <followers, top posts, views, likes, saves>",
        )
        return
    if not db.get_client(chat_id):
        await _reply_long(update, f"Client ID {chat_id} not found. Run /clients to check.")
        return
    db.update_client_field(chat_id, wednesday_insights=payload)
    await _reply_long(
        update,
        f"Saved Wednesday insights for client {chat_id}. "
        f"It will be used on Wednesday (or send /run_wednesday {chat_id} to trigger now).",
    )


async def cmd_add_brands(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not _require_admin(update):
        await _reply_long(update, "Admin only command.")
        return
    raw = update.effective_message.text if update.effective_message else ""
    lines = raw.splitlines()
    if len(lines) <= 1:
        await _reply_long(
            update,
            "Send /add_brands followed by one brand per line:\n\n"
            "/add_brands\n"
            "FitGear, collabs@fitgear.com, fitness, gym wear\n"
            "GlowSkin, pr@glowskin.com, beauty, skincare",
        )
        return

    rows: list[tuple[str, str, str, str]] = []
    for line in lines[1:]:
        parts = [p.strip() for p in line.split(",")]
        if len(parts) < 2:
            continue
        brand_name = parts[0]
        email = parts[1]
        niche = parts[2] if len(parts) > 2 else ""
        notes = ",".join(parts[3:]) if len(parts) > 3 else ""
        rows.append((brand_name, email, niche, notes))

    added, skipped = db.add_brands(rows)
    total = db.count_brands_total()
    await _reply_long(
        update,
        f"Brands processed!\nAdded: {added}\nSkipped (duplicates/invalid): {skipped}\nTotal in database: {total}",
    )


async def cmd_brands_left(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not _require_admin(update):
        await _reply_long(update, "Admin only command.")
        return
    total = db.count_brands_total()
    clients = db.get_all_clients(active_only=False)
    lines = [f"Total brands in database: {total}"]
    for c in clients:
        rem = db.count_brands_remaining(c["chat_id"])
        lines.append(f"- {c['name'] or 'Creator'} ({c['chat_id']}): {rem} unsent")
    await _reply_long(update, "\n".join(lines))


async def _manual_run(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
    label: str,
    runner: Any,
) -> None:
    if not _require_admin(update):
        await _reply_long(update, "Admin only command.")
        return
    chat_id = _parse_chat_id_arg(update.effective_message.text if update.effective_message else "")
    if chat_id is None:
        await _reply_long(update, f"Provide a client chat_id. Run /clients to see IDs.")
        return
    client = db.get_client(chat_id)
    if not client:
        await _reply_long(update, f"Client ID {chat_id} not found.")
        return
    await _reply_long(update, f"Running {label} for {chat_id}...")
    try:
        await runner(context.bot, client)
        await _reply_long(update, f"Done! {label} sent to {chat_id}.")
    except Exception as exc:
        logger.exception("Manual %s failed", label)
        await _reply_long(update, f"Failed: {exc}")


async def cmd_run_sunday(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await _manual_run(update, context, "Agent 1 Sunday Plan", deliver_sunday_plan)


async def cmd_run_daily(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await _manual_run(update, context, "Agent 1 Daily Reminder", deliver_daily_reminder)


async def cmd_run_brand(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await _manual_run(update, context, "Agent 3 Brand Email", deliver_daily_brand_email)


async def cmd_run_wednesday(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await _manual_run(update, context, "Agent 4 Wednesday Coach", deliver_wednesday_coach)


# ---------------------------------------------------------------------------
# Entry Point
# ---------------------------------------------------------------------------


def main() -> None:
    token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    if not token:
        raise RuntimeError(
            "TELEGRAM_BOT_TOKEN is missing. Copy .env.example to .env and fill in your bot token."
        )

    db.init_db()

    # Optional automatic import if you place a real data/brands.csv file
    csv_path = Path("data/brands.csv")
    if csv_path.exists():
        added, skipped = db.import_brands_from_csv(csv_path)
        logger.info("Loaded data/brands.csv -> added=%d skipped=%d", added, skipped)

    app = Application.builder().token(token).build()

    # Creator commands
    app.add_handler(CommandHandler("start", cmd_start))
    app.add_handler(CommandHandler("help", cmd_help))
    app.add_handler(CommandHandler("setup", cmd_setup))
    app.add_handler(CommandHandler("plan", cmd_plan))
    app.add_handler(CommandHandler("today", cmd_today))
    app.add_handler(CommandHandler("script", cmd_script))
    app.add_handler(CommandHandler("brand", cmd_brand))

    # Admin commands
    app.add_handler(CommandHandler("clients", cmd_clients))
    app.add_handler(CommandHandler("add_research", cmd_add_research))
    app.add_handler(CommandHandler("add_insights", cmd_add_insights))
    app.add_handler(CommandHandler("add_brands", cmd_add_brands))
    app.add_handler(CommandHandler("brands_left", cmd_brands_left))
    app.add_handler(CommandHandler("run_sunday", cmd_run_sunday))
    app.add_handler(CommandHandler("run_daily", cmd_run_daily))
    app.add_handler(CommandHandler("run_brand", cmd_run_brand))
    app.add_handler(CommandHandler("run_wednesday", cmd_run_wednesday))

    # Always-listening message handler (Agent 2)
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_text_message))

    # Schedule automated jobs (PTB day index: 0=Sunday, 1=Mon, 2=Tue, 3=Wed, 4=Thu, 5=Fri, 6=Sat)
    tz = _get_timezone()
    sunday_hour = _get_hour("SUNDAY_PLAN_HOUR", 9)
    daily_hour = _get_hour("DAILY_REMINDER_HOUR", 9)
    brand_hour = _get_hour("DAILY_BRAND_HOUR", 10)
    coach_hour = _get_hour("WEDNESDAY_COACH_HOUR", 11)

    jq = app.job_queue
    if jq is not None:
        jq.run_daily(
            job_sunday_plan,
            time=dt.time(hour=sunday_hour, minute=0, tzinfo=tz),
            days=(0,),
            name="agent1_sunday_plan",
        )
        jq.run_daily(
            job_daily_reminder,
            time=dt.time(hour=daily_hour, minute=0, tzinfo=tz),
            name="agent1_daily_reminder",
        )
        jq.run_daily(
            job_daily_brand,
            time=dt.time(hour=brand_hour, minute=0, tzinfo=tz),
            name="agent3_daily_brand",
        )
        jq.run_daily(
            job_wednesday_coach,
            time=dt.time(hour=coach_hour, minute=0, tzinfo=tz),
            days=(3,),
            name="agent4_wednesday_coach",
        )
        logger.info(
            "Scheduler active (%s): Sunday=%02d:00, Daily=%02d:00, Brand=%02d:00, Wednesday=%02d:00",
            tz,
            sunday_hour,
            daily_hour,
            brand_hour,
            coach_hour,
        )
    else:
        logger.warning(
            "JobQueue unavailable! Install python-telegram-bot[job-queue] to enable schedules."
        )

    logger.info("Creator AI Telegram Bot is running...")
    app.run_polling(allowed_updates=Update.ALL_TYPES)


if __name__ == "__main__":
    main()
