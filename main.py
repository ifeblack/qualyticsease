"""
ease Telegram bot — Phase 1 entry point.
Long-polling by default; set WEBHOOK_URL to use webhook on Railway.
"""
import logging
import os

from telegram import Update
from telegram.ext import Application, CommandHandler, ContextTypes, MessageHandler, filters

from config import TELEGRAM_BOT_TOKEN

logging.basicConfig(
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    level=logging.INFO,
)
logger = logging.getLogger(__name__)


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Handle /start — begin or resume onboarding."""
    try:
        from db import get_or_create_user, get_profile
        from onboarding import get_onboarding_status
        user = get_or_create_user(update.effective_user.id)
        profile = get_profile(user["id"])
        completed, step, msg = get_onboarding_status(profile, user)
        name = update.effective_user.first_name or "there"
        if completed:
            await update.message.reply_text(f"Hi {name}. {msg}")
        else:
            await update.message.reply_text(
                f"Hi {name}. I'm ease — your life, adjusted.\n\n"
                f"Resuming setup (step {step}/14).\n\n{msg}\n\nReply here to continue."
            )
    except Exception as e:
        logger.warning("Onboarding /start: %s", e)
        name = update.effective_user.first_name or "there"
        await update.message.reply_text(
            f"Hi {name}. I'm ease. Send /help for commands. (Setup will continue once the database is connected.)"
        )


async def help_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Handle /help — list commands."""
    await update.message.reply_text(
        "Commands:\n"
        "/start — Start or resume setup\n"
        "/help — This message\n"
        "/pause — Pause ease for a day, week, or until you return\n"
        "/skip — Intentionally sleeping in (adjusts today's plan)\n"
        "/done — Mark a task done\n"
        "/add — Add a task (e.g. /add Call bank by Friday)\n"
        "/tasks — List today's tasks\n"
        "/commute — Traffic now or ETA home (use /commute home if leaving)\n"
        "/reschedule — Recalculate the rest of your day\n"
        "/finance — Budget and pay-yourself-first summary\n"
        "/export — Export your data\n"
        "/pause — Pause for a day, week, or indefinitely\n"
        "/delete_my_data — Permanently delete all your data"
    )


async def pause_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Pause ease: /pause [day|week|forever] — no non-alarm messages until then."""
    try:
        from datetime import datetime, timedelta, timezone
        from db import get_or_create_user, update_user
        user = get_or_create_user(update.effective_user.id)
        arg = (context.args or ["day"])[0].strip().lower()
        now = datetime.now(timezone.utc)
        if arg in ("forever", "indefinite", "off"):
            pause_until = now + timedelta(days=3650)  # ~10 years
            msg = "ease is paused indefinitely. Send /start when you want to resume."
        elif arg == "week":
            pause_until = now + timedelta(days=7)
            msg = "ease is paused for a week. Alarms will still fire; other messages won't."
        else:
            pause_until = now + timedelta(days=1)
            msg = "ease is paused for today. Alarms will still fire; other messages won't."
        update_user(user["id"], {"pause_until": pause_until.isoformat()})
        await update.message.reply_text(msg)
    except Exception as e:
        logger.exception("Pause: %s", e)
        await update.message.reply_text("Could not set pause.")


async def delete_my_data_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Permanently delete all user data from Supabase. No soft deletes."""
    try:
        from db import get_or_create_user, get_supabase
        user = get_or_create_user(update.effective_user.id)
        sb = get_supabase()
        uid = user["id"]
        for table in ("message_counts", "goals_tracking", "day_plans", "alarm_state", "bills", "tasks", "finance", "profiles", "users"):
            try:
                if table == "users":
                    sb.table(table).delete().eq("id", uid).execute()
                else:
                    sb.table(table).delete().eq("user_id", uid).execute()
            except Exception:
                pass
        await update.message.reply_text("Your data has been deleted. Sorry to see you go.")
    except Exception as e:
        logger.exception("Delete data: %s", e)
        await update.message.reply_text("Could not delete. Contact support.")


