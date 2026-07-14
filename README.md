# AgreementFlow

Collaborative contract lifecycle management with role-based approvals and full
edit traceability, built in Python (Flask + python-docx + SQLite).

## Quick start

```bash
pip install -r requirements.txt
python app.py
```

Open **http://127.0.0.1:5000** and sign in as any of the 5 seeded demo users
(Junior, Senior, Manager, Founder, Client) — the login page is a simple
picker standing in for real company SSO.

## What it does

- 5-stage approval pipeline: Junior → Senior → Manager → Founder → Client
- Each role only sees/can take the actions valid for their role at the
  document's current stage (enforced server-side, not just hidden in the UI)
- Every draft is a real **.docx** file (via `python-docx`) that is edited in
  place stage after stage, with a **Revision History** table appended
  directly inside the document
- If the client requests changes, their comments are written into the docx
  as a **Client Revision Brief** and the document resets to Stage 1
- Every version is snapshotted to disk (`contracts/doc_<id>/versions/`) and
  every action is written to an **immutable audit log** in SQLite
- In-app notifications fire whenever a document reaches a new stage

See `AgreementFlow_Build_Guide.pdf` for the full step-by-step walkthrough.
