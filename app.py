"""Journal Formatter - web app for the editorial / production team.

    FORMATTER_PASSWORD=secret SECRET_KEY=... python app.py      (development)
    gunicorn -w 2 --threads 4 -t 300 -b 0.0.0.0:8000 app:app    (server)

Flow: upload a Word or LaTeX manuscript -> check what was extracted -> build
PDF + LaTeX ZIP + Word in the chosen journal template.
"""
from __future__ import annotations

import functools
import hmac
import json
import os
import re
import secrets
import shutil
import time

import yaml
from flask import (Flask, abort, flash, redirect, render_template, request, send_file, session, url_for)
from werkzeug.utils import secure_filename

from formatter.model import BACK_MATTER_KINDS, Author, Paper
from formatter.pipeline import ALLOWED_UPLOADS, build, ingest
from formatter.render import make_env
from formatter.templates import (TemplateError, get_template, install_template_zip, list_templates,
                                 templates_root, zip_template)

BASE = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.environ.get("DATA_DIR") or os.path.join(BASE, "data")
JOBS_DIR = os.path.join(DATA_DIR, "jobs")
os.makedirs(JOBS_DIR, exist_ok=True)
JOB_ID_RE = re.compile(r"^[0-9]{8}-[0-9]{6}-[a-f0-9]{6}$")
KEEP_DAYS = int(os.environ.get("KEEP_JOBS_DAYS", "60"))

app = Flask(__name__, template_folder=os.path.join(BASE, "web", "templates"))


def _secret_key() -> str:
    """SECRET_KEY from the environment, or one generated once and kept in DATA_DIR.

    All server workers must share the same key, otherwise logins and forms break.
    """
    if os.environ.get("SECRET_KEY"):
        return os.environ["SECRET_KEY"]
    path = os.path.join(DATA_DIR, ".secret_key")
    try:
        with open(path, encoding="utf-8") as fh:
            key = fh.read().strip()
        if key:
            return key
    except FileNotFoundError:
        pass
    key = secrets.token_hex(32)
    try:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w") as fh:
            fh.write(key)
    except FileExistsError:  # another worker wrote it first
        with open(path, encoding="utf-8") as fh:
            key = fh.read().strip()
    return key


app.secret_key = _secret_key()
app.config["MAX_CONTENT_LENGTH"] = int(os.environ.get("MAX_UPLOAD_MB", "150")) * 1024 * 1024


# ---------------------------------------------------------------------------
# users / login
# ---------------------------------------------------------------------------

def _users() -> dict:
    """FORMATTER_USERS="harish:pw1,ritesh:pw2" or one shared FORMATTER_PASSWORD."""
    users = {}
    for pair in (os.environ.get("FORMATTER_USERS") or "").split(","):
        if ":" in pair:
            u, p = pair.split(":", 1)
            users[u.strip()] = p.strip()
    return users


def auth_enabled() -> bool:
    return bool(_users() or os.environ.get("FORMATTER_PASSWORD"))


def login_required(view):
    @functools.wraps(view)
    def wrapped(*a, **kw):
        if auth_enabled() and not session.get("user"):
            return redirect(url_for("login", next=request.path))
        return view(*a, **kw)
    return wrapped


@app.before_request
def csrf_protect():
    if "csrf" not in session:
        session["csrf"] = secrets.token_hex(16)
    if request.method == "POST":
        token = request.form.get("csrf", "")
        if not hmac.compare_digest(token, session.get("csrf", "")):
            abort(400, "The form expired. Go back, reload the page and try again.")


@app.context_processor
def inject():
    return {"csrf": session.get("csrf", ""), "user": session.get("user"), "auth": auth_enabled()}


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        name = request.form.get("user", "").strip()
        pw = request.form.get("password", "")
        users = _users()
        ok = False
        if users:
            ok = name in users and hmac.compare_digest(users[name], pw)
        elif os.environ.get("FORMATTER_PASSWORD"):
            ok = hmac.compare_digest(os.environ["FORMATTER_PASSWORD"], pw)
            name = name or "editor"
        if ok:
            session["user"] = name
            nxt = request.args.get("next") or "/"
            return redirect(nxt if nxt.startswith("/") and not nxt.startswith("//") else "/")
        flash("Wrong user name or password.", "error")
    return render_template("login.html")