async def export_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Export all user data (profile, tasks, day_plans, finance) as readable text."""
    try:
        from db import get_or_create_user, get_profile, get_finance, get_supabase
        from datetime import date, timedelta
        user = get_or_create_user(update.effective_user.id)
        profile = get_profile(user["id"])
        fin = get_finance(user["id"])
        sb = get_supabase()
        tasks = sb.table("tasks").select("*").eq("user_id", user["id"]).execute()
        plans = sb.table("day_plans").select("*").eq("user_id", user["id"]).gte("date", (date.today() - timedelta(days=30)).isoformat()).execute()
        lines = ["# ease data export", "", "## Profile", str(profile or {}), "", "## Finance", str(fin or {}), "", "## Tasks", str(tasks.data or []), "", "## Recent day plans", str(plans.data or [])]
        text = "\n".join(lines)
        if len(text) > 4000:
            text = text[:3900] + "\n\n... (truncated)"
        await update.message.reply_text(text)
    except Exception as e:
        logger.exception("Export: %s", e)
        await update.message.reply_text("Could not export.")


async def skip_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Alarm skip: intentionally sleeping in; ack alarm and reschedule day from later start."""
    try:
        from datetime import date
        from db import get_or_create_user, get_profile, set_alarm_acknowledged
        from schedule_engine import recalculate_plan, chunk_for_telegram
        from policy import record_unsolicited_sent
        user = get_or_create_user(update.effective_user.id)
        set_alarm_acknowledged(user["id"])  # so we don't send backup SMS
        profile = get_profile(user["id"])
        today = date.today().isoformat()
        explanation, plan_json = recalculate_plan(user["id"], profile, today, "User is sleeping in; adjust plan from a later start.", None)
        from db import upsert_day_plan
        upsert_day_plan(user["id"], today, plan_json)
        for chunk in chunk_for_telegram(explanation):
            await update.message.reply_text(chunk)
        record_unsolicited_sent(update.effective_user.id)
    except Exception as e:
        logger.exception("Skip: %s", e)
        await update.message.reply_text("Snooze logged. Rest well.")


async def add_task_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Add a task: /add Call bank by Friday"""
    try:
        from datetime import date
        from db import get_or_create_user, get_profile
        from tasks import create_task, parse_task_from_message
        user = get_or_create_user(update.effective_user.id)
        profile = get_profile(user["id"])
        text = " ".join(context.args).strip() if context.args else (update.message.text or "").replace("/add", "").strip()
        if not text:
            await update.message.reply_text("Usage: /add <task> (e.g. /add Call bank by Friday)")
            return
        parsed = parse_task_from_message(text, profile)
        task = create_task(user["id"], parsed["title"], parsed["priority"], parsed.get("due_date"))
        due = f" (due {task.get('due_date')})" if task.get("due_date") else ""
        await update.message.reply_text(f"Added: {task['title']}{due}")
    except Exception as e:
        logger.exception("Add task: %s", e)
        await update.message.reply_text("Could not add task. Try again.")


async def tasks_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """List today's tasks."""
    try:
        from datetime import date
        from db import get_or_create_user, list_tasks
        user = get_or_create_user(update.effective_user.id)
        today = date.today().isoformat()
        tasks = list_tasks(user["id"], today)
        if not tasks:
            await update.message.reply_text("No tasks for today. Use /add to add one.")
            return
        lines = [f"{i+1}. {t['title']} ({t.get('priority', '')})" for i, t in enumerate(tasks)]
        await update.message.reply_text("Today:\n" + "\n".join(lines))
    except Exception as e:
        logger.exception("Tasks: %s", e)
        await update.message.reply_text("Could not load tasks.")


async def done_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Mark task done: /done or /done 2"""
    try:
        from datetime import date
        from db import get_or_create_user, list_tasks, mark_task_done
        user = get_or_create_user(update.effective_user.id)
        today = date.today().isoformat()
        tasks = list_tasks(user["id"], today)
        if not tasks:
            await update.message.reply_text("No tasks for today.")
            return
        args = (context.args or [])
        if not args:
            # Mark first as done
            idx = 0
        else:
            try:
                idx = int(args[0]) - 1
                if idx < 0 or idx >= len(tasks):
                    idx = 0
            except ValueError:
                idx = 0
        task = tasks[idx]
        mark_task_done(task["id"], user["id"])
        await update.message.reply_text(f"Done: {task['title']}")
    except Exception as e:
        logger.exception("Done: %s", e)
        await update.message.reply_text("Could not mark done.")


async def finance_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Show finance summary: budget split, emergency fund, pay-yourself-first hint."""
    try:
        from db import get_or_create_user, get_finance
        from finance import get_pay_yourself_first_message
        user = get_or_create_user(update.effective_user.id)
        fin = get_finance(user["id"])
        if not fin or not fin.get("monthly_salary_ngn"):
            await update.message.reply_text("Set your salary in /start to see your finance summary.")
            return
        msg = get_pay_yourself_first_message(user["id"])
        await update.message.reply_text(msg)
    except Exception as e:
        logger.exception("Finance: %s", e)
        await update.message.reply_text("Could not load finance.")


