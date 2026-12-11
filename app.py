"""Web page for the Research Briefer agent (Streamlit), v4.

Accounts, saved briefings, share links, weekly watchlist, document upload,
14 languages, read-aloud, per-user limits, cost/time display and admin stats.
"""

import io
import json
import os
import re
import time

import streamlit as st
import streamlit.components.v1 as components
from docx import Document

import documents
import llm
import storage
from research_briefer import (
    AUDIENCES,
    DEPTHS,
    LANGUAGES,
    RECENCY,
    Meter,
    cache_key,
    checks_markdown,
    checks_summary,
    followup_system,
    pipeline,
    speech_lang,
    stream_chat,
    title_of,
)

MAX_TOPIC_CHARS = 200
MAX_FOLLOWUP_CHARS = 500
# Limits are in "units" (a Quick briefing = 1, Standard = 2, Deep dive = 3, +1 for fact-check, 1 per follow-up).
USER_DAILY_LIMIT = storage.USER_DAILY_LIMIT        # per signed-in account per day
GLOBAL_DAILY_LIMIT = storage.GLOBAL_DAILY_LIMIT    # everyone per day (protects your credits)
GUEST_SESSION_LIMIT = 4      # per guest browser session (visitors can paste their own key for more)
GUEST_POOL_DAILY = 40        # all guests together per day (keep small on a free Google key)
DEPTH_UNITS = {"Quick (5 bullets)": 1, "Standard": 2, "Deep dive": 3}
CACHE_TTL = 6 * 3600         # reuse identical research for 6 hours
FOLLOWUP_UNITS = 1

ADMINS = {u.strip().lower() for u in os.environ.get("ADMIN_USERS", "").split(",") if u.strip()}
APP_URL = os.environ.get("APP_BASE_URL", "").rstrip("/")

st.set_page_config(page_title="Research Briefer", page_icon="🔎")
ss = st.session_state


# ---------- helpers ----------
def plain(text):
    text = re.sub(r"\[([^\]]+)\]\(([^)]+)\)", r"\1 (\2)", text)  # [Title](URL) -> Title (URL)
    return text.replace("**", "").replace("`", "")


def to_docx(title, markdown):
    doc = Document()
    doc.add_heading(title, 0)
    lines = markdown.splitlines()
    i = 0
    while i < len(lines):
        s = lines[i].strip()
        if s.startswith("|"):  # a markdown table: collect all of its rows
            rows = []
            while i < len(lines) and lines[i].strip().startswith("|"):
                cells = [plain(c.strip()) for c in lines[i].strip().strip("|").split("|")]
                if not all(re.fullmatch(r":?-+:?", c) for c in cells):  # skip the |---|---| row
                    rows.append(cells)
                i += 1
            if rows:
                width = max(len(r) for r in rows)
                table = doc.add_table(rows=len(rows), cols=width)
                table.style = "Table Grid"
                for r_idx, row in enumerate(rows):
                    for c_idx in range(width):
                        cell = table.cell(r_idx, c_idx)
                        cell.text = row[c_idx] if c_idx < len(row) else ""
                        if r_idx == 0:
                            for run in cell.paragraphs[0].runs:
                                run.bold = True
            continue
        if not s:
            pass
        elif s.startswith("#"):
            doc.add_heading(plain(s.lstrip("# ").strip()), 1)
        elif s.startswith(("- ", "* ")):
            doc.add_paragraph(plain(s[2:]), style="List Bullet")
        elif re.match(r"\d+\.\s", s):
            doc.add_paragraph(plain(re.sub(r"^\d+\.\s", "", s)), style="List Number")
        else:
            doc.add_paragraph(plain(s))
        i += 1
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def briefing_markdown(r):
    """The briefing with its numbered Sources list (also the context for follow-ups)."""
    parts = [r["body"]]
    if r["sources_md"]:
        parts.append("## Sources\n" + r["sources_md"])
    return "\n\n".join(parts)


def full_markdown(r):
    parts = [briefing_markdown(r)]
    if r.get("checks"):
        parts.append("## Fact-check\n" + checks_summary(r["checks"]) + "\n\n" + checks_markdown(r["checks"]))
    return "\n\n".join(parts)


def speech_text(markdown):
    t = re.sub(r"\[(\d+|\?)\]", "", markdown)                    # citation markers
    t = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", t)               # links -> link text
    t = re.sub(r"^\s*\|?[-: |]+\|?\s*$", "", t, flags=re.M)      # table separator rows
    t = t.replace("|", ", ")
    t = re.sub(r"[#*`>]", "", t)
    t = re.sub(r"^\s*[-•]\s+", "", t, flags=re.M)
    return re.sub(r"\n{2,}", "\n", t).strip()