@app.route("/logout")
def logout():
    session.pop("user", None)
    return redirect(url_for("login"))


# ---------------------------------------------------------------------------
# jobs
# ---------------------------------------------------------------------------

def job_dir(jid: str) -> str:
    if not JOB_ID_RE.match(jid or ""):
        abort(404)
    d = os.path.join(JOBS_DIR, jid)
    if not os.path.isdir(d):
        abort(404)
    return d


def load_job(jid: str) -> dict:
    with open(os.path.join(job_dir(jid), "job.json"), encoding="utf-8") as fh:
        return json.load(fh)


def save_job(job: dict) -> None:
    with open(os.path.join(JOBS_DIR, job["id"], "job.json"), "w", encoding="utf-8") as fh:
        json.dump(job, fh, ensure_ascii=False, indent=2)


def load_result(jid: str):
    p = os.path.join(job_dir(jid), "result.json")
    if not os.path.exists(p):
        return None
    with open(p, encoding="utf-8") as fh:
        return json.load(fh)


def recent_jobs(limit=40):
    jobs = []
    for jid in sorted(os.listdir(JOBS_DIR), reverse=True)[: limit * 2]:
        p = os.path.join(JOBS_DIR, jid, "job.json")
        if os.path.exists(p):
            try:
                with open(p, encoding="utf-8") as fh:
                    jobs.append(json.load(fh))
            except (OSError, ValueError):
                continue
        if len(jobs) >= limit:
            break
    return jobs


def cleanup_old_jobs():
    cutoff = time.time() - KEEP_DAYS * 86400
    for jid in os.listdir(JOBS_DIR):
        p = os.path.join(JOBS_DIR, jid)
        if JOB_ID_RE.match(jid) and os.path.getmtime(p) < cutoff:
            shutil.rmtree(p, ignore_errors=True)


def template_warnings(paper: Paper, template) -> list:
    out = []
    have = {b["key"] for b in paper.back_matter}
    titles = {k: t for k, t, _ in BACK_MATTER_KINDS}
    missing = [titles.get(k, k) for k in template.expected_back_matter if k not in have]
    if missing:
        out.append(f"{template.short_name} expects these statements, which the paper does not have: " + ", ".join(missing) + ".")
    if not any(a.corresponding for a in paper.authors):
        out.append("No corresponding author is ticked.")
    return out


@app.route("/")
@login_required
def index():
    templates, errors = list_templates()
    if not request.args.get("all"):
        cleanup_old_jobs()
    return render_template("index.html", templates=templates, template_errors=errors, jobs=recent_jobs(),
                           allowed=", ".join(ALLOWED_UPLOADS))


@app.route("/upload", methods=["POST"])
@login_required
def upload():
    f = request.files.get("manuscript")
    tid = request.form.get("template", "")
    if not f or not f.filename:
        flash("Choose a Word (.docx) or LaTeX (.tex / .zip) file.", "error")
        return redirect(url_for("index"))
    ext = os.path.splitext(f.filename)[1].lower()
    if ext not in ALLOWED_UPLOADS:
        flash(f"{ext or 'This file type'} is not supported. Upload .docx, .tex or a .zip of the LaTeX project.", "error")
        return redirect(url_for("index"))
    try:
        template = get_template(tid)
    except TemplateError:
        flash("Choose a journal template.", "error")
        return redirect(url_for("index"))
    jid = time.strftime("%Y%m%d-%H%M%S") + "-" + secrets.token_hex(3)
    d = os.path.join(JOBS_DIR, jid)
    os.makedirs(os.path.join(d, "input"))
    name = secure_filename(f.filename) or ("manuscript" + ext)
    path = os.path.join(d, "input", name)
    f.save(path)
    job = {"id": jid, "created": time.strftime("%Y-%m-%d %H:%M"), "user": session.get("user", ""),
           "template": template.id, "source": f.filename, "title": "", "status": "uploaded",
           "production": dict(template.fields)}
    try:
        paper = ingest(path, d)
    except Exception as exc:  # show the reason, keep the upload for inspection
        job["status"] = "read error"
        job["error"] = str(exc)[:500]
        save_job(job)
        flash(f"Could not read the manuscript: {exc}", "error")
        return redirect(url_for("index"))
    job["title"] = re.sub(r"\\[a-zA-Z]+|[{}]", "", paper.title)[:160]
    job["status"] = "review"
    save_job(job)
    return redirect(url_for("review", jid=jid))