async def commute_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Current commute: leave-now alert (home->work) or ETA home if user says they're leaving."""
    try:
        from db import get_or_create_user, get_profile
        from commute import leave_now_alert, eta_home
        from policy import record_unsolicited_sent
        user = get_or_create_user(update.effective_user.id)
        profile = get_profile(user["id"])
        if not profile or not profile.get("home_address") or not profile.get("work_address"):
            await update.message.reply_text("Add home and work addresses in /start to get commute alerts.")
            return
        # If args contain "home" or "leaving", give ETA to home; else leave-now to work
        args = (context.args or [])
        if args and ("home" in " ".join(args).lower() or "leaving" in " ".join(args).lower()):
            msg, _ = eta_home(profile["work_address"], profile["home_address"])
        else:
            alert = leave_now_alert(profile["home_address"], profile["work_address"])
            msg = alert["message"]
        await update.message.reply_text(msg)
        record_unsolicited_sent(update.effective_user.id)
    except Exception as e:
        logger.exception("Commute: %s", e)
        await update.message.reply_text("Could not get traffic. Try again.")


async def reschedule_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Recalculate the rest of the day and send confirmation."""
    try:
        from datetime import date
        from db import get_or_create_user, get_profile, get_day_plan
        from schedule_engine import recalculate_plan, chunk_for_telegram
        from policy import can_send_unsolicited, record_unsolicited_sent
        user = get_or_create_user(update.effective_user.id)
        profile = get_profile(user["id"])
        if not profile or not user.get("onboarding_completed_at"):
            await update.message.reply_text("Finish setup with /start first.")
            return
        reason = " ".join(context.args).strip() if context.args else "User requested reschedule"
        today = date.today().isoformat()
        current = get_day_plan(user["id"], today)
        explanation, plan_json = recalculate_plan(user["id"], profile, today, reason, current)
        from db import upsert_day_plan
        upsert_day_plan(user["id"], today, plan_json, deviations=current.get("deviations") if current else None)
        for chunk in chunk_for_telegram(explanation):
            await update.message.reply_text(chunk)
        record_unsolicited_sent(update.effective_user.id)
    except Exception as e:
        logger.exception("Reschedule: %s", e)
        await update.message.reply_text("Could not reschedule. Try again later.")


async def handle_message(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Route: onboarding in progress -> step handler; else -> conversation (later)."""
    try:
        from db import get_or_create_user, get_profile
        from onboarding import (
            FINAL_STEP,
            complete_onboarding,
            get_onboarding_status,
            get_step_prompt,
            parse_step_response,
            save_step,
        )
        user = get_or_create_user(update.effective_user.id)
        profile = get_profile(user["id"])
        completed, step, _ = get_onboarding_status(profile, user)
        if completed:
            # Alarm ack: if we sent wake today and they haven't ack'd, this reply counts as ack -> send morning briefing
            from datetime import date
            from db import get_alarm_state, set_alarm_acknowledged
            from schedule_engine import get_morning_briefing_for_user
            from policy import can_send_unsolicited, record_unsolicited_sent
            state = get_alarm_state(user["id"])
            today = date.today().isoformat()
            if state and state.get("last_wake_sent_at") and str(state.get("last_wake_sent_at", ""))[:10] == today and not state.get("acknowledged_at"):
                set_alarm_acknowledged(user["id"])
                from db import upsert_goals_tracking
                upsert_goals_tracking(user["id"], today, "wake", True)
                allowed, _ = can_send_unsolicited(update.effective_user.id)
                if allowed:
                    for chunk in get_morning_briefing_for_user(update.effective_user.id):
                        await update.message.reply_text(chunk)
                        record_unsolicited_sent(update.effective_user.id)
                else:
                    await update.message.reply_text("You're up. Your plan for today is ready — check back after quiet hours or use /reschedule.")
                return
            # ETA home: "leaving now" / "heading home"
            text_lower = (update.message.text or "").strip().lower()
            if any(x in text_lower for x in ("leaving now", "heading home", "going home", "on my way home")):
                from datetime import datetime, timezone
                from zoneinfo import ZoneInfo
                from db import get_profile
                from commute import eta_home
                from cook_swap import get_15min_alternative
                from policy import record_unsolicited_sent
                profile = get_profile(user["id"])
                if profile and profile.get("work_address") and profile.get("home_address"):
                    msg, duration_min = eta_home(profile["work_address"], profile["home_address"])
                    now = datetime.now(ZoneInfo("Africa/Lagos"))
                    from datetime import timedelta
                    arrival = now + timedelta(minutes=duration_min)
                    if arrival.hour >= 20 or (arrival.hour == 19 and arrival.minute >= 45):
                        msg += "\n\nYou'll be home after 8pm. Quick dinner idea:\n" + get_15min_alternative(user["id"])
                    await update.message.reply_text(msg)
                    record_unsolicited_sent(update.effective_user.id)
                    return
            # Plain-language task: if message looks like a task, add it
            text = (update.message.text or "").strip()
            if len(text) > 4 and not text.startswith("/"):
                try:
                    from tasks import create_task, parse_task_from_message
                    profile = get_profile(user["id"])
                    parsed = parse_task_from_message(text, profile)
                    if parsed.get("title"):
                        task = create_task(user["id"], parsed["title"], parsed.get("priority", "neither"), parsed.get("due_date"))
                        await update.message.reply_text(f"Added: {task['title']}")
                        return
                except Exception:
                    pass
            await update.message.reply_text("Got it. Use /tasks, /add, or /reschedule when you're ready.")
            return
        text = (update.message.text or "").strip()
        data, err = parse_step_response(step, text)
        if err:
            await update.message.reply_text(err)
            return
        save_step(user["id"], step, data)
        if step == FINAL_STEP:
            complete_onboarding(user["id"])
            await update.message.reply_text(
                "You're all set. ease will send your morning briefing at your wake time and an evening wrap-up at 8pm. Send /help anytime."
            )
        else:
            next_step = step + 1
            prompt = get_step_prompt(next_step)
            await update.message.reply_text(f"Saved. Next ({next_step}/14):\n\n{prompt}")
    except Exception as e:
        logger.exception("Onboarding message: %s", e)
        await update.message.reply_text("Something went wrong. Try /start to resume setup.")


