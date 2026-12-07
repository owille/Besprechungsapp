"""Local-first MVP backend. Do not expose directly on the public Internet."""
from __future__ import annotations
import io
import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path
from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import Response
from docx import Document
from . import ai, protocol

app = FastAPI(title="MeetingUpdate AI", version="0.1.0")
MAX_DOC = 12 * 1024 * 1024
MAX_AUDIO = 24 * 1024 * 1024


async def checked_upload(file: UploadFile, limit: int, allowed: tuple[str, ...]) -> bytes:
    name = Path(file.filename or "").name.lower()
    if not name.endswith(allowed):
        raise HTTPException(422, f"Dateityp nicht unterstützt: {name}")
    contents = await file.read(limit + 1)
    if not contents or len(contents) > limit:
        raise HTTPException(413, "Datei leer oder zu groß")
    return contents


def to_docx(data: bytes, filename: str) -> bytes:
    name = (filename or "").lower()
    if name.endswith(".docx"):
        try:
            Document(io.BytesIO(data))
            return data
        except Exception as exc:
            raise HTTPException(422, "DOCX-Datei ist beschädigt oder ungültig") from exc
    if not name.endswith(".doc"):
        raise HTTPException(422, "Nur .doc/.docx werden unterstützt")
    office = shutil.which("libreoffice") or shutil.which("soffice")
    if not office:
        raise HTTPException(422, "Für alte .doc-Dateien wird LibreOffice auf dem Server benötigt.")
    with tempfile.TemporaryDirectory() as temp:
        input_file = Path(temp, "input.doc")
        input_file.write_bytes(data)
        try:
            proc = subprocess.run([office, "-env:UserInstallation=file://"+temp+"/lo-profile", "--headless", "--convert-to", "docx", "--outdir", temp, str(input_file)],
                                  capture_output=True, timeout=40, check=False)
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise HTTPException(422, "DOC-Konvertierung fehlgeschlagen") from exc
        result = Path(temp, "input.docx")
        if proc.returncode != 0 or not result.exists():
            raise HTTPException(422, "DOC konnte nicht konvertiert werden")
        output = result.read_bytes()
        Document(io.BytesIO(output))
        return output


@app.get("/health")
def health():
    return {"status": "ok", "ai_configured": bool(os.getenv("OPENAI_API_KEY")), "version": "0.1.0"}


@app.post("/api/draft")
async def draft(
    document: UploadFile = File(...),
    audio: UploadFile | None = File(default=None),
    transcript_text: str = Form(default=""),
    consent: bool = Form(default=False),
):
    if not consent:
        raise HTTPException(403, "Für die Übertragung an den KI-Anbieter ist eine ausdrückliche Zustimmung erforderlich.")
    original = await checked_upload(document, MAX_DOC, (".doc", ".docx"))
    docx = to_docx(original, document.filename or "")
    parsed = Document(io.BytesIO(docx))
    transcript = transcript_text.strip()
    if audio is not None and audio.filename:
        audio_data = await checked_upload(audio, MAX_AUDIO, (".m4a", ".mp3", ".mp4", ".wav", ".webm", ".ogg"))
        transcript = await ai.transcribe_audio(audio_data, Path(audio.filename).name)
    if not transcript:
        raise HTTPException(422, "Audioaufnahme oder Transkript erforderlich.")
    source_text = protocol.text_from_document(parsed)
    prior = protocol.latest_tasks(parsed)
    raw = await ai.analyze(transcript, source_text, protocol.field_candidates(parsed), prior)
    normalized = protocol.normalize_analysis(raw, transcript, source_text, prior)
    normalized["transcript"] = transcript
    normalized["source_name"] = Path(document.filename or "Vorlage.docx").name
    normalized["disclaimer"] = "KI-Vorschläge müssen vor Freigabe auf Richtigkeit geprüft werden."
    return normalized


@app.post("/api/render")
async def render(
    document: UploadFile = File(...),
    draft_json: str = Form(...),
    output_format: str = Form(default="docx"),
    meeting_date: str = Form(default=""),
):
    docx = to_docx(await checked_upload(document, MAX_DOC, (".doc", ".docx")), document.filename or "")
    try:
        payload = json.loads(draft_json)
        if not isinstance(payload, dict):
            raise ValueError("expected object")
        if len(payload.get("tasks", [])) > 250:
            raise ValueError("too many tasks")
    except (ValueError, TypeError) as exc:
        raise HTTPException(422, "Ungültige Protokolldaten") from exc
    final_docx = protocol.render_document(docx, payload, meeting_date)
    if output_format == "docx":
        return Response(final_docx, media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                        headers={"Content-Disposition": 'attachment; filename="Besprechungsprotokoll.docx"'})
    if output_format != "pdf":
        raise HTTPException(422, "Nur docx oder pdf sind erlaubt")
    office = shutil.which("libreoffice") or shutil.which("soffice")
    if not office:
        raise HTTPException(503, "PDF-Konvertierung benötigt LibreOffice auf dem Server")
    with tempfile.TemporaryDirectory() as temp:
        source = Path(temp, "protokoll.docx")
        source.write_bytes(final_docx)
        try:
            result = subprocess.run([office, "-env:UserInstallation=file://"+temp+"/lo-profile", "--headless", "--convert-to", "pdf", "--outdir", temp, str(source)],
                                    capture_output=True, timeout=45)
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise HTTPException(503, "PDF-Konvertierung fehlgeschlagen") from exc
        target = Path(temp, "protokoll.pdf")
        if result.returncode or not target.exists():
            raise HTTPException(503, "PDF konnte nicht erstellt werden")
        return Response(target.read_bytes(), media_type="application/pdf",
                        headers={"Content-Disposition": 'attachment; filename="Besprechungsprotokoll.pdf"'})