def _paper(jid):
    return Paper.load(os.path.join(job_dir(jid), "paper.json"))


def _refs_to_text(paper: Paper) -> str:
    return "\n\n".join(f"[{r['key']}] {r['text']}" for r in paper.references)


def _text_to_refs(text: str, old) -> list:
    labels = {r["key"]: r.get("label") for r in old}
    refs = []
    for block in re.split(r"\n\s*\n", text.strip()):
        block = block.strip()
        if not block:
            continue
        m = re.match(r"^\[([^\]\s]+)\]\s*(.*)$", block, re.S)
        key, body = (m.group(1), m.group(2)) if m else (f"ref{len(refs) + 1}", block)
        r = {"key": key, "text": re.sub(r"\s*\n\s*", " ", body)}
        if labels.get(key):
            r["label"] = labels[key]
        refs.append(r)
    return refs


@app.route("/job/<jid>", methods=["GET", "POST"])
@login_required
def review(jid):
    d = job_dir(jid)
    job = load_job(jid)
    paper = _paper(jid)
    templates, _ = list_templates()
    if request.method == "POST":
        form = request.form
        try:
            template = get_template(form.get("template", job["template"]))
        except TemplateError:
            template = get_template(job["template"])
        job["template"] = template.id
        job["production"] = {k: form.get("prod_" + k, "").strip() for k in template.fields}
        paper.title = form.get("title", "").strip()
        paper.short_title = form.get("short_title", "").strip()
        authors = []
        names = form.getlist("a_name")
        affs = form.getlist("a_affs")
        emails = form.getlist("a_email")
        orcids = form.getlist("a_orcid")
        corr = set(form.getlist("a_corr"))
        for i, n in enumerate(names):
            if not n.strip():
                continue
            idx = [int(x) for x in re.findall(r"\d+", affs[i] if i < len(affs) else "")]
            authors.append(Author(name=n.strip(), affiliations=idx,
                                  email=(emails[i] if i < len(emails) else "").strip(),
                                  orcid=(orcids[i] if i < len(orcids) else "").strip(),
                                  corresponding=str(i) in corr))
        paper.authors = authors
        paper.affiliations = [a.strip() for a in form.getlist("affiliation") if a.strip()]
        paper.abstract = form.get("abstract", "").strip()
        paper.keywords = [k.strip() for k in re.split(r"[;\n]", form.get("keywords", "")) if k.strip()]
        back = []
        titles = {k: t for k, t, _ in BACK_MATTER_KINDS}
        for key, title, content in zip(form.getlist("bm_key"), form.getlist("bm_title"), form.getlist("bm_content")):
            if content.strip():
                back.append({"key": key or "other", "title": title.strip() or titles.get(key, "Statement"), "content": content.strip()})
        paper.back_matter = back
        if "references" in form:
            paper.references = _text_to_refs(form.get("references", ""), paper.references)
        if "body" in form:
            paper.body = form.get("body", "")
        if "extra_preamble" in form:
            paper.extra_preamble = form.get("extra_preamble", "")
        paper.save(os.path.join(d, "paper.json"))
        job["title"] = re.sub(r"\\[a-zA-Z]+|[{}]", "", paper.title)[:160]
        if form.get("action") == "build":
            job["status"] = "building"
            save_job(job)
            result = build(paper, template, job["production"], d)
            job["status"] = {"ok": "done", "errors": "done with errors", "failed": "failed"}[result["status"]]
            job["built"] = result["built_at"]
            job["built_by"] = session.get("user", "")
            save_job(job)
            return redirect(url_for("result", jid=jid))
        save_job(job)
        flash("Saved.", "ok")
        return redirect(url_for("review", jid=jid))

    template = get_template(job["template"])
    prod = dict(template.fields)
    prod.update(job.get("production") or {})
    return render_template("review.html", job=job, paper=paper, template=template, templates=templates,
                           prod=prod, hints=template.field_hints, refs_text=_refs_to_text(paper),
                           kinds=BACK_MATTER_KINDS, extra_warnings=template_warnings(paper, template),
                           result=load_result(jid))


