# 🔎 Research Briefer

**Get a sourced, fact-checked briefing on any topic in about a minute.** Every claim carries a numbered citation that links to a real web page, and a second pass re-checks the key claims.

> **Live demo:** https://research-briefer.streamlit.app/
> **Screenshot:** _add a screenshot of a finished briefing here (`docs/screenshot.png`)_

Runs on free keys: **Groq** (writes the answers) + **Tavily** (searches the web). Google Gemini and Claude also work.


## What it does

- **Cited briefings.** Each `[n]` points to a numbered source. Citations that do not match a real source are shown as `[?]`, never hidden.
- **Fact-check pass.** The key claims are searched again and marked ✅ Verified, ⚠️ Weak or ❌ Unsupported.
- **Source labels.** Each source is typed (government, academic, news, reference, blog and so on) so you can judge quality at a glance.
- **Compare mode.** Two topics side by side, with a comparison table.
- **Your own documents.** Upload a PDF, DOCX, TXT, MD or CSV (up to 5 MB) and ask questions about it, alone or together with web research.
- **Controls.** Depth (Quick, Standard, Deep dive), audience (General reader, Complete beginner, Expert), recency (Any time, 7 days, 30 days, 12 months).
- **14 output languages**, read-aloud in the browser, and Word (.docx) export.
- **Follow-up questions** about the briefing, answered in a chat.
- **Accounts and history.** Sign up, save briefings, make share links, and watch up to 3 topics for a weekly digest (optional email).
- **Built-in limits.** Per-guest, per-user and global daily limits, a 6-hour research cache, and a usage and cost panel for admins.
- **Evaluation tool.** 35 test cases that score citation validity, citation coverage, source quality and fact-check rate, so changes can be measured.

## How it works

Topic ─► Plan (2–5 research questions)
      ─► Research each question (web search → numbered sources)
      ─► Write the briefing from the notes only
      ─► Validate citations ([n] must match a real source, else [?])
      ─► Fact-check the key claims with fresh searches
      ─► Briefing + Sources + fact-check table

The source links always come from the search results, never from the model's memory. With Groq, Tavily returns the pages and Groq only chooses which numbered result supports each sentence.

## Quick start (Windows PowerShell)

Run each command on its own, in the same terminal.

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

