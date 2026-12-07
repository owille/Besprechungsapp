"""Conservative DOCX update engine: never rewrites unrelated document structure."""
from __future__ import annotations

import io
import re
from datetime import datetime
from typing import Any
from docx import Document
from docx.document import Document as WordDocument

TABLE_HEADER = ["ID", "Aufgabe", "Status", "Verantwortlich", "Frist", "Notiz"]
STATUSES = {"offen", "in Arbeit", "erledigt"}
DONE_WORDS = re.compile(r"\b(erledigt|fertiggestellt|abgeschlossen|fertig|umgesetzt|eingereicht|verschickt|versendet|durchgef[uü]hrt|liegt vor|wurde erledigt)\b", re.I)
NEGATIONS = re.compile(r"\b(nicht|noch nicht|keineswegs|unfertig|ausstehend)\b", re.I)
PLACEHOLDER = re.compile(r"\{\{\s*([^{}]{1,80}?)\s*\}\}")


def clean(text: str) -> str:
    return re.sub(r"\s+", " ", str(text or "")).strip()


def evidence_in(text: str, source: str) -> bool:
    return bool(clean(text)) and clean(text).casefold() in clean(source).casefold()


def supports_done(quote: str) -> bool:
    # Conservative guard: ambiguous/negated statements must be reviewed manually.
    return bool(DONE_WORDS.search(quote)) and not bool(NEGATIONS.search(quote))


def text_from_document(doc: WordDocument, max_chars: int = 55000) -> str:
    lines = [p.text for p in doc.paragraphs if p.text.strip()]
    for table in doc.tables:
        lines.extend(" | ".join(clean(c.text) for c in row.cells) for row in table.rows)
    return "\n".join(lines)[:max_chars]


def placeholders(doc: WordDocument) -> list[str]:
    found = []
    paragraphs = list(doc.paragraphs)
    for table in doc.tables:
        for row in table.rows:
            for cell in row.cells:
                paragraphs.extend(cell.paragraphs)
    for para in paragraphs:
        for match in PLACEHOLDER.finditer(para.text):
            if match.group(1).strip() not in found:
                found.append(match.group(1).strip())
    return found



def field_candidates(doc: WordDocument) -> list[dict[str, str]]:
    """List fillable placeholders and obvious blank fields in arbitrary tables/forms."""
    found = [{"key": key, "label": key, "kind": "placeholder"} for key in placeholders(doc)]
    for t_idx, table in enumerate(doc.tables):
        if table.rows and [clean(cell.text) for cell in table.rows[0].cells] == TABLE_HEADER:
            continue  # These cells are prior task data, not form fields.
        for r_idx, row in enumerate(table.rows):
            for c_idx in range(1, len(row.cells)):
                current = clean(row.cells[c_idx].text)
                left = clean(row.cells[c_idx - 1].text)
                if current in ("", "____", "________", "...") and left and len(left) <= 100:
                    found.append({"key": f"t:{t_idx}:{r_idx}:{c_idx}", "label": left, "kind": "table_cell"})
    for idx, para in enumerate(doc.paragraphs):
        match = re.fullmatch(r"\s*([^:]{2,70}):\s*([_.]{2,})?\s*", para.text)
        if match and len(match.group(1).strip()) < 70:
            found.append({"key": f"p:{idx}", "label": match.group(1).strip(), "kind": "paragraph"})
    return found[:250]


def _fill_named_cells(doc: WordDocument, replacements: dict[str, str]) -> None:
    for key, value in replacements.items():
        if not value:
            continue
        match = re.fullmatch(r"t:(\d+):(\d+):(\d+)", key)
        if match:
            ti, ri, ci = map(int, match.groups())
            if ti < len(doc.tables) and ri < len(doc.tables[ti].rows) and ci < len(doc.tables[ti].rows[ri].cells):
                cell = doc.tables[ti].cell(ri, ci)
                if clean(cell.text) in ("", "____", "________", "..."):
                    para = cell.paragraphs[0]
                    if para.runs:
                        para.runs[0].text = value
                        for r in para.runs[1:]: r.text = ""
                    else:
                        para.add_run(value)
        match = re.fullmatch(r"p:(\d+)", key)
        if match:
            idx = int(match.group(1))
            if idx < len(doc.paragraphs):
                para = doc.paragraphs[idx]
                if re.fullmatch(r"\s*[^:]{2,70}:\s*([_.]{2,})?\s*", para.text):
                    updated = re.sub(r"([_.]{2,})\s*$", "", para.text).rstrip() + " " + value
                    if para.runs:
                        para.runs[0].text = updated
                        for r in para.runs[1:]: r.text = ""
                    else:
                        para.add_run(updated)

def latest_tasks(doc: WordDocument) -> list[dict[str, str]]:
    """Last app-generated task table wins; earlier tables remain as history."""
    found: list[dict[str, str]] = []
    for table in doc.tables:
        if not table.rows:
            continue
        header = [clean(cell.text) for cell in table.rows[0].cells]
        if header != TABLE_HEADER:
            continue
        found = []
        for row in table.rows[1:]:
            values = [clean(cell.text) for cell in row.cells]
            if len(values) == len(TABLE_HEADER):
                found.append(dict(zip(["id", "title", "status", "owner", "deadline", "note"], values)))
    return found