def speak_html(text, lang):
    """A Read aloud / Stop button that uses the browser's built-in voices (no server cost)."""
    payload = json.dumps(text).replace("</", "<\\/")
    return f"""
<div style="font-family:sans-serif">
  <button id="play" style="padding:6px 12px;cursor:pointer">🔊 Read aloud</button>
  <button id="stop" style="padding:6px 12px;cursor:pointer">⏹ Stop</button>
  <span id="msg" style="font-size:12px;color:#888"></span>
</div>
<script>
const text = {payload};
const lang = {json.dumps(lang)};
const synth = window.speechSynthesis;
document.getElementById('play').onclick = () => {{
  if (!synth) {{ document.getElementById('msg').textContent = 'Not supported in this browser'; return; }}
  synth.cancel();
  const parts = text.match(/[^.!?।۔\\n]+[.!?।۔]?/g) || [text];
  parts.forEach(p => {{ const u = new SpeechSynthesisUtterance(p.trim()); u.lang = lang; synth.speak(u); }});
}};
document.getElementById('stop').onclick = () => synth && synth.cancel();
</script>"""


def share_url(token):
    return f"{APP_URL}/?share={token}" if APP_URL else f"?share={token}"


def limit_message(key):
    if key.startswith("user:"):
        return "You've reached today's limit for your account. It resets tomorrow."
    if key == "guests":
        return ("The guest limit for today has been reached. Sign in, paste your own free Google key in the sidebar, "
                "or try tomorrow.")
    return "The daily limit for this app has been reached. Paste your own free Google key in the sidebar, or try tomorrow."


def try_charge(units):
    """Reserve usage for a request. Returns an error message, or None when allowed."""
    if ss.user_key:     # the visitor pays with their own Google quota, so the app's limits do not apply
        return None
    if ss.user:
        limits = [("user:" + ss.user, USER_DAILY_LIMIT), ("global", GLOBAL_DAILY_LIMIT)]
    else:
        if ss.guest_used + units > GUEST_SESSION_LIMIT:
            return ("You've reached the guest limit for this session. Create a free account for a higher limit, "
                    "or paste your own free Google key in the sidebar.")
        limits = [("guests", GUEST_POOL_DAILY), ("global", GLOBAL_DAILY_LIMIT)]
    ok, full_key = storage.check_and_charge(limits, units)
    if not ok:
        return limit_message(full_key)
    if not ss.user:
        ss.guest_used += units
    return None


def open_result(result, result_id):
    """Make a finished briefing the current one (also used when reopening from history)."""
    ss.result, ss.result_id = result, result_id
    ss.followup_sys = followup_system(result["job"], result["notes"], result["registry"])
    ss.messages = [
        {"role": "user", "content": "Research and brief me on: " + result["title"]},
        {"role": "assistant", "content": briefing_markdown(result)},
    ]


# ---------- state ----------
defaults = {
    "user": None, "guest_used": 0, "running": False, "job": None, "doc": None, "units": 0,
    "result": None, "result_id": None, "messages": [], "pending": False, "followup_sys": "",
}
for key, value in defaults.items():
    if key not in ss:
        ss[key] = value

# ---------- public share view ----------
share_token = st.query_params.get("share")
if share_token:
    shared = storage.get_shared(share_token)
    if shared:
        st.title("🔎 " + shared["title"])
        st.caption("A shared briefing made with Research Briefer. Check the sources before relying on it.")
        st.markdown(full_markdown(shared))
    else:
        st.error("This link is invalid, or the owner turned sharing off.")
    st.stop()

st.title("🔎 Research Briefer")
st.write("Get a sourced, fact-checked briefing on a topic, compare two topics, or add your own document.")

# A visitor's own Google key lives only in this browser session (never saved, never logged).
ss.user_key = (ss.get("own_key_input") or "").strip()
setup_problem = llm.config_problem()
if ss.user_key:
    st.caption("AI: Gemini, using your own Google key")
elif setup_problem is None:
    st.caption(f"AI: {llm.provider_label()} ({llm.model_name()})")

