import io
from docx import Document
from fastapi.testclient import TestClient
from server.main import app
from server import ai

client = TestClient(app)


def _docx():
    doc = Document()
    doc.add_paragraph('Ort: ______')
    doc.add_paragraph('TOP: Projektplanung')
    output = io.BytesIO()
    doc.save(output)
    return output.getvalue()


def test_consent_required():
    response = client.post('/api/draft', files={'document': ('template.docx', _docx(), 'application/octet-stream')},
                           data={'transcript_text': 'Angebote wurden eingeholt.'})
    assert response.status_code == 403


def test_complete_draft_review_render(monkeypatch):
    async def fake_analyze(transcript, doc_text, fields, old_tasks):
        assert 'Ort' in str(fields)
        return {'summary': 'Projektplanung besprochen.', 'fields': {
            'p:0': {'value': 'Bremen', 'evidence': 'Besprechung fand in Bremen statt.'}},
            'tasks': [{'id': '1', 'title': 'Angebote einholen', 'status': 'offen',
                       'evidence': 'Wir werden Angebote einholen.', 'owner': '', 'deadline': ''}]}
    monkeypatch.setattr(ai, 'analyze', fake_analyze)
    transcript = 'Besprechung fand in Bremen statt. Wir werden Angebote einholen.'
    response = client.post('/api/draft',
                           files={'document': ('template.docx', _docx(), 'application/octet-stream')},
                           data={'transcript_text': transcript, 'consent': 'true'})
    assert response.status_code == 200, response.text
    draft = response.json()
    assert draft['fields']['p:0'] == 'Bremen'
    assert draft['tasks'][0]['status'] == 'offen'
    render = client.post('/api/render',
                         files={'document': ('template.docx', _docx(), 'application/octet-stream')},
                         data={'draft_json': __import__('json').dumps(draft), 'output_format': 'docx'})
    assert render.status_code == 200, render.text[:200] if render.status_code != 200 else ''
    doc = Document(io.BytesIO(render.content))
    assert doc.paragraphs[0].text == 'Ort: Bremen'
    assert doc.tables[-1].cell(1,1).text == 'Angebote einholen'


def test_followup_audio_route_preserves_undiscussed_tasks(monkeypatch):
    import json
    import wave
    from server.protocol import latest_tasks, render_document

    template = Document()
    template.add_heading('Synthetische Jour-fixe-Vorlage', 0)
    table = template.add_table(rows=1, cols=2)
    table.cell(0, 0).text = 'Leitung'
    table.cell(0, 1).text = '{{Leitung}}'
    buffer = io.BytesIO()
    template.save(buffer)
    original = render_document(buffer.getvalue(), {
        'fields': {'Leitung': 'Testperson'}, 'summary': 'Protokoll der ersten Sitzung',
        'tasks': [
            {'id': 'A', 'title': 'Angebote', 'status': 'offen'},
            {'id': 'B', 'title': 'Freigabe', 'status': 'in Arbeit', 'deadline': '08.12.2026'},
            {'id': 'C', 'title': 'Archiv', 'status': 'offen', 'owner': 'Testperson'},
        ],
    })
    audio = io.BytesIO()
    with wave.open(audio, 'wb') as stream:
        stream.setparams((1, 2, 8000, 0, 'NONE', 'not compressed'))
        stream.writeframes(bytes(1600))
    transcript = 'Die Angebote sind erledigt. Die Freigabe verschieben wir auf den 10.12.2026.'

    async def fake_transcribe(data, filename):
        assert filename == 'followup.wav' and data.startswith(b'RIFF')
        return transcript

    async def fake_analyze(text, _doc, _fields, prior):
        assert text == transcript and [task['id'] for task in prior] == ['A', 'B', 'C']
        return {'summary': 'Protokoll der Folgesitzung', 'tasks': [
            {'id': 'A', 'title': 'Angebote', 'status': 'erledigt', 'evidence': 'Die Angebote sind erledigt.'},
            {'id': 'B', 'title': 'Freigabe', 'deadline': '10.12.2026', 'evidence': 'Die Freigabe verschieben wir auf den 10.12.2026.'},
        ]}

    monkeypatch.setattr(ai, 'transcribe_audio', fake_transcribe)
    monkeypatch.setattr(ai, 'analyze', fake_analyze)
    draft = client.post('/api/draft', files={
        'document': ('prior.docx', original), 'audio': ('followup.wav', audio.getvalue(), 'audio/wav'),
    }, data={'consent': 'true'})
    assert draft.status_code == 200, draft.text
    result = client.post('/api/render', files={'document': ('prior.docx', original)},
                         data={'draft_json': json.dumps(draft.json()), 'output_format': 'docx'})
    assert result.status_code == 200
    updated = Document(io.BytesIO(result.content))
    assert updated.tables[0].cell(0, 1).text == 'Testperson'
    assert all(any(value in p.text for p in updated.paragraphs)
               for value in ('Protokoll der ersten Sitzung', 'Protokoll der Folgesitzung'))
    tasks = {task['id']: task for task in latest_tasks(updated)}
    assert tasks['A']['status'] == 'erledigt'
    assert tasks['B']['status'] == 'in Arbeit' and tasks['B']['deadline'] == '10.12.2026'
    assert tasks['C']['status'] == 'offen' and tasks['C']['owner'] == 'Testperson'
