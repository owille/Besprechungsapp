import io
from docx import Document
from server.protocol import normalize_analysis, render_document, latest_tasks, placeholders, field_candidates


def example_doc():
    doc = Document()
    doc.add_heading("Beliebige Vorlage", 0)
    doc.add_paragraph("Besprechung: {{Datum}}")
    table = doc.add_table(rows=2, cols=2)
    table.cell(0, 0).text = "Leitung"
    table.cell(0, 1).text = "{{Leitung}}"
    table.cell(1, 0).text = "Freies Feld"
    table.cell(1, 1).text = "Weiter unverändert"
    buffer = io.BytesIO()
    doc.save(buffer)
    return buffer.getvalue()


def test_any_template_fields_and_original_table_retained():
    data = example_doc()
    assert placeholders(Document(io.BytesIO(data))) == ["Datum", "Leitung"]
    out = render_document(data, {"fields": {"Datum": "07.12.2026", "Leitung": "Alex"}, "summary": "Thema besprochen", "tasks": []})
    result = Document(io.BytesIO(out))
    text = " ".join(p.text for p in result.paragraphs)
    assert "07.12.2026" in text
    assert result.tables[0].cell(0, 1).text == "Alex"
    assert result.tables[0].cell(1, 1).text == "Weiter unverändert"


def test_follow_up_only_confirmed_completion():
    previous = [{"id": "A-1", "title": "Angebote einholen", "status": "offen", "owner": "", "deadline": "", "note": ""},
                {"id": "A-2", "title": "Budget abstimmen", "status": "in Arbeit", "owner": "", "deadline": "", "note": ""}]
    transcript = "Die Angebote sind erledigt. Das Budget wurde nicht fertiggestellt."
    raw = {"summary": "Status", "tasks": [
        {"id": "A-1", "title": "Angebote einholen", "status": "erledigt", "evidence": "Die Angebote sind erledigt."},
        {"id": "A-2", "title": "Budget abstimmen", "status": "erledigt", "evidence": "Das Budget wurde nicht fertiggestellt."},
    ]}
    draft = normalize_analysis(raw, transcript, "", previous)
    assert [t["status"] for t in draft["tasks"]] == ["erledigt", "in Arbeit"]
    out = render_document(example_doc(), draft)
    assert [t["status"] for t in latest_tasks(Document(io.BytesIO(out)))] == ["erledigt", "in Arbeit"]


def test_untouched_tasks_and_no_fabricated_additions():
    previous = [{"id": "1", "title": "Telefonat", "status": "offen", "owner": "", "deadline": "", "note": ""}]
    raw = {"tasks": [{"id": "2", "title": "Kündigung erfolgt", "status": "erledigt", "evidence": "Nicht im Gespräch"}]}
    draft = normalize_analysis(raw, "Wir planen eine neue Besprechung.", "", previous)
    assert len(draft["tasks"]) == 1 and draft["tasks"][0]["status"] == "offen"
    assert draft["warnings"]


def test_updates_keep_old_versions_visible():
    one = render_document(example_doc(), {"summary": "Erste Sitzung", "tasks": [{"id": "1", "title": "Unterlagen", "status": "offen"}]})
    two = render_document(one, {"summary": "Zweite Sitzung", "tasks": [{"id": "1", "title": "Unterlagen", "status": "erledigt"}]})
    doc = Document(io.BytesIO(two))
    all_text = " ".join(p.text for p in doc.paragraphs)
    assert "Erste Sitzung" in all_text and "Zweite Sitzung" in all_text
    assert len(doc.tables) == 3
    assert latest_tasks(doc)[0]["status"] == "erledigt"


def test_variable_blank_table_cells_and_form_lines():
    doc = Document()
    doc.add_paragraph('Ort: ______')
    table = doc.add_table(rows=1, cols=2)
    table.cell(0, 0).text = 'Teilnehmende'
    data = io.BytesIO()
    doc.save(data)
    fields = field_candidates(Document(io.BytesIO(data.getvalue())))
    assert {f['key'] for f in fields} == {'p:0', 't:0:0:1'}
    output = render_document(data.getvalue(), {'fields': {'p:0':'Bremen','t:0:0:1':'Team'}, 'tasks': []})
    final = Document(io.BytesIO(output))
    assert final.paragraphs[0].text == 'Ort: Bremen'
    assert final.tables[0].cell(0,1).text == 'Team'
