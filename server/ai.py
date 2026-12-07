"""External AI client; secrets stay on server only. No silent fallback/fake transcription."""
from __future__ import annotations
import json
import os
import httpx
from fastapi import HTTPException

API_ROOT = "https://api.openai.com/v1"


def _key() -> str:
    value = os.getenv("OPENAI_API_KEY", "").strip()
    if not value:
        raise HTTPException(503, "OPENAI_API_KEY ist auf dem Server nicht eingerichtet.")
    return value


async def transcribe_audio(audio_bytes: bytes, filename: str) -> str:
    model = os.getenv("TRANSCRIPTION_MODEL", "gpt-transcribe")
    headers = {"Authorization": f"Bearer {_key()}"}
    try:
        async with httpx.AsyncClient(timeout=180) as client:
            reply = await client.post(f"{API_ROOT}/audio/transcriptions", headers=headers,
                data={"model": model, "response_format": "json"},
                files={"file": (filename, audio_bytes)})
            reply.raise_for_status()
            transcript = reply.json().get("text", "").strip()
        if not transcript:
            raise HTTPException(502, "Transkriptionsdienst hat keinen Text zurückgegeben.")
        return transcript
    except httpx.HTTPStatusError as exc:
        raise HTTPException(502, f"Transkription fehlgeschlagen (HTTP {exc.response.status_code}).") from exc
    except httpx.RequestError as exc:
        raise HTTPException(502, "Transkriptionsdienst nicht erreichbar.") from exc


async def analyze(transcript: str, document_text: str, fillable_fields: list[dict], prior_tasks: list[dict]) -> dict:
    system = """Du bist ein genauer deutscher Protokollassistent. Antworte nur mit einem JSON-Objekt.
Benutze ausschließlich tatsächlich vorliegende Informationen aus dem Dokument und dem neuen Transkript.
Keine Vermutungen. Ein nicht erneut besprochener alter Punkt bleibt unverändert. 'erledigt' NUR wenn das neue
Gespräch die Erledigung ausdrücklich bestätigt. Für JEDE neue oder veränderte Aufgabe, Entscheidung oder ausgefülltes
Feld gib 'evidence' als EXAKTES zusammenhängendes wörtliches Zitat aus dem Transkript an. Für alte Punkte,
die nur im alten Dokument vorkommen, ist auch ein wörtliches Zitat aus dem alten Dokument zulässig.
Wenn unklar: status='offen'. Gebe Aufgaben aus dem alten Dokument ebenfalls zurück, wenn sie klar erkennbar sind.
Vorhandene IDs aus prior_tasks unverändert benutzen. Das neue Gespräch darf keine unbewiesenen Fakten erzeugen.
Erwartetes JSON:
{"summary":"Sachliche Zusammenfassung des neuen Gesprächs","decisions":[{"text":"...","evidence":"wörtliches Zitat"}],
 "fields":{"Feldname oder t:<Tabelle>:<Zeile>:<Spalte> oder p:<Absatz>":{"value":"Text","evidence":"wörtliches Zitat"}},
 "tasks":[{"id":"vorhandene ID oder neue ID","title":"...","status":"offen|in Arbeit|erledigt",
 "owner":"","deadline":"","note":"","evidence":"wörtliches Zitat"}]}"""
    payload = {
        "model": os.getenv("SUMMARY_MODEL", "gpt-4o-mini"),
        "temperature": 0,
        "response_format": {"type": "json_object"},
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": json.dumps({"document": document_text, "fillable_fields": fillable_fields,
                "prior_tasks": prior_tasks, "new_transcript": transcript}, ensure_ascii=False)},
        ],
    }
    try:
        async with httpx.AsyncClient(timeout=120) as client:
            reply = await client.post(f"{API_ROOT}/chat/completions", json=payload,
                headers={"Authorization": f"Bearer {_key()}"})
            reply.raise_for_status()
            data = json.loads(reply.json()["choices"][0]["message"]["content"])
        if not isinstance(data, dict):
            raise ValueError("Antwort war kein JSON-Objekt")
        return data
    except (ValueError, KeyError, TypeError) as exc:
        raise HTTPException(502, "KI-Antwort konnte nicht als Protokoll verarbeitet werden.") from exc
    except httpx.HTTPStatusError as exc:
        raise HTTPException(502, f"KI-Auswertung fehlgeschlagen (HTTP {exc.response.status_code}).") from exc
    except httpx.RequestError as exc:
        raise HTTPException(502, "KI-Dienst nicht erreichbar.") from exc