# ---------- sidebar: account, history, watchlist, admin ----------
busy = ss.running or ss.pending
with st.sidebar:
    with st.expander("Use your own Google key (no app limits)", expanded=bool(setup_problem and not ss.user_key)):
        st.caption(
            "Get a free key at aistudio.google.com/apikey. It is used only for this browser session and is never "
            "saved. Your briefings then count against your own Google quota, not the app's."
        )
        st.text_input("Google API key", type="password", key="own_key_input", disabled=busy)
        if ss.user_key and (len(ss.user_key) < 20 or " " in ss.user_key):
            st.warning("That does not look like a Google API key.")
    st.header("Account")
    if ss.user:
        st.write(f"Signed in as **{ss.user}**")
        st.caption(f"Today: {storage.units_today('user:' + ss.user)} of {USER_DAILY_LIMIT} usage units used.")
        if st.button("Sign out", disabled=busy):
            for key, value in defaults.items():
                ss[key] = value
            st.rerun()
    else:
        st.caption("Guests can make a few briefings. Sign in to save history, share links, and use the watchlist.")
        tab_in, tab_up = st.tabs(["Sign in", "Create account"])
        with tab_in:
            with st.form("signin"):
                u_in = st.text_input("Username")
                p_in = st.text_input("Password", type="password")
                if st.form_submit_button("Sign in"):
                    ok, msg = storage.verify_user(u_in, p_in)
                    if ok:
                        ss.user = msg
                        st.rerun()
                    else:
                        st.error(msg)
        with tab_up:
            with st.form("signup"):
                u_up = st.text_input("Choose a username")
                p_up = st.text_input("Choose a password (8+ characters)", type="password")
                if st.form_submit_button("Create account"):
                    ok, msg = storage.create_user(u_up, p_up)
                    if ok:
                        ss.user = msg
                        st.rerun()
                    else:
                        st.error(msg)

    if ss.user:
        st.subheader("Saved briefings")
        saved = storage.list_briefings(ss.user, 15)
        if not saved:
            st.caption("Nothing saved yet. Your briefings appear here automatically.")
        for row in saved:
            label = f"{row['title'][:34]} · {row['created'][:10]}"
            if st.button(label, key=f"open{row['id']}", disabled=busy):
                data = storage.load_briefing(ss.user, row["id"])
                if data:
                    open_result(data, row["id"])
                    st.rerun()

        with st.expander("Weekly watchlist"):
            for w in storage.list_watches(ss.user):
                st.write(f"**{w['topic']}** ({w['depth']})" + (f" → {w['email']}" if w["email"] else ""))
                if st.button("Remove", key=f"rmw{w['id']}"):
                    storage.delete_watch(ss.user, w["id"])
                    st.rerun()
            with st.form("watch"):
                w_topic = st.text_input("Topic to follow")
                w_email = st.text_input("Email for the digest (optional)")
                if st.form_submit_button("Add to watchlist"):
                    ok, msg = storage.add_watch(ss.user, w_topic, w_email, "Standard", "English")
                    (st.success if ok else st.error)(msg)
            st.caption(
                "Digests are made by a separate script (digest.py) that you schedule on your server. "
                "Each one is saved to your history, and emailed if email is set up."
            )

    if ss.user and ss.user in ADMINS:
        with st.expander("Admin: usage today"):
            s = storage.stats_today()
            st.write(
                f"Runs: {s['runs']} ({s['ok']} ok) · units: {s['units']} · searches: {s['searches']} · "
                f"tokens: {s['input_tokens'] + s['output_tokens']:,} · avg time: {s['avg_seconds']:.0f}s · "
                f"cache hits: {s['cache_hits']} · est. cost: ${s['cost']:.2f}"
            )
            rows = ["| Time (UTC) | User | Mode | Depth | Searches | Secs | Cache | OK |", "|---|---|---|---|---|---|---|---|"]
            for run in storage.recent_runs(10):
                rows.append(
                    f"| {run['ts'][5:16]} | {run['username']} | {run['mode']} | {run['depth']} | {run['searches']} | "
                    f"{run['seconds']} | {'yes' if run['cache_hit'] else ''} | {'✅' if run['ok'] else '❌'} |"
                )
            st.markdown("\n".join(rows))

if setup_problem and not ss.user_key:   # no key on the server: ask the visitor for theirs
    st.info("This app has no AI key of its own right now. Paste your own free Google key in the sidebar to use it. "
            "Get one at aistudio.google.com/apikey.")
    st.stop()

# ---------- new briefing form ----------
mode = st.radio("Mode", ["Single topic", "Compare two topics"], horizontal=True, disabled=busy)
if mode == "Single topic":
    topic = st.text_input("Topic", max_chars=MAX_TOPIC_CHARS, placeholder="e.g. solid-state batteries", disabled=busy)
    topic_b = ""
