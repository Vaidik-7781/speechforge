"""
SpeechForge in Streamlit: the interface named in the project abstract. It talks to the same API as
the main web app, so accounts, recordings and registered voices are shared between the two.
"""

from __future__ import annotations

import html
import time

import altair as alt
import pandas as pd
import streamlit as st

from api_client import ApiError, Client

COLORS = ["#2f62d9", "#c9581a", "#0d8a68", "#a8439f", "#a87a00", "#1487ab", "#d23f68", "#6a7d1f"]
MODELS = {"small": "Small: balanced", "base": "Base: fast", "tiny": "Tiny: fastest", "turbo": "Large v3 turbo: most accurate"}

st.set_page_config(page_title="SpeechForge", page_icon="🎙️", layout="wide")
state = st.session_state
state.setdefault("token", None)
api = Client(state.token)


def clock(t: float) -> str:
    t = int(t)
    return f"{t // 3600}:{t // 60 % 60:02}:{t % 60:02}" if t >= 3600 else f"{t // 60}:{t % 60:02}"


def sign_in() -> None:
    st.title("SpeechForge")
    st.write("See who said what, and when.")
    left, _ = st.columns([1, 1])
    with left:
        tab_in, tab_new = st.tabs(["Sign in", "Create an account"])
        with tab_in, st.form("in"):
            email = st.text_input("Email")
            password = st.text_input("Password", type="password")
            if st.form_submit_button("Sign in", type="primary"):
                try:
                    state.token = api.json("POST", "/auth/login", json={"email": email, "password": password})["token"]
                    st.rerun()
                except ApiError as e:
                    st.error(str(e))
        with tab_new, st.form("new"):
            name = st.text_input("Name")
            email = st.text_input("Email", key="new_email")
            password = st.text_input("Password", type="password", key="new_pw", help="At least 8 characters")
            if st.form_submit_button("Create account", type="primary"):
                try:
                    state.token = api.json("POST", "/auth/register", json={"name": name, "email": email, "password": password})["token"]
                    st.rerun()
                except ApiError as e:
                    st.error(str(e))


def new_recording(config: dict) -> None:
    st.header("New recording")
    how = st.segmented_control("Source", ["Upload a file", "Record", "Sample meeting"], default="Upload a file", label_visibility="collapsed")
    audio = None
    if how == "Upload a file":
        audio = st.file_uploader("Audio or video", type=["mp3", "wav", "m4a", "flac", "ogg", "opus", "webm", "mp4", "mkv", "mov"])
    elif how == "Record":
        audio = st.audio_input("Record with your microphone")
    else:
        st.write("A 90-second meeting with three computer-made voices, two of them registered.")
    a, b, c = st.columns(3)
    langs = {"auto": "Detect automatically", **{x["code"]: x["name"] for x in config["languages"]}}
    language = a.selectbox("Language", langs, format_func=langs.get)
    speakers = b.selectbox("Number of speakers", [None, *range(1, 13)], format_func=lambda n: "Find out automatically" if n is None else str(n))
    model = c.selectbox("Speech model", MODELS, format_func=MODELS.get)
    translate = st.checkbox("Add an English translation")
    sample = how == "Sample meeting"
    agreed = sample or st.checkbox("Everyone in this recording agreed to be recorded and transcribed.", key="agreed")
    if st.button("Transcribe", type="primary", disabled=not sample and (audio is None or not agreed)):
        try:
            if how == "Sample meeting":
                with st.spinner("Learning the sample voices"):
                    r = api.json("POST", "/recordings/demo", json={"voices": True}, timeout=300)
            else:
                form = {"language": language, "model": model, "translate": str(translate).lower(), "consent": "true", "kind": "mic" if how == "Record" else "upload"}
                if speakers:
                    form["speakers"] = str(speakers)
                r = api.json("POST", "/recordings", data=form, files={"file": (audio.name, audio.getvalue())}, timeout=600)
            state.open = r["id"]
            state.pop("agreed", None)              # asked again for every recording
            st.rerun()
        except ApiError as e:
            st.error(str(e))
    if audio is not None and not agreed:
        st.caption("Tick the box to continue.")