@app.route("/job/<jid>/result")
@login_required
def result(jid):
    job = load_job(jid)
    res = load_result(jid)
    if not res:
        return redirect(url_for("review", jid=jid))
    return render_template("result.html", job=job, res=res)


@app.route("/job/<jid>/file/<kind>")
@login_required
def job_file(jid, kind):
    d = job_dir(jid)
    if kind == "tex":
        p = os.path.join(d, "build", "main.tex")
        if not os.path.exists(p):
            abort(404)
        return send_file(p, mimetype="text/plain; charset=utf-8")
    if kind == "log":
        p = os.path.join(d, "build", "main.log")
        if not os.path.exists(p):
            abort(404)
        return send_file(p, mimetype="text/plain; charset=utf-8")
    res = load_result(jid) or {}
    name = (res.get("files") or {}).get(kind)
    if not name:
        abort(404)
    p = os.path.join(d, "output", name)
    if not os.path.exists(p):
        abort(404)
    inline = kind == "pdf" and request.args.get("inline")
    return send_file(p, as_attachment=not inline, download_name=name)


@app.route("/job/<jid>/delete", methods=["POST"])
@login_required
def delete_job(jid):
    shutil.rmtree(job_dir(jid), ignore_errors=True)
    flash("Job deleted.", "ok")
    return redirect(url_for("index"))


# ---------------------------------------------------------------------------
# templates
# ---------------------------------------------------------------------------

@app.route("/templates")
@login_required
def templates_page():
    templates, errors = list_templates()
    return render_template("templates.html", templates=templates, template_errors=errors)


@app.route("/templates/upload", methods=["POST"])
@login_required
def template_upload():
    f = request.files.get("zip")
    if not f or not f.filename.lower().endswith(".zip"):
        flash("Upload the journal's LaTeX template as a .zip file.", "error")
        return redirect(url_for("templates_page"))
    tmp = os.path.join(DATA_DIR, "tmp_" + secrets.token_hex(4) + ".zip")
    f.save(tmp)
    try:
        t, notes = install_template_zip(tmp, request.form.get("tid", ""), overwrite=bool(request.form.get("overwrite")))
    except (TemplateError, ValueError, OSError) as exc:
        flash(str(exc), "error")
        return redirect(url_for("templates_page"))
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)
    for n in notes:
        flash(n, "info")
    flash(f"Template '{t.id}' installed. Run the test paper to check it.", "ok")
    return redirect(url_for("template_edit", tid=t.id))


@app.route("/templates/<tid>", methods=["GET", "POST"])
@login_required
def template_edit(tid):
    try:
        t = get_template(tid)
    except TemplateError:
        abort(404)
    if request.method == "POST":
        yml = request.form.get("yaml", "").replace("\r\n", "\n")
        j2 = request.form.get("j2", "").replace("\r\n", "\n")
        try:
            yaml.safe_load(yml)
        except yaml.YAMLError as exc:
            flash(f"Settings are not valid YAML: {exc}", "error")
            return render_template("template_edit.html", t=t, yaml_text=yml, j2_text=j2, files=_tfiles(t))
        try:
            make_env().parse(j2)
        except Exception as exc:
            flash(f"main.tex.j2 has a placeholder error: {exc}", "error")
            return render_template("template_edit.html", t=t, yaml_text=yml, j2_text=j2, files=_tfiles(t))
        for name, text in (("template.yaml", yml), (os.path.basename(t.main_j2), j2)):
            bak = os.path.join(t.path, "." + name + ".bak")
            shutil.copy(os.path.join(t.path, name), bak)
            with open(os.path.join(t.path, name), "w", encoding="utf-8") as fh:
                fh.write(text)
        flash("Template saved (previous version kept as a hidden .bak file).", "ok")
        return redirect(url_for("template_edit", tid=tid))
    with open(os.path.join(t.path, "template.yaml"), encoding="utf-8") as fh:
        yml = fh.read()
    return render_template("template_edit.html", t=t, yaml_text=yml, j2_text=t.source, files=_tfiles(t))


