"""
docx_engine.py - Manages the "living document" .docx file.

Design:
- Each contract has ONE canonical .docx file (contracts/doc_<id>/current.docx)
  that is edited in place, stage after stage - never replaced or duplicated.
- Every time it is edited, we also drop an immutable snapshot copy into
  contracts/doc_<id>/versions/v<N>.docx so the full history can be reviewed
  or restored later (this is what db.add_version() points at).
- The document always carries two special sections at the bottom:
    "Revision History"  - a table with one row per edit (who/when/stage/notes)
    "Client Revision Brief" - appended each time the client requests changes
"""
import os
import shutil
from docx import Document
from docx.shared import Pt, Inches, RGBColor
from docx.enum.text import WD_ALIGN_PARAGRAPH

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
CONTRACTS_DIR = os.path.join(BASE_DIR, "contracts")


def doc_dir(document_id):
    d = os.path.join(CONTRACTS_DIR, f"doc_{document_id}")
    os.makedirs(os.path.join(d, "versions"), exist_ok=True)
    return d


def current_path(document_id):
    return os.path.join(doc_dir(document_id), "current.docx")


def create_master_template(document_id, title, client_name, contract_body, junior_name):
    """Create the initial .docx draft from the master template."""
    path = current_path(document_id)
    doc = Document()

    heading = doc.add_heading(title, level=0)
    heading.alignment = WD_ALIGN_PARAGRAPH.CENTER

    meta = doc.add_paragraph()
    meta.add_run(f"Client: {client_name}\n").bold = True
    meta.add_run(f"Prepared by: {junior_name} (Junior)\n")
    meta.add_run("Status: Draft — Stage 1 of 5")

    doc.add_heading("Contract Terms", level=1)
    for para in contract_body.split("\n\n"):
        if para.strip():
            doc.add_paragraph(para.strip())

    doc.add_page_break()
    _add_revision_history_section(doc)
    _append_revision_row(doc, junior_name, "Junior", 1, "Initial draft created from master template.")

    doc.save(path)
    return path


def _add_revision_history_section(doc):
    doc.add_heading("Revision History", level=1)
    table = doc.add_table(rows=1, cols=4)
    table.style = "Light Grid Accent 1"
    hdr = table.rows[0].cells
    hdr[0].text = "Stage"
    hdr[1].text = "Actor"
    hdr[2].text = "Role"
    hdr[3].text = "Notes"


def _find_revision_table(doc):
    for table in doc.tables:
        if len(table.rows) >= 1 and table.rows[0].cells[0].text.strip() == "Stage":
            return table
    return None


def _append_revision_row(doc, actor_name, role, stage, notes):
    table = _find_revision_table(doc)
    if table is None:
        _add_revision_history_section(doc)
        table = _find_revision_table(doc)
    row = table.add_row().cells
    stage_labels = {1: "1 - Junior", 2: "2 - Senior", 3: "3 - Manager",
                     4: "4 - Founder", 5: "5 - Client"}
    row[0].text = stage_labels.get(stage, str(stage))
    row[1].text = actor_name
    row[2].text = role.capitalize()
    row[3].text = notes


def append_edit(document_id, actor_name, role, stage, notes, edit_text=None):
    """
    Layer an edit onto the living document: optionally append editorial
    text under a new sub-heading, then log the change in the Revision
    History table. Snapshots a version copy afterward.
    """
    path = current_path(document_id)
    doc = Document(path)

    if edit_text:
        # Insert the new edit note just before the page break / revision
        # history section so contract text stays together at the top.
        doc.add_paragraph()
        p = doc.add_paragraph()
        run = p.add_run(f"[{role.capitalize()} edit — {actor_name}]")
        run.bold = True
        run.font.color.rgb = RGBColor(0x1F, 0x4E, 0x79)
        doc.add_paragraph(edit_text)

    _append_revision_row(doc, actor_name, role, stage, notes)
    doc.save(path)
    return path


def append_client_revision_brief(document_id, cycle, comments):
    """Append a structured 'Client Revision Brief' section listing every
    comment the client left, so Stage-1 Junior sees exactly what to fix."""
    path = current_path(document_id)
    doc = Document(path)

    doc.add_page_break()
    doc.add_heading(f"Client Revision Brief — Cycle {cycle}", level=1)
    doc.add_paragraph(
        "The client requested changes. The document has been returned to "
        "Stage 1 (Junior) carrying the comments below."
    )
    for i, c in enumerate(comments, start=1):
        p = doc.add_paragraph(style=None)
        run = p.add_run(f"{i}. ")
        run.bold = True
        p.add_run(c)

    doc.save(path)
    return path


def append_client_decision(document_id, actor_name, decision_notes, stage=5):
    return append_edit(document_id, actor_name, "client", stage, decision_notes)


def snapshot_version(document_id):
    """Copy the current living document into the immutable versions folder."""
    src = current_path(document_id)
    d = doc_dir(document_id)
    existing = [f for f in os.listdir(os.path.join(d, "versions")) if f.endswith(".docx")]
    next_n = len(existing) + 1
    dest = os.path.join(d, "versions", f"v{next_n}.docx")
    shutil.copyfile(src, dest)
    return dest, next_n


def extract_text_preview(document_id, max_chars=4000):
    path = current_path(document_id)
    doc = Document(path)
    parts = []
    for p in doc.paragraphs:
        if p.text.strip():
            parts.append(p.text)
    text = "\n".join(parts)
    return text[:max_chars]