else:
    ca, cb = st.columns(2)
    topic = ca.text_input("Topic A", max_chars=MAX_TOPIC_CHARS, placeholder="e.g. electric cars", disabled=busy)
    topic_b = cb.text_input("Topic B", max_chars=MAX_TOPIC_CHARS, placeholder="e.g. hybrid cars", disabled=busy)

c1, c2 = st.columns(2)
depth = c1.selectbox("Depth", list(DEPTHS), index=1, disabled=busy)
audience = c2.selectbox("Audience", list(AUDIENCES), disabled=busy)
c3, c4 = st.columns(2)
recency = c3.selectbox("Recency", list(RECENCY), disabled=busy)
language = c4.selectbox("Language", list(LANGUAGES), disabled=busy)

upload = st.file_uploader(
    "Add your own document (optional): PDF, DOCX, TXT, MD or CSV", type=list(documents.SUPPORTED), disabled=busy
)
doc_only = st.checkbox("Use only my document (no web search)", disabled=busy or upload is None) and upload is not None
factcheck = st.checkbox("Fact-check the briefing (slower, uses more credits)", value=True, disabled=busy)
with st.expander("Advanced"):
    fresh = st.checkbox("Force fresh research (ignore reused results)", disabled=busy)

if st.button("Brief me", type="primary", disabled=busy):
    compare = mode != "Single topic"
    doc, problem = None, None
    if not topic.strip() or (compare and not topic_b.strip()):
        problem = "Please fill in the topic" + ("s." if compare else ".")
        st.warning(problem)
    elif upload is not None:
        try:
            doc = documents.extract_text(upload.name, upload.getvalue())
        except ValueError as e:
            problem = str(e)
            st.error(problem)
    if not problem:
        job = {
            "topic": topic.strip(), "topic_b": topic_b.strip() if compare else "", "depth": depth,
            "audience": audience, "recency": recency, "language": language,
            "factcheck": factcheck and not doc_only, "doc_only": doc_only, "fresh": fresh,
            "doc_name": doc["name"] if doc else "", "doc_truncated": bool(doc and doc["truncated"]),
        }
        reuse = (
            doc is None and not doc_only and not fresh
            and storage.cache_get(cache_key(job), CACHE_TTL) is not None
        )
        units = (1 if (reuse or doc_only) else DEPTH_UNITS[depth]) + (1 if job["factcheck"] else 0)
        error = try_charge(units)
        if error:
            st.error(error)
        else:
            ss.job, ss.doc, ss.units = job, doc, units
            ss.result, ss.result_id, ss.messages, ss.running = None, None, [], True
            st.rerun()

# ---------- produce a briefing ----------
if ss.running:
    job, doc = ss.job, ss.doc
    st.divider()
    st.subheader(title_of(job))
    meter, started = Meter(), time.perf_counter()
    meter.api_key = ss.user_key or None
    status = st.status("Starting...", expanded=True)
    live = st.empty()
    text_so_far, result, error = "", None, None
    try:
        for kind, value in pipeline(job, doc, meter, (lambda k: storage.cache_get(k, CACHE_TTL), storage.cache_put)):
            if kind == "stage":
                status.update(label=value)
            elif kind == "plan":
                status.write("**Research plan**\n" + "\n".join(f"- {q}" for q in value))
            elif kind == "cache":
                status.write(f"♻️ Reused research from {max(1, value // 60)} minute(s) ago.")
            elif kind == "research":
                note = f" ({value['failed']} question(s) failed.)" if value["failed"] else ""
                status.write(f"Found {value['sources']} sources." + note)
            elif kind == "token":
                text_so_far += value
                live.markdown(text_so_far + " ▌")
            elif kind == "result":
                result = value
        status.update(label="Done", state="complete", expanded=False)
    except Exception as e:  # show the real error so it can be fixed
        error = e
        status.update(label="Something went wrong", state="error")

    ss.running, ss.doc = False, None   # the uploaded text is not kept after the run
    seconds = time.perf_counter() - started
    storage.log_run(
        ss.user or "guest", "compare" if job["topic_b"] else "single", job["depth"], ss.units,
        result["usage"] if result else meter.summary(), seconds, bool(result and result["cache_age"] is not None),
        result is not None, "" if result else f"{type(error).__name__}: {error}",
    )
    if result:
        open_result(result, storage.save_briefing(ss.user, result) if ss.user else None)
        st.rerun()
    else:
        live.empty()
        st.error("Something went wrong while making the briefing. " + (llm.error_hint(error) or "Please try again."))
        with st.expander("Technical details"):
            st.code(f"{type(error).__name__}: {error}")