def progress(rec: dict) -> None:
    st.header(rec["title"])
    if rec["status"] == "failed":
        st.error(rec["error"])
        return
    bar = st.progress(0.0, "Waiting")
    while True:
        s = api.json("GET", f"/recordings/{rec['id']}/status")
        if s["status"] in ("done", "failed"):
            st.rerun()
        bar.progress(min(1.0, s["progress"]), s["stage_label"] or "Waiting")
        time.sleep(1.5)


def show(rec: dict) -> None:
    st.header(rec["title"])
    stats = rec["insights"]["stats"]
    for col, (k, v) in zip(st.columns(4), [("Length", clock(rec["duration"])), ("Speakers", len(rec["speakers"])),
                                           ("Words", f"{stats['words']:,}"), ("Language", rec["language_name"])]):
        col.metric(k, v)

    names = {s["idx"]: s["name"] for s in rec["speakers"]}
    colour = alt.Scale(domain=list(names.values()), range=[COLORS[i % 8] for i in names])
    turns = pd.DataFrame([{"Speaker": names[k], "Start": a, "End": b, "From": clock(a), "To": clock(b)} for a, b, k in rec["turns"]])
    st.subheader("Who spoke when")
    st.altair_chart(alt.Chart(turns).mark_bar(height=18, cornerRadius=2).encode(
        x=alt.X("Start:Q", title="Seconds", scale=alt.Scale(domain=[0, rec["duration"]])), x2="End:Q",
        y=alt.Y("Speaker:N", title=None, sort=list(names.values())), color=alt.Color("Speaker:N", scale=colour, legend=None),
        tooltip=["Speaker", "From", "To"]).properties(height=46 * len(names) + 40), width="stretch")

    starts = {f"{clock(s['start'])}  {s['speaker']}: {s['text'][:70]}": s["start"] for s in rec["segments"]}
    jump = st.selectbox("Play from", list(starts))
    if state.get("audio_id") != rec["id"]:
        state.audio, state.audio_id = api.call("GET", f"/recordings/{rec['id']}/audio").content, rec["id"]
    st.audio(state.audio, format="audio/mp4", start_time=int(starts[jump]))

    words, points, people, accuracy, files = st.tabs(["Transcript", "Key points", "People", "Accuracy", "Export"])
    with words:
        a, b = st.columns([2, 1])
        find = a.text_input("Find in transcript")
        who = b.multiselect("Said by", list(names.values()))
        correct(rec, [s for s in rec["segments"] if find.lower() in s["text"].lower() and (not who or s["speaker"] in who)], (find, tuple(who)))
    with points:
        ids = {s["id"]: s["name"] for s in rec["speakers"]}
        for title, key in [("Summary", "summary"), ("Action items", "actions"), ("Decisions", "decisions"), ("Questions", "questions")]:
            if rec["insights"][key]:
                st.subheader(title)
                for q in rec["insights"][key]:
                    due = f", due {q['due']}" if q.get("due") else ""
                    st.markdown(f"- {q['text']}  \n  :gray[{ids[q['speaker_id']]}, {clock(q['start'])}{due}]")
    with people:
        st.warning("A voice match shows that two voices sound alike. It is not proof of who someone is.")
        by = {s["id"]: s for s in rec["speakers"]}
        label = {"matched": "Matches a registered voice", "possible": "Possible match", "manual": "Named by you", "unknown": "Not registered"}
        st.dataframe(pd.DataFrame([{"Speaker": by[p["speaker_id"]]["name"], "Voice": label[by[p["speaker_id"]]["state"]], "Similarity": by[p["speaker_id"]]["score"],
                                    "Talk time": clock(p["seconds"]), "Share": p["share"], "Words": p["words"], "Words a minute": p["wpm"]} for p in stats["speakers"]]),
                     hide_index=True, width="stretch", column_config={"Share": st.column_config.ProgressColumn(min_value=0, max_value=1, format="percent")})
    with accuracy:
        measure(rec)
    with files:
        fmt = st.selectbox("Format", ["docx", "txt", "srt", "vtt", "csv", "json", "rttm"])
        st.download_button("Download", api.call("GET", f"/recordings/{rec['id']}/export/{fmt}").content, f"{rec['title']}.{fmt}")


