"""
app.py - AgreementFlow: collaborative contract lifecycle management.

Run with:  python app.py
Then open: http://127.0.0.1:5000
"""
import os
from flask import (Flask, render_template, request, redirect, url_for,
                    session, flash, send_file, abort, g)

import db
import docx_engine

app = Flask(__name__)
app.secret_key = "dev-secret-key-change-in-production"

db.init_db()
db.seed_users_if_empty()

ROLE_BY_STAGE = db.ROLE_BY_STAGE
STAGE_LABEL = db.STAGE_LABEL


# ---------------------------------------------------------------- helpers
def current_user():
    uid = session.get("user_id")
    if not uid:
        return None
    return db.get_user(uid)


@app.before_request
def load_user():
    g.user = current_user()


def require_login():
    if not g.user:
        return redirect(url_for("login"))
    return None


def require_role(*roles):
    if not g.user:
        return redirect(url_for("login"))
    if g.user["role"] not in roles:
        flash(f"That action requires role: {', '.join(roles)}. "
              f"You are logged in as {g.user['role']}.", "error")
        return False
    return True


@app.context_processor
def inject_globals():
    notif_count = 0
    if g.get("user"):
        notif_count = len(db.get_notifications(g.user["id"], unread_only=True))
    return dict(current_user=g.get("user"), STAGE_LABEL=STAGE_LABEL,
                unread_count=notif_count)


# ---------------------------------------------------------------- auth
@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        user_id = int(request.form["user_id"])
        session["user_id"] = user_id
        u = db.get_user(user_id)
        flash(f"Logged in as {u['name']} ({u['role'].capitalize()}).", "ok")
        return redirect(url_for("dashboard"))
    users = db.all_users()
    return render_template("login.html", users=users)


@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("login"))


# ---------------------------------------------------------------- dashboard
@app.route("/")
def dashboard():
    redir = require_login()
    if redir:
        return redir
    docs = db.list_documents()
    my_queue = [d for d in docs if ROLE_BY_STAGE[d["stage"]] == g.user["role"]
                and d["status"] in ("in_progress", "with_client", "changes_requested")]
    return render_template("dashboard.html", docs=docs, my_queue=my_queue)


@app.route("/notifications")
def notifications():
    redir = require_login()
    if redir:
        return redir
    notes = db.get_notifications(g.user["id"])
    db.mark_notifications_read(g.user["id"])
    return render_template("notifications.html", notes=notes)


# ---------------------------------------------------------------- create draft (Junior)
@app.route("/document/new", methods=["GET", "POST"])
def new_document():
    redir = require_login()
    if redir:
        return redir
    if request.method == "POST":
        if not require_role("junior"):
            return redirect(url_for("dashboard"))
        title = request.form["title"].strip()
        client_name = request.form["client_name"].strip()
        body = request.form["contract_body"].strip()

        doc_id = db.create_document(title, client_name, "", g.user["id"])
        path = docx_engine.create_master_template(doc_id, title, client_name, body, g.user["name"])
        conn = db.get_conn()
        conn.execute("UPDATE documents SET docx_path=? WHERE id=?", (path, doc_id))
        conn.commit()
        conn.close()

        docx_engine.snapshot_version(doc_id)
        db.add_version(doc_id, path, g.user["id"], 1, "Initial draft created from master template.")
        db.log_action(doc_id, g.user, "CREATE_DRAFT", 1,
                       f"Draft '{title}' created for client {client_name}.")
        flash("Draft created. Submit it to Senior when ready.", "ok")
        return redirect(url_for("view_document", doc_id=doc_id))
    return render_template("new_document.html")