def _status(requested: str, old: str, evidence: str, transcript: str, is_existing_doc: bool = False) -> str:
    candidate = clean(requested).casefold()
    canonical = {"offen": "offen", "in arbeit": "in Arbeit", "erledigt": "erledigt"}
    target = canonical.get(candidate, old or "offen")
    if is_existing_doc:
        if target == "erledigt" and not supports_done(evidence):
            return "offen"
        return target if target in STATUSES else "offen"
    if not evidence_in(evidence, transcript):
        return old or "offen"
    if target == "erledigt" and not supports_done(evidence):
        return old or "offen"
    return target


def normalize_analysis(raw: dict[str, Any], transcript: str, existing_doc_text: str, prior_tasks: list[dict[str, str]]) -> dict[str, Any]:
    """Reject assertions without verbatim evidence and preserve untouched old tasks."""
    result: dict[str, Any] = {"summary": clean(raw.get("summary", "")), "decisions": [], "fields": {}, "tasks": [], "warnings": []}
    for dec in raw.get("decisions", []):
        if isinstance(dec, dict) and evidence_in(dec.get("evidence", ""), transcript):
            result["decisions"].append(clean(dec.get("text", "")))
    for key, entry in (raw.get("fields", {}) or {}).items():
        if isinstance(entry, dict) and evidence_in(entry.get("evidence", ""), transcript):
            result["fields"][clean(key)] = clean(entry.get("value", ""))
    existing = {clean(x.get("id", "")): dict(x) for x in prior_tasks if clean(x.get("id", ""))}
    order = list(existing)
    # AI may extract a previously existing issue from an arbitrary legacy DOCX, but must quote the DOCX.
    for proposed in raw.get("tasks", []):
        if not isinstance(proposed, dict):
            continue
        title, evidence = clean(proposed.get("title", "")), clean(proposed.get("evidence", ""))
        if not title:
            continue
        task_id = clean(proposed.get("id", "")) or ("N-" + str(len(order) + 1))
        if task_id in existing:
            old = existing[task_id]
            if not evidence_in(evidence, transcript):
                continue
            old["status"] = _status(proposed.get("status", ""), old.get("status", "offen"), evidence, transcript)
            for name in ("title", "owner", "deadline", "note"):
                value = clean(proposed.get(name, ""))
                if value:
                    old[name] = value
        else:
            from_audio = evidence_in(evidence, transcript)
            from_document = evidence_in(evidence, existing_doc_text)
            if not (from_audio or from_document):
                result["warnings"].append(f"Aufgabe ohne Fundstelle zurückgehalten: {title}")
                continue
            status = _status(proposed.get("status", "offen"), "offen", evidence, transcript, is_existing_doc=from_document and not from_audio)
            existing[task_id] = {
                "id": task_id, "title": title, "status": status,
                "owner": clean(proposed.get("owner", "")),
                "deadline": clean(proposed.get("deadline", "")),
                "note": clean(proposed.get("note", "")),
            }
            order.append(task_id)
    result["tasks"] = [existing[task_id] for task_id in order]
    if not transcript.strip():
        result["warnings"].append("Kein Transkript vorhanden")
    return result


def _paragraphs(doc: WordDocument):
    yield from doc.paragraphs
    for table in doc.tables:
        for row in table.rows:
            for cell in row.cells:
                yield from cell.paragraphs


def _replace_preserve_style(paragraph, replacements: dict[str, str]) -> None:
    """Keep paragraph/table structure and first run's formatting, even for split placeholders."""
    source = paragraph.text
    updated = PLACEHOLDER.sub(lambda match: replacements.get(match.group(1).strip(), match.group(0)), source)
    if updated != source:
        if paragraph.runs:
            paragraph.runs[0].text = updated
            for run in paragraph.runs[1:]:
                run.text = ""
        else:
            paragraph.add_run(updated)


def render_document(original_docx: bytes, draft: dict[str, Any], meeting_date: str | None = None) -> bytes:
    doc = Document(io.BytesIO(original_docx))
    replacements = {clean(k): clean(v) for k, v in (draft.get("fields") or {}).items()}
    if replacements:
        for para in _paragraphs(doc):
            _replace_preserve_style(para, replacements)
        _fill_named_cells(doc, replacements)

    meeting_date = clean(meeting_date) or datetime.now().strftime("%d.%m.%Y %H:%M")
    doc.add_page_break()
    doc.add_heading("Besprechung – " + meeting_date, level=1)
    doc.add_paragraph("Erstellt mit MeetingUpdate AI; Inhalte vor Verwendung prüfen.")
    doc.add_heading("Zusammenfassung", level=2)
    doc.add_paragraph(clean(draft.get("summary", "")) or "Keine Zusammenfassung verfügbar.")
    decisions = draft.get("decisions", []) or []
    if decisions:
        doc.add_heading("Beschlüsse", level=2)
        for decision in decisions:
            doc.add_paragraph(clean(decision), style="List Bullet")
    doc.add_heading("Aktueller Aufgabenstand", level=2)
    table = doc.add_table(rows=1, cols=len(TABLE_HEADER))
    table.style = "Table Grid"
    for cell, label in zip(table.rows[0].cells, TABLE_HEADER):
        cell.text = label
    for task in draft.get("tasks", []) or []:
        row = table.add_row()
        for cell, key in zip(row.cells, ["id", "title", "status", "owner", "deadline", "note"]):
            cell.text = clean(task.get(key, ""))
    doc.add_paragraph("Hinweis: Nicht angesprochene Aufgaben behalten ihren letzten Status.")
    out = io.BytesIO()
    doc.save(out)
    return out.getvalue()