def correct(rec: dict, rows: list[dict], view: tuple) -> None:
    """The transcript as a table: fix words or the speaker in place, then save."""
    if state.get("saved"):
        st.success(state.pop("saved"))
    if not rows:
        st.info("No sentence matches.")
        return
    ids = {s["name"]: s["id"] for s in rec["speakers"]}
    table = pd.DataFrame([{"Time": clock(s["start"]), "Speaker": s["speaker"], "Text": s["text"], "Translation": s["translation"], "Confidence": s["confidence"]} for s in rows])
    if table["Translation"].isna().all():
        table = table.drop(columns="Translation")
    st.caption("Double-click a sentence to correct it, or pick another speaker. Then save.")
    # A new key after each save or filter change, so old edits can never land on other rows.
    edited = st.data_editor(
        table, hide_index=True, width="stretch", height=min(700, 38 + 35 * len(table)), num_rows="fixed",
        key=f"edit-{rec['id']}-{state.get('saves', 0)}-{hash(view)}", disabled=["Time", "Translation", "Confidence"], column_config={
            "Speaker": st.column_config.SelectboxColumn(options=list(ids), required=True), "Text": st.column_config.TextColumn(width="large", required=True),
            "Confidence": st.column_config.ProgressColumn(min_value=0, max_value=1, format="percent")})
    changes = []
    for s, (_, new) in zip(rows, edited.iterrows()):
        body = {}
        text = " ".join(str(new["Text"] or "").split())
        if text and text != s["text"]:
            body["text"] = text
        if new["Speaker"] in ids and new["Speaker"] != s["speaker"]:
            body["speaker_id"] = ids[new["Speaker"]]
        if body:
            changes.append((s["id"], body))
    if st.button(f"Save {len(changes)} correction{'' if len(changes) == 1 else 's'}" if changes else "Save corrections", type="primary", disabled=not changes):
        done = 0
        try:
            for sid, body in changes:
                api.call("PATCH", f"/recordings/{rec['id']}/segments/{sid}", json=body)
                done += 1
        except ApiError as e:
            st.error(f"{done} of {len(changes)} saved, then: {e}")
            return
        state.saves = state.get("saves", 0) + 1
        state.saved = f"{done} correction{'' if done == 1 else 's'} saved"
        st.rerun()