Get two free keys: [Groq](https://console.groq.com) (API Keys → Create) and [Tavily](https://tavily.com) (dashboard). Then:

```powershell
$env:GROQ_API_KEY="your-groq-key"
$env:TAVILY_API_KEY="your-tavily-key"
$env:LLM_PROVIDER="groq"
python llm.py
streamlit run app.py
```

`python llm.py` is a quick self-check. It prints `Provider: Groq`, then "works" for a plain answer and for a web search, then "All good."

On macOS or Linux, use `source .venv/bin/activate` and `export NAME="value"` instead.

Environment variables last only for the terminal where you set them.

## Choosing an AI provider

| Provider | Keys needed | Notes |
|---|---|---|
| **Groq + Tavily** | `GROQ_API_KEY`, `TAVILY_API_KEY` | Free. Small limits (see below). One research question at a time. |
| **Gemini** | `GEMINI_API_KEY` (or `GOOGLE_API_KEY`) | Free tier is very small (about 20 requests per model per day). Search is built in. |
| **Claude** | `ANTHROPIC_API_KEY` | Needs credits. Fastest, with built-in search and citations. |

If several keys are set, the order is Claude, then Groq, then Gemini. Set `LLM_PROVIDER` to `groq`, `gemini` or `anthropic` to choose one for sure.

## Settings (environment variables, all optional)

| Name | Purpose |
|---|---|
| `LLM_PROVIDER` | `groq`, `gemini` or `anthropic` |
| `GROQ_API_KEY`, `TAVILY_API_KEY` | Groq key (answers) and Tavily key (web search). Groq needs both |
| `GROQ_MODEL` | Default `openai/gpt-oss-120b`. On a daily limit the app switches to `openai/gpt-oss-20b` unless you set this |
| `GROQ_TOKEN_BUDGET` | Tokens in one Groq request (default 7000; the free plan allows 8000 per minute) |
| `GEMINI_API_KEY`, `GOOGLE_API_KEY` | Google key. `GOOGLE_API_KEY` wins if both are set |
| `GEMINI_MODEL` | Default `gemini-2.5-flash`. If retired, the app tries `gemini-2.5-flash-lite`, `gemini-3.5-flash-lite`, then `gemini-3.8-flash`. Setting this pins one model |
| `ANTHROPIC_API_KEY`, `ANTHROPIC_MODEL` | Claude key; model default `claude-sonnet-5-5` |
| `LLM_PARALLEL` | Research questions run at once (defaults: Claude 5, Gemini 2, Groq 1) |
| `ADMIN_USERS` | Comma-separated usernames who see the usage panel |
| `APP_BASE_URL` | Your app's address, used in share links and email footers |
| `BRIEFER_DB` | Path of the database file (default `briefer.db` next to the code) |
| `PRICE_INPUT_PER_MTOK`, `PRICE_OUTPUT_PER_MTOK` | Token prices in USD per million tokens, to show cost estimates |
| `SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASSWORD`, `MAIL_FROM` | Email for weekly digests |

## Free-plan limits: what to expect

Free limits change, so check each dashboard.

- **Groq free plan:** about 8,000 tokens per minute and 200,000 tokens per day per model, according to third-party summaries.
- **Tavily free plan:** about 1,000 searches a month.
- **In practice:** roughly 5 to 15 briefings a day. Use Quick or Standard depth. Deep dive and fact-check use the most.
- **Long prompts are trimmed** to fit the per-minute limit, so a Deep dive can use fewer of the gathered notes.
- **App limits (defaults):** 4 usage units per guest session, 40 per day for all guests together, 40 per signed-in user per day, 400 per day for the whole app. A briefing costs 1, 2 or 3 units by depth, plus 1 for fact-check. Edit them at the top of `app.py` and in `storage.py`.
- **Visitors can use their own Google key** in the sidebar box. It is used only for that browser session and is never saved or logged, and then the app's limits do not apply to them.

## Deploy it free (Streamlit Community Cloud)

1. Push this folder to a public GitHub repository. Make sure `.gitignore` contains `.venv/`, `briefer.db`, `eval_runs/`, `__pycache__/`, `.env`.
2. On [share.streamlit.io](https://share.streamlit.io): **Create app** → pick the repository, branch `main`, file `app.py`.
3. In **Advanced settings → Secrets**, add:
   ```toml
   GROQ_API_KEY = "your-groq-key"
   TAVILY_API_KEY = "your-tavily-key"
   LLM_PROVIDER = "groq"
   ```
4. After it deploys, add your address to the secrets: `APP_BASE_URL = "https://your-app.streamlit.app"`.

**Never commit a key.** If one leaks, delete it on the provider's site and create a new one.

## Other commands

```powershell
# Try one briefing without the web page (shows the full error if something is wrong)
python research_briefer.py "what is java" --depth "Quick (5 bullets)" --no-factcheck

# Weekly digests (schedule daily with Windows Task Scheduler or cron)
python digest.py --dry-run     # see what would run
python digest.py               # run what is due (each topic at most every 7 days)
python digest.py --force       # run every active watch now

# Evaluation: 35 cases, results saved in eval_runs/
python eval.py --label baseline --limit 5
python eval.py --label v2 --judge
python eval.py --compare baseline v2
```

The digest must run on the same machine as the app, because both use the same database file.

## Project files

| File | What it does |
|---|---|
| `app.py` | The web app (Streamlit): form, results, accounts, history, sharing, admin panel |
| `research_briefer.py` | The agent: plan, research, write, validate citations, fact-check. Also a command-line tool |
| `llm.py` | One interface to Groq (+ Tavily), Gemini and Claude, with retries, model fallback and friendly errors |
| `storage.py` | SQLite: accounts (scrypt-hashed passwords), saved briefings, share links, watchlist, usage limits, cache, run log |
| `documents.py` | Reads PDF, DOCX, TXT, MD and CSV uploads |
| `digest.py` | Weekly watchlist digests with optional email |
| `eval.py`, `eval_cases.json` | Evaluation tool and 35 test cases |
| `requirements.txt` | Python packages |

**Stack:** Python, Streamlit, SQLite, `requests`, `pypdf`, `python-docx`, plus the Groq, Tavily, Google GenAI and Anthropic APIs.

## Known limits and privacy

- **Privacy:** free API tiers may use prompts to improve the provider's products. Do not upload private documents with a free key.
- **Not a guarantee:** the fact-check is a second opinion from the same kind of model. Open the sources for anything important.
- **Temporary storage:** on hosts with a temporary disk (such as Streamlit Community Cloud) accounts and history are wiped when the app restarts. Use a permanent database for real use.
- **Email:** there is no email verification yet. Add it before enabling digest emails publicly.
- **Scanned PDFs** (pages stored as images) are not supported.
- **Model changes:** providers retire models. If a model stops working, run `python llm.py` and set `GROQ_MODEL` or `GEMINI_MODEL`.

## Roadmap

- Email verification for accounts and digests
- A permanent hosted database
- Visitors paste their own Groq and Tavily keys
- Automated tests that run on every push

## License

MIT. Add a `LICENSE` file to the repository (GitHub: Add file → Create new file → name it `LICENSE` → Choose a license template → MIT).