def main() -> None:
    if not TELEGRAM_BOT_TOKEN:
        logger.error("TELEGRAM_BOT_TOKEN not set. Add it to .env or environment.")
        raise SystemExit(1)

    app = Application.builder().token(TELEGRAM_BOT_TOKEN).build()
    try:
        from scheduler import start_scheduler
        start_scheduler()
    except Exception as e:
        logger.warning("Scheduler not started: %s", e)

    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("help", help_cmd))
    app.add_handler(CommandHandler("pause", pause_cmd))
    app.add_handler(CommandHandler("export", export_cmd))
    app.add_handler(CommandHandler("delete_my_data", delete_my_data_cmd))
    app.add_handler(CommandHandler("skip", skip_cmd))
    app.add_handler(CommandHandler("commute", commute_cmd))
    app.add_handler(CommandHandler("finance", finance_cmd))
    app.add_handler(CommandHandler("add", add_task_cmd))
    app.add_handler(CommandHandler("tasks", tasks_cmd))
    app.add_handler(CommandHandler("done", done_cmd))
    app.add_handler(CommandHandler("reschedule", reschedule_cmd))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_message))

    use_webhook = os.environ.get("WEBHOOK_URL")
    if use_webhook:
        # Production: run with webhook (set PORT for Railway)
        port = int(os.environ.get("PORT", 8080))
        app.run_webhook(listen="0.0.0.0", port=port, url_path="webhook", webhook_url=f"{use_webhook}/webhook")
    else:
        app.run_polling(allowed_updates=Update.ALL_TYPES)


if __name__ == "__main__":
    main()