def measure(rec: dict) -> None:
    """Word and speaker error rates against a transcript that is known to be right."""
    conf = rec["insights"]["stats"]["confidence"]
    if conf is not None:
        st.write(f"On average Whisper was **{conf:.0%}** sure of each word. That is its own estimate. To measure real accuracy, compare with a transcript you know is correct.")
    words_key, turns_key, result_key = f"ref-{rec['id']}", f"rttm-{rec['id']}", f"score-{rec['id']}"
    if rec["kind"] == "demo" and st.button("Fill in the sample's answers"):
        ref = api.json("GET", "/recordings/demo/reference")
        state[words_key], state[turns_key] = ref["text"], ref["rttm"]
    text = st.text_area("Correct transcript", key=words_key, height=160, placeholder="Paste the exact words, without names or times")
    rttm = st.text_area("Correct speaker turns (optional)", key=turns_key, height=100, help="Standard RTTM lines, used to score who spoke when",
                        placeholder="SPEAKER meeting 1 0.50 3.20 <NA> <NA> Asha <NA> <NA>")
    if st.button("Measure accuracy", type="primary", disabled=not (text.strip() or rttm.strip())):
        try:
            state[result_key] = api.json("POST", f"/recordings/{rec['id']}/evaluate", json={"text": text or None, "rttm": rttm or None}, timeout=300)
        except ApiError as e:
            state.pop(result_key, None)
            st.error(str(e))
    r = state.get(result_key)
    if not r:
        return
    if w := r.get("words"):
        st.metric("Word error rate", f"{w['wer']:.1%}")
        st.caption(f"{w['reference_words']:,} words checked: {w['substitutions']} wrong, {w['deletions']} missing, {w['insertions']} added.")
        if w["wer"] == 0:
            st.write("Every word matches.")
        else:
            mark = lambda t, c: f"<span style='background:{c};color:#141c28;border-radius:3px;padding:0 3px'>{html.escape(t)}</span>"
            out = [html.escape(o["ref"]) if o["op"] == "equal" else
                   " ".join(([f"<del>{mark(o['ref'], '#f9d5d1')}</del>"] if o["ref"] else []) + ([mark(o["hyp"], "#c9ecdf")] if o["hyp"] else [])) for o in w["diff"][:3000]]
            st.markdown(" ".join(out), unsafe_allow_html=True)
            st.caption("Red and struck through: the correct word. Green: what was recognised.")
    if d := r.get("speakers"):
        st.metric("Speaker error rate", f"{d['der']:.1%}")
        st.caption(f"Found {d['found_speakers']} of {d['reference_speakers']} speakers. {d['missed']:.1%} missed, {d['false_alarm']:.1%} false alarm, "
                   f"{d['confusion']:.1%} given to the wrong person. Scored with a {d['collar']} second tolerance at each boundary.")


def voices() -> None:
    st.header("Voices")
    st.write("Register the people you record often, and their names appear in new transcripts.")
    rows = api.json("GET", "/voices")
    for v in rows:
        a, b = st.columns([5, 1])
        a.markdown(f"**{v['name']}**  \n:gray[{len(v['samples'])} sample(s), {v['seconds']:.0f} seconds]")
        if b.button("Delete", key=v["id"]):
            api.call("DELETE", f"/voices/{v['id']}")
            st.rerun()
    st.subheader("Register a voice")
    name = st.text_input("Name")
    clip = st.audio_input("Record about 15 seconds") or st.file_uploader("Or upload a clip", type=["mp3", "wav", "m4a", "flac", "ogg", "webm"])
    ok = st.checkbox("This person agreed to have their voice registered here.")
    if st.button("Register voice", type="primary", disabled=not (name.strip() and clip and ok)):
        try:
            with st.spinner("Checking the sample"):
                api.json("POST", "/voices", data={"name": name, "consent": "true"}, files={"file": (clip.name, clip.getvalue())}, timeout=300)
            st.rerun()
        except ApiError as e:
            st.error(str(e))


def main() -> None:
    if not state.token:
        return sign_in()
    try:
        config = api.json("GET", "/config")
        recs = api.json("GET", "/recordings")
    except ApiError as e:
        state.token = None
        st.error(str(e))
        return
    with st.sidebar:
        st.title("SpeechForge")
        if st.button("New recording", type="primary", width="stretch"):
            state.open = None
        if st.button("Voices", width="stretch"):
            state.open = "voices"
        st.divider()
        for r in recs:
            if st.button(r["title"], key=f"rec-{r['id']}", width="stretch"):
                state.open = r["id"]
        st.divider()
        if st.button("Sign out"):
            state.clear()
            st.rerun()
    page = state.get("open")
    if page == "voices":
        voices()
    elif page:
        try:
            rec = api.json("GET", f"/recordings/{page}")
        except ApiError:
            state.open = None
            st.rerun()
        show(rec) if rec["status"] == "done" else progress(rec)
    else:
        new_recording(config)


main()
