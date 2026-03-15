# ease Telegram bot (Phase 1)

Run the bot locally (long-polling):

```bash
cd bot
pip install -r requirements.txt
cp .env.example .env
# Edit .env with TELEGRAM_BOT_TOKEN, and optionally Supabase/Anthropic/Twilio/Maps keys.
python main.py
```

## Supabase setup

1. Create a project at [supabase.com](https://supabase.com).
2. In SQL Editor, run the contents of `supabase/schema.sql`.
3. Copy Project URL and service_role key into `.env` as `SUPABASE_URL` and `SUPABASE_SERVICE_KEY`.

## Railway (24/7 deploy)

1. New project → Deploy from GitHub (select this repo).
2. Root directory: set to `bot` (or run from repo root and set start command to `cd bot && python main.py`).
3. Add all env vars from `.env.example` in Railway dashboard (Variables).
4. Procfile: `worker: python main.py` — Railway runs this as a worker (long-polling). No HTTP port required.
5. Logs: Railway shows stdout/stderr; bot logs to INFO. For monitoring, check Railway metrics and logs for errors.

If you prefer webhook (single HTTP service): set `WEBHOOK_URL` to your public URL and expose an HTTP server; the code supports both polling and webhook.

## Schema

See `supabase/schema.sql` for tables: users, profiles, tasks, day_plans, alarm_state, finance, bills, goals_tracking, message_counts.