# ---------------------------------------------------------------- view
@app.route("/document/<int:doc_id>")
def view_document(doc_id):
    redir = require_login()
    if redir:
        return redir
    doc = db.get_document(doc_id)
    if not doc:
        abort(404)
    versions = db.list_versions(doc_id)
    audit = db.get_audit_log(doc_id)
    comments = db.get_comments(doc_id)
    preview = docx_engine.extract_text_preview(doc_id)
    role_for_stage = ROLE_BY_STAGE[doc["stage"]]
    can_act = g.user["role"] == role_for_stage and doc["status"] in (
        "in_progress", "with_client", "changes_requested")
    return render_template(
        "document.html", doc=doc, versions=versions, audit=audit,
        comments=comments, preview=preview, role_for_stage=role_for_stage,
        can_act=can_act,
    )


@app.route("/document/<int:doc_id>/download/<which>")
def download_version(doc_id, which):
    redir = require_login()
    if redir:
        return redir
    doc = db.get_document(doc_id)
    if not doc:
        abort(404)
    if which == "current":
        path = docx_engine.current_path(doc_id)
    else:
        versions = {str(v["version_number"]): v["file_path"] for v in db.list_versions(doc_id)}
        path = versions.get(which)
        if not path:
            abort(404)
    return send_file(path, as_attachment=True)


# ---------------------------------------------------------------- pipeline actions
def _advance(doc_id, next_stage, next_status, action_name, details, edit_text=None):
    doc = db.get_document(doc_id)
    docx_engine.append_edit(doc_id, g.user["name"], g.user["role"], doc["stage"], details, edit_text)
    docx_engine.snapshot_version(doc_id)
    path = docx_engine.current_path(doc_id)
    db.add_version(doc_id, path, g.user["id"], doc["stage"], details)
    db.update_document_stage(doc_id, next_stage, next_status)
    db.log_action(doc_id, g.user, action_name, doc["stage"], details)
    if next_status != "approved":
        next_role = ROLE_BY_STAGE[next_stage]
        db.notify_role(next_role, doc_id,
                        f"'{doc['title']}' is now awaiting {next_role.capitalize()} action "
                        f"(Stage {next_stage}: {STAGE_LABEL[next_stage]}).")


@app.route("/document/<int:doc_id>/junior/submit", methods=["POST"])
def junior_submit(doc_id):
    if not require_role("junior"):
        return redirect(url_for("view_document", doc_id=doc_id))
    doc = db.get_document(doc_id)
    if doc["stage"] != 1:
        flash("This document is not at the Junior Draft stage.", "error")
        return redirect(url_for("view_document", doc_id=doc_id))
    edit_text = request.form.get("edit_text", "").strip() or None
    action = "JUNIOR_REVISE_SUBMIT" if doc["status"] == "changes_requested" else "JUNIOR_SUBMIT"
    _advance(doc_id, 2, "in_progress", action,
             "Draft complete; submitted for Senior review.", edit_text=edit_text)
    flash("Submitted to Senior for review.", "ok")
    return redirect(url_for("view_document", doc_id=doc_id))


@app.route("/document/<int:doc_id>/senior/edit", methods=["POST"])
def senior_edit(doc_id):
    if not require_role("senior"):
        return redirect(url_for("view_document", doc_id=doc_id))
    doc = db.get_document(doc_id)
    if doc["stage"] != 2:
        flash("This document is not at the Senior Review stage.", "error")
        return redirect(url_for("view_document", doc_id=doc_id))
    edit_text = request.form.get("edit_text", "").strip() or None
    _advance(doc_id, 3, "in_progress", "SENIOR_APPROVE",
             "Senior review complete; approved for Manager review.", edit_text=edit_text)
    flash("Approved and forwarded to Manager.", "ok")
    return redirect(url_for("view_document", doc_id=doc_id))


@app.route("/document/<int:doc_id>/manager/approve", methods=["POST"])
def manager_approve(doc_id):
    if not require_role("manager"):
        return redirect(url_for("view_document", doc_id=doc_id))
    doc = db.get_document(doc_id)
    if doc["stage"] != 3:
        flash("This document is not at the Manager Review stage.", "error")
        return redirect(url_for("view_document", doc_id=doc_id))
    edit_text = request.form.get("edit_text", "").strip() or None
    _advance(doc_id, 4, "in_progress", "MANAGER_APPROVE",
             "Final internal review complete; approved to send upward.", edit_text=edit_text)
    flash("Approved and forwarded to Founder.", "ok")
    return redirect(url_for("view_document", doc_id=doc_id))


