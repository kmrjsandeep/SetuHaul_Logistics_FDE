# Deploying on Vercel

The service runs as one Python function (FastAPI) on Vercel in the Mumbai region, with Neon Postgres and Upstash Redis added through the Vercel Marketplace.

## Environment variables

| Variable | Set by | Purpose |
| --- | --- | --- |
| `DATABASE_URL`, `DATABASE_URL_UNPOOLED` | Neon integration | Postgres (pooled for requests, direct for migrations) |
| `REDIS_URL` or `KV_URL` | Upstash integration | Redis for rate limits and the sweep lock |
| `SETUHAUL_API_TOKENS` | you | JSON map of bearer token → driver or facility coordinator identity |
| `CRON_SECRET` | you | Vercel Cron sends it as `Authorization: Bearer …` to `/v1/internal/sweep` |
| `BOOTSTRAP_TOKEN` | you | Protects the one-time `/v1/internal/bootstrap` call |
| `SETUHAUL_DRIVER_MESSAGES_PER_MINUTE` | optional | Rate limit (default 20) |
| `LANGSMITH_API_KEY`, `LANGSMITH_PROJECT` | optional | LangSmith tracing of model calls and eval runs; masked text only; off unless the key is set |
| `SETUHAUL_LLM` (`gemini` or `anthropic`), `SETUHAUL_LLM_MODEL`, `GEMINI_API_KEY` or `ANTHROPIC_API_KEY` | optional | Hosted language model for reading messages; off unless all three are set. Sends masked text only |

Secrets live only in Vercel's environment settings, never in the repository.

## First deploy

1. Deploy (push to the connected GitHub repository or deploy from the dashboard).
2. Create the schema and load the snapshot once (safe to repeat):
   `curl -X POST -H "Authorization: Bearer $BOOTSTRAP_TOKEN" https://<host>/v1/internal/bootstrap`
3. Check `https://<host>/v1/health/deep` shows `database: ok`, `backend: postgres`, `redis: ok`.

## Expiry on serverless

Vercel functions run no background loops. Expiry still happens on time where it matters: every booking transaction first expires overdue holds and pending requests, driver messages trigger a full sweep (with notices) at most every 15 seconds across all instances, and Vercel Cron calls the sweep daily (the Hobby plan allows daily crons; a paid plan can run it every minute).

## Clock

The demonstration clock is fixed at 4 August 2026 16:30 India time to match the supplied snapshot. A live deployment needs the real clock and live data.