# ---------- show the finished briefing ----------
r = ss.result
if r and not ss.running:
    st.divider()
    st.subheader(r["title"])
    with st.expander("How this was researched"):
        for q in r["questions"]:
            st.write(f"- {q}")
        st.caption(
            f"{len(r['registry'])} sources found, {r['cited']} cited in the briefing. "
            "Source types are guessed from the website's domain. The recency setting is a preference "
            "the agent follows using page dates, which are not always available."
        )
        if r["job"].get("doc_truncated"):
            st.caption("Only the first 40,000 characters of your document were used.")
    if r["failed"]:
        st.warning(f"{r['failed']} research question(s) failed, so the briefing may have gaps.")
    if r["bad"]:
        st.warning(f"{r['bad']} citation(s) pointed to unknown sources and were marked [?].")

    st.markdown(full_markdown(r))
    if r["job"]["factcheck"] and r["check_failed"]:
        st.info("The fact-check could not be completed this time.")

    usage = r.get("usage")
    if usage:
        cost = usage["cost"]
        tokens = usage["input_tokens"] + usage["output_tokens"]
        if r.get("provider") in ("Gemini", "Groq"):
            caption = (
                f"⏱ {r['timings'].get('total', 0)}s · {usage['calls']} model calls · {tokens:,} tokens · {r['provider']}"
                + (f" · est. cost ${cost['total']:.2f}" if cost["tokens_priced"] else " (free-tier key: no cost estimate)")
            )
        else:
            caption = (
                f"⏱ {r['timings'].get('total', 0)}s · {usage['searches']} searches · {tokens:,} tokens · "
                f"est. cost ${cost['total']:.2f}" + ("" if cost["tokens_priced"] else " (searches only)")
            )
        if r.get("cache_age") is not None:
            caption += f" · reused research from {max(1, r['cache_age'] // 60)} min ago"
        st.caption(caption)

    components.html(speak_html(speech_text(r["body"]), speech_lang(r["job"])), height=60)

    d1, d2 = st.columns(2)
    d1.download_button("⬇️ Download Markdown", full_markdown(r), file_name="briefing.md", mime="text/markdown")
    d2.download_button(
        "⬇️ Download Word",
        to_docx(r["title"], full_markdown(r)),
        file_name="briefing.docx",
        mime="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    )
    with st.expander("Copy text"):
        st.code(full_markdown(r), language=None)  # hover the box for the copy icon

    if ss.user and ss.result_id:
        with st.expander("Share or delete"):
            token = storage.get_share_token(ss.user, ss.result_id)
            if token:
                st.success("The public link is ON. Anyone with it can read this briefing (not your research notes).")
                st.code(share_url(token) + ("" if APP_URL else "   (add this to your app's address)"), language=None)
                if st.button("Stop sharing", key="unshare"):
                    storage.set_share(ss.user, ss.result_id, False)
                    st.rerun()
            else:
                if r["job"].get("doc_name"):
                    st.warning("This briefing used your uploaded document. Its content may appear in the shared text.")
                if st.button("🔗 Create a share link", key="share"):
                    storage.set_share(ss.user, ss.result_id, True)
                    st.rerun()
            if st.button("Delete this saved briefing", key="delete"):
                storage.delete_briefing(ss.user, ss.result_id)
                ss.result, ss.result_id, ss.messages = None, None, []
                st.rerun()

    # ---------- follow-up questions ----------
    for msg in ss.messages[2:]:
        with st.chat_message(msg["role"]):
            st.markdown(msg["content"])

    if ss.pending:
        with st.chat_message("assistant"):
            reply, failed_followup = None, False
            try:
                chat_meter = Meter()
                chat_meter.api_key = ss.user_key or None
                reply = st.write_stream(stream_chat(ss.messages, ss.followup_sys, meter=chat_meter))
            except Exception:
                failed_followup = True
        ss.pending = False
        if failed_followup:
            ss.messages.pop()  # drop the unanswered question
            st.error("Something went wrong. Please try again.")
        else:
            ss.messages.append({"role": "assistant", "content": reply})
            st.rerun()

    question = st.chat_input("Ask a follow-up question...", max_chars=MAX_FOLLOWUP_CHARS)
    if question:
        error = try_charge(FOLLOWUP_UNITS)
        if error:
            st.error(error)
        else:
            ss.messages.append({"role": "user", "content": question.strip()})
            ss.pending = True
            st.rerun()