@app.route("/document/<int:doc_id>/founder/send", methods=["POST"])
def founder_send(doc_id):
    if not require_role("founder"):
        return redirect(url_for("view_document", doc_id=doc_id))
    doc = db.get_document(doc_id)
    if doc["stage"] != 4:
        flash("This document is not at the Founder Sign-off stage.", "error")
        return redirect(url_for("view_document", doc_id=doc_id))
    edit_text = request.form.get("edit_text", "").strip() or None
    _advance(doc_id, 5, "with_client", "FOUNDER_SIGNOFF_SEND",
             "Final sign-off given; dispatched to client for review.", edit_text=edit_text)
    flash("Signed off and sent to the client.", "ok")
    return redirect(url_for("view_document", doc_id=doc_id))


@app.route("/document/<int:doc_id>/client/accept", methods=["POST"])
def client_accept(doc_id):
    if not require_role("client"):
        return redirect(url_for("view_document", doc_id=doc_id))
    doc = db.get_document(doc_id)
    if doc["stage"] != 5:
        flash("This document is not awaiting client review.", "error")
        return redirect(url_for("view_document", doc_id=doc_id))
    docx_engine.append_client_decision(doc_id, g.user["name"], "Client accepted the contract. Fully executed.")
    docx_engine.snapshot_version(doc_id)
    path = docx_engine.current_path(doc_id)
    db.add_version(doc_id, path, g.user["id"], 5, "Client accepted.")
    db.update_document_stage(doc_id, 5, "approved")
    db.log_action(doc_id, g.user, "CLIENT_ACCEPT", 5, "Client accepted and signed the contract.")
    db.notify_role("founder", doc_id, f"'{doc['title']}' was ACCEPTED by the client.")
    flash("Marked as accepted by the client. Contract fully executed.", "ok")
    return redirect(url_for("view_document", doc_id=doc_id))


@app.route("/document/<int:doc_id>/client/request_changes", methods=["POST"])
def client_request_changes(doc_id):
    if not require_role("client"):
        return redirect(url_for("view_document", doc_id=doc_id))
    doc = db.get_document(doc_id)
    if doc["stage"] != 5:
        flash("This document is not awaiting client review.", "error")
        return redirect(url_for("view_document", doc_id=doc_id))
    raw_comments = request.form.get("comments", "").strip()
    if not raw_comments:
        flash("Please enter at least one comment describing the requested changes.", "error")
        return redirect(url_for("view_document", doc_id=doc_id))
    comment_lines = [c.strip() for c in raw_comments.split("\n") if c.strip()]

    new_cycle = doc["cycle"] + 1
    for c in comment_lines:
        db.add_comment(doc_id, new_cycle, g.user["name"], c)

    docx_engine.append_client_revision_brief(doc_id, new_cycle, comment_lines)
    docx_engine.snapshot_version(doc_id)
    path = docx_engine.current_path(doc_id)
    db.add_version(doc_id, path, g.user["id"], 5, f"Client requested changes (cycle {new_cycle}).")
    db.bump_cycle_and_reset(doc_id)
    db.log_action(doc_id, g.user, "CLIENT_REQUEST_CHANGES", 5,
                  f"{len(comment_lines)} comment(s) attached as revision brief; "
                  f"document reset to Stage 1 (Junior).")
    db.notify_role("junior", doc_id,
                    f"'{doc['title']}' was returned by the client with {len(comment_lines)} "
                    f"comment(s). Revision cycle {new_cycle} started.")
    flash("Comments recorded. Document reset to Junior with a revision brief attached.", "ok")
    return redirect(url_for("view_document", doc_id=doc_id))


if __name__ == "__main__":
    app.run(debug=True, host="127.0.0.1", port=5000)
