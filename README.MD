# Research Briefer v5

Sourced, fact-checked briefings from the web and your own documents. Works with free Groq + Tavily keys, a free Google (Gemini) key, or a Claude key.

## Files
| File | What it does |
|---|---|
| app.py | The web app (Streamlit) |
| research_briefer.py | The agent: plan, research, write, fact-check. Also works from the command line |
| llm.py | Talks to Groq (+ Tavily search), Gemini or Claude. Picks the one whose key you set |
| storage.py | Database: accounts, saved briefings, share links, watchlist, usage limits, cache, run log |
| documents.py | Reads PDF, DOCX, TXT, MD, CSV uploads |
| digest.py | Weekly watchlist digests, with optional email |
| eval.py, eval_cases.json | 35 test cases and a scoring tool |

## Run it (Windows PowerShell, one command at a time)
Run every command in the same terminal. The key is forgotten when the terminal closes.

    python -m venv .venv
    .venv\Scripts\Activate.ps1
    pip install -r requirements.txt
    $env:GEMINI_API_KEY="your-google-key"
    streamlit run app.py

To use Groq instead (free keys from console.groq.com and tavily.com):

    $env:GROQ_API_KEY="your-groq-key"
    $env:TAVILY_API_KEY="your-tavily-key"
    $env:LLM_PROVIDER="groq"

Groq writes the answers; Tavily does the web search and supplies the source links. If several keys are set, the order is Claude, then Groq, then Gemini. Set LLM_PROVIDER to choose one for sure.

## Settings (environment variables, all optional)
| Name | Purpose |
|---|---|
| GEMINI_API_KEY (or GOOGLE_API_KEY) | Google key. GOOGLE_API_KEY wins if both are set |
| GROQ_API_KEY, TAVILY_API_KEY | Free Groq key (answers) and free Tavily key (web search). Groq needs both |
| GROQ_MODEL | Default openai/gpt-oss-120b. On a daily limit the app switches to openai/gpt-oss-20b |
| GROQ_TOKEN_BUDGET | Tokens allowed in one Groq request (default 7000; the free plan allows 8000 per minute) |
| ANTHROPIC_API_KEY | Claude key (needs credits) |
| LLM_PROVIDER | groq, gemini or anthropic, to choose when several keys exist |
| GEMINI_MODEL | Default gemini-2.5-flash. If Google retires it, the app tries gemini-2.5-flash-lite, gemini-3.5-flash-lite, gemini-3.8-flash. Set this to pin one model |
| ANTHROPIC_MODEL | Default claude-sonnet-5-5 |
| LLM_PARALLEL | Research questions run at once (Claude 5, Gemini 2) |
| ADMIN_USERS | Comma-separated usernames who see the usage panel |
| APP_BASE_URL | Your app's address, used in share links and email footers |
| BRIEFER_DB | Path of the database file (default: briefer.db next to the code) |
| PRICE_INPUT_PER_MTOK, PRICE_OUTPUT_PER_MTOK | Token prices in USD per million tokens, to show cost estimates |
| SMTP_HOST, SMTP_PORT, SMTP_USER, SMTP_PASSWORD, MAIL_FROM | Email for digests |

## Check your key and model first
    python llm.py
It tests a plain answer and a web search, and names the problem if one fails. Run it before the app.

## Test from the command line (shows the full error if something is wrong)
    python research_briefer.py "what is java" --depth "Quick (5 bullets)" --no-factcheck

## Weekly digests
    python digest.py --dry-run     # see what would run
    python digest.py               # run what is due (each topic at most every 7 days)
Schedule it daily with Windows Task Scheduler (or cron on a server). It must run on the same machine as the app, because both use the same database file.

## Evaluation
    python eval.py --label baseline --limit 5      # start small
    python eval.py --label v2 --judge              # add an AI judge
    python eval.py --compare baseline v2
Results are saved in eval_runs/.

## Visitors can use their own Google key
The sidebar has a "Use your own Google key" box. A visitor who pastes a free key from aistudio.google.com/apikey uses their own Google quota, with no app limits. The key lives only in that browser session: it is never saved or logged. Guests without a key get a few briefings on your key (GUEST_SESSION_LIMIT and GUEST_POOL_DAILY at the top of app.py). If the server has no key at all, the app asks every visitor for theirs.

## Groq free plan: what to expect
- Free limits are small: about 8,000 tokens per minute and 200,000 tokens per day per model, and Tavily's free plan is about 1,000 searches a month (check each dashboard; limits change).
- That is roughly 5 to 15 briefings a day. Use Quick or Standard depth. Deep dive and the fact-check use the most.
- Long prompts are trimmed to fit the per-minute limit, so Deep dive briefings can use fewer of the gathered notes.
- The app runs one research question at a time on Groq, so a briefing takes longer than on Gemini.
- Source links come from Tavily's results, so they are real pages. The model only chooses which numbered result supports each sentence.
- Groq's own free-plan prompts may be handled under Groq's terms; do not upload private documents.

## Good to know
- If Google's free daily limit for one model is used up, the app tries the next model automatically. The free limit is small (about 20 requests per model per day), so use Quick depth and turn fact-check off while testing.
- Google's free tier may use your prompts to improve Google's products. Do not upload private documents with a free key.
- Google changes and retires models often. Free Google Search grounding was listed only for Gemini 2.5 Flash and Flash-Lite when I checked; newer models may need billing for search. If `python llm.py` fails on search, that is the likely reason.
- Google's free search quota is limited (about 500 grounded requests per day on Gemini 2.5 Flash, at the time of writing) and limits can change.
- The database is a file. On hosts with a temporary disk (such as Streamlit Community Cloud) accounts and history are wiped on restart.
- Add email verification before enabling digest emails publicly.

## Put it online (Streamlit Community Cloud, free)
1. Create a `.gitignore` containing: `.venv/`, `briefer.db`, `eval_runs/`, `__pycache__/`, `.env`, `run.ps1`
2. Push the folder to a public GitHub repository.
3. At share.streamlit.io choose Create app, pick the repository, branch main, file `app.py`.
4. In Advanced settings, Secrets, add: `GEMINI_API_KEY = "your-google-key"`
5. After it deploys, add `APP_BASE_URL = "https://your-app.streamlit.app"` in Secrets.
Never upload your key to GitHub. Visitors share your free quota.