def _tfiles(t):
    out = []
    for root, _, files in os.walk(t.path):
        for f in sorted(files):
            if f.startswith("."):
                continue
            p = os.path.join(root, f)
            out.append({"name": os.path.relpath(p, t.path), "size": os.path.getsize(p)})
    return out


@app.route("/templates/<tid>/file", methods=["POST"])
@login_required
def template_file(tid):
    t = get_template(tid)
    f = request.files.get("file")
    if not f or not f.filename:
        flash("Choose a file.", "error")
    else:
        name = secure_filename(f.filename)
        if name in ("template.yaml",) or name.endswith(".j2"):
            flash("Edit template.yaml and main.tex.j2 in the boxes instead.", "error")
        else:
            f.save(os.path.join(t.path, name))
            flash(f"{name} uploaded.", "ok")
    return redirect(url_for("template_edit", tid=tid))


@app.route("/templates/<tid>/test", methods=["POST"])
@login_required
def template_test(tid):
    t = get_template(tid)
    kind = request.form.get("kind", "docx")
    sample = os.path.join(BASE, "samples", "sample_paper.docx" if kind == "docx" else "sample_latex.zip")
    jid = time.strftime("%Y%m%d-%H%M%S") + "-" + secrets.token_hex(3)
    d = os.path.join(JOBS_DIR, jid)
    os.makedirs(os.path.join(d, "input"))
    path = os.path.join(d, "input", os.path.basename(sample))
    shutil.copy(sample, path)
    paper = ingest(path, d)
    prod = dict(t.fields)
    prod.update({"doi": t.field_hints.get("doi", ""), "received": "1 Oct 2026", "accepted": "20 Nov 2026",
                 "published": "10 Dec 2026"})
    res = build(paper, t, prod, d)
    job = {"id": jid, "created": time.strftime("%Y-%m-%d %H:%M"), "user": session.get("user", ""),
           "template": t.id, "source": "TEST: " + os.path.basename(sample),
           "title": re.sub(r"\\[a-zA-Z]+|[{}]", "", paper.title)[:160],
           "status": {"ok": "done", "errors": "done with errors", "failed": "failed"}[res["status"]],
           "production": prod, "built": res["built_at"]}
    save_job(job)
    return redirect(url_for("result", jid=jid))


@app.route("/templates/<tid>/download")
@login_required
def template_download(tid):
    t = get_template(tid)
    out = os.path.join(DATA_DIR, f"{t.id}_template.zip")
    zip_template(t, out)
    return send_file(out, as_attachment=True, download_name=f"{t.id}_template.zip")


@app.route("/templates/<tid>/preview")
@login_required
def template_preview(tid):
    t = get_template(tid)
    if not t.preview_pdf:
        abort(404)
    return send_file(t.preview_pdf)


@app.route("/templates/<tid>/delete", methods=["POST"])
@login_required
def template_delete(tid):
    t = get_template(tid)
    trash = os.path.join(templates_root(), "_deleted")
    os.makedirs(trash, exist_ok=True)
    shutil.move(t.path, os.path.join(trash, f"{t.id}-{time.strftime('%Y%m%d%H%M%S')}"))
    flash(f"Template '{tid}' removed (a copy is kept in templates_store/_deleted).", "ok")
    return redirect(url_for("templates_page"))


@app.errorhandler(413)
def too_large(_):
    flash("The file is too large.", "error")
    return redirect(url_for("index"))


if __name__ == "__main__":
    if not auth_enabled():
        print("WARNING: no FORMATTER_PASSWORD / FORMATTER_USERS set - the app is open to anyone who can reach it.")
    app.run(host=os.environ.get("HOST", "127.0.0.1"), port=int(os.environ.get("PORT", "8000")), debug=False)
