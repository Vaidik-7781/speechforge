"""Exports. Every format carries who, what and when."""

from __future__ import annotations

import csv
import io
import json
import re

NOTICE = "Speaker names come from automatic voice matching. They are not proof of identity."

FORMATS = {
    "txt": ("text/plain; charset=utf-8", "Plain text"), "docx": (
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document", "Word document"),
    "srt": ("application/x-subrip; charset=utf-8", "Subtitles"), "vtt": ("text/vtt; charset=utf-8", "Web subtitles"),
    "csv": ("text/csv; charset=utf-8", "Spreadsheet"), "json": ("application/json; charset=utf-8", "Full data"),
    "rttm": ("text/plain; charset=utf-8", "Speaker turns"),
}


def clock(t: float, sep: str | None = None) -> str:
    """0:07, 1:02:07, or 00:00:07,250 with a separator."""
    ms = max(0, int(round(t * 1000)))
    h, m, s, ms = ms // 3_600_000, ms // 60_000 % 60, ms // 1000 % 60, ms % 1000
    if sep:
        return f"{h:02}:{m:02}:{s:02}{sep}{ms:03}"
    return f"{h}:{m:02}:{s:02}" if h else f"{m}:{s:02}"


def blocks(rec: dict) -> list[dict]:
    """Consecutive sentences by one speaker, joined for reading."""
    out: list[dict] = []
    for s in rec["segments"]:
        if out and out[-1]["speaker"] == s["speaker"] and s["start"] - out[-1]["end"] < 3 and len(out[-1]["text"]) < 700:
            out[-1]["text"] += " " + s["text"]
            out[-1]["end"] = max(out[-1]["end"], s["end"])
            if s.get("translation"):
                out[-1]["translation"] = f"{out[-1].get('translation') or ''} {s['translation']}".strip()
        else:
            out.append({k: s.get(k) for k in ("speaker", "start", "end", "text", "translation")})
    return out


def export(rec: dict, fmt: str) -> bytes:
    return {"txt": _txt, "docx": _docx, "srt": _srt, "vtt": _vtt, "csv": _csv, "json": _json, "rttm": _rttm}[fmt](rec)


def filename(title: str, fmt: str) -> str:
    base = re.sub(r"[^\w\s.-]", "", title, flags=re.UNICODE).strip()
    return f"{re.sub(r'\s+', ' ', base)[:80] or 'transcript'}.{fmt}"


def _txt(rec) -> bytes:
    lines = [rec["title"], f"{clock(rec['duration'])} long, {len(rec['speakers'])} speaker(s), {rec['language_name'] or 'unknown language'}", ""]
    for b in blocks(rec):
        lines += [f"[{clock(b['start'])}] {b['speaker']}", b["text"]]
        if b.get("translation"):
            lines.append(f"({b['translation']})")
        lines.append("")
    return "\n".join([*lines, NOTICE, ""]).encode()


def _cues(rec):
    """Subtitles of at most two short lines, split on word times."""
    for s in rec["segments"]:
        words = s["words"] if not s["edited"] and s["words"] else None
        if len(s["text"]) <= 84 or not words:
            yield s["start"], s["end"], s["speaker"], s["text"]
            continue
        cur: list = []
        for w in words:
            if cur and len(" ".join(x[0] for x in cur)) + len(w[0]) > 78:
                yield cur[0][1], cur[-1][2], s["speaker"], " ".join(x[0] for x in cur)
                cur = []
            cur.append(w)
        if cur:
            yield cur[0][1], cur[-1][2], s["speaker"], " ".join(x[0] for x in cur)


def _srt(rec) -> bytes:
    return "\n".join(f"{i}\n{clock(a, ',')} --> {clock(max(b, a + 0.2), ',')}\n{who}: {text}\n"
                     for i, (a, b, who, text) in enumerate(_cues(rec), 1)).encode()


def _vtt(rec) -> bytes:
    esc = lambda t: t.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    body = "\n".join(f"{clock(a, '.')} --> {clock(max(b, a + 0.2), '.')}\n<v {esc(who)}>{esc(text)}\n" for a, b, who, text in _cues(rec))
    return f"WEBVTT\n\n{body}".encode()


def _csv(rec) -> bytes:
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow(["start", "end", "speaker", "text", "translation", "tone", "confidence", "overlapping", "starred", "note"])
    # A cell that starts with = + - @ would run as a formula in Excel.
    safe = lambda v: f"'{v}" if isinstance(v, str) and v[:1] in "=+-@\t\r" else v
    for s in rec["segments"]:
        w.writerow([safe(v) for v in (f"{s['start']:.3f}", f"{s['end']:.3f}", s["speaker"], s["text"], s["translation"] or "", s["tone"] or "",
                                      f"{s['confidence']:.3f}", "yes" if s["overlap"] else "", "yes" if s["starred"] else "", s["note"] or "")])
    return ("\ufeff" + out.getvalue()).encode()


def _json(rec) -> bytes:
    data = {k: rec[k] for k in ("id", "title", "language", "duration", "created_at", "speakers")}
    data["notice"] = NOTICE
    data["segments"] = [{**{k: s[k] for k in ("start", "end", "speaker", "text", "translation", "tone", "confidence", "overlap", "edited", "starred", "note")},
                         "words": [{"word": w[0], "start": w[1], "end": w[2], "probability": w[3]} for w in s["words"]]} for s in rec["segments"]]
    return json.dumps(data, ensure_ascii=False, indent=2).encode()


def _rttm(rec) -> bytes:
    uri = re.sub(r"\W+", "_", rec["title"]).strip("_") or rec["id"]
    names = {s["idx"]: re.sub(r"\s+", "_", s["name"]) for s in rec["speakers"]}
    return "".join(f"SPEAKER {uri} 1 {a:.3f} {b - a:.3f} <NA> <NA> {names.get(k, f'speaker_{k}')} <NA> <NA>\n"
                   for a, b, k in rec["turns"]).encode()


def _docx(rec) -> bytes:
    from docx import Document
    from docx.shared import Pt, RGBColor

    d = Document()
    d.styles["Normal"].font.name = "Calibri"
    d.styles["Normal"].font.size = Pt(11)
    d.add_heading(_xml(rec["title"]), 0)
    d.add_paragraph(f"{rec['created_at'][:10]}, {clock(rec['duration'])} long, {rec['language_name'] or 'unknown language'}")
    ins = rec["insights"]
    who = {s["id"]: s["name"] for s in rec["speakers"]}

    def quotes(title, items, extra=lambda q: ""):
        if items:
            d.add_heading(title, 1)
            for q in items:
                p = d.add_paragraph(style="List Bullet")
                p.add_run(_xml(q["text"]))
                r = p.add_run(_xml(f"  {who.get(q['speaker_id'], '')}, {clock(q['start'])}{extra(q)}"))
                r.font.size, r.font.color.rgb = Pt(9), RGBColor(0x66, 0x6B, 0x75)

    quotes("Key points", ins["summary"])
    quotes("Action items", ins["actions"], lambda q: f", due {q['due']}" if q["due"] else "")
    quotes("Decisions", ins["decisions"])
    d.add_heading("Speakers", 1)
    t = d.add_table(rows=1, cols=4)
    t.style = "Light Grid Accent 1"
    for c, h in zip(t.rows[0].cells, ["Speaker", "Talk time", "Share", "Words"]):
        c.text = h
    for r in ins["stats"]["speakers"]:
        for c, v in zip(t.add_row().cells, [who.get(r["speaker_id"], ""), clock(r["seconds"]), f"{r['share']:.0%}", str(r["words"])]):
            c.text = _xml(v)
    d.add_heading("Transcript", 1)
    for b in blocks(rec):
        p = d.add_paragraph()
        p.paragraph_format.space_after = Pt(8)
        p.add_run(_xml(b["speaker"])).bold = True
        r = p.add_run(f"  {clock(b['start'])}\n")
        r.font.size, r.font.color.rgb = Pt(9), RGBColor(0x66, 0x6B, 0x75)
        p.add_run(_xml(b["text"]))
        if b.get("translation"):
            p.add_run("\n" + _xml(b["translation"])).italic = True
    d.add_paragraph(NOTICE).runs[0].italic = True
    out = io.BytesIO()
    d.save(out)
    return out.getvalue()


def _xml(t: str) -> str:
    """Drop control characters that a Word file cannot contain."""
    return "".join(c for c in t if c in "\n\t" or ord(c) >= 32)
