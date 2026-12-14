"""CV-IA : application web de génération de CV assistée par IA.

Module 1 : Comptes & profil (base) + résumé professionnel IA
Module 2 : Génération du CV (base) + reformulation IA et analyse d'offre IA
"""
import os
import sqlite3
from functools import wraps

from dotenv import load_dotenv
from flask import Flask, g, jsonify, render_template_string, request, send_from_directory, session
from werkzeug.security import check_password_hash, generate_password_hash

# Chargé avant l'import de llm, qui lit sa configuration à l'import.
load_dotenv(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env"))

import llm  # noqa: E402

app = Flask(__name__, static_folder="static", static_url_path="/static")
app.secret_key = os.getenv("SECRET_KEY", "dev-secret-change-me")
DB_PATH = os.getenv("DB_PATH", os.path.join(os.path.dirname(__file__), "cvai.db"))

SCHEMA = """
CREATE TABLE IF NOT EXISTS users(
  id INTEGER PRIMARY KEY, email TEXT UNIQUE NOT NULL, password_hash TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS profiles(
  user_id INTEGER PRIMARY KEY, full_name TEXT DEFAULT '', headline TEXT DEFAULT '',
  phone TEXT DEFAULT '', city TEXT DEFAULT '', summary TEXT DEFAULT '', template TEXT DEFAULT 'classic');
CREATE TABLE IF NOT EXISTS experiences(
  id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL, title TEXT NOT NULL, company TEXT DEFAULT '',
  company_type TEXT DEFAULT '', period TEXT DEFAULT '', description TEXT DEFAULT '');
CREATE TABLE IF NOT EXISTS education(
  id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL, degree TEXT NOT NULL,
  school TEXT DEFAULT '', period TEXT DEFAULT '');
CREATE TABLE IF NOT EXISTS skills(
  id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL, name TEXT NOT NULL);
"""


def db():
    if "db" not in g:
        g.db = sqlite3.connect(DB_PATH)
        g.db.row_factory = sqlite3.Row
        g.db.executescript(SCHEMA)
    return g.db


@app.teardown_appcontext
def close_db(_):
    d = g.pop("db", None)
    if d:
        d.close()


def start_session(uid, email):
    session.clear()
    session["uid"], session["email"] = uid, email


def current_uid():
    """Identifiant connecté, seulement si le compte du cookie existe toujours dans la base."""
    if "uid" not in session:
        return None
    u = db().execute("SELECT email FROM users WHERE id=?", (session["uid"],)).fetchone()
    # L'email est comparé : après une réinitialisation de la base, un id peut être réattribué.
    if not u or u["email"] != session.get("email"):
        session.clear()
        return None
    return session["uid"]


def login_required(f):
    @wraps(f)
    def wrapper(*a, **k):
        if current_uid() is None:
            return jsonify(error="Connexion requise."), 401
        return f(*a, **k)
    return wrapper


def rows(q, *args):
    return [dict(r) for r in db().execute(q, args).fetchall()]


def load_profile(uid):
    p = db().execute("SELECT * FROM profiles WHERE user_id=?", (uid,)).fetchone()
    email = db().execute("SELECT email FROM users WHERE id=?", (uid,)).fetchone()["email"]
    return {**dict(p), "email": email,
            "experiences": rows("SELECT * FROM experiences WHERE user_id=? ORDER BY id", uid),
            "education": rows("SELECT * FROM education WHERE user_id=? ORDER BY id", uid),
            "skills": rows("SELECT * FROM skills WHERE user_id=? ORDER BY id", uid)}


# ------------------------------------------------------------------ pages
@app.get("/")
def index():
    return send_from_directory("static", "index.html")


@app.get("/api/health")
def health():
    return jsonify(status="ok", ai_mode=llm.provider())


# ------------------------------------------------------------------ MODULE 1 : comptes & profil
@app.post("/api/register")
def register():
    d = request.get_json(silent=True) or {}
    email, pw = (d.get("email") or "").strip().lower(), d.get("password") or ""
    if "@" not in email or len(pw) < 6:
        return jsonify(error="Email valide et mot de passe d'au moins 6 caractères requis."), 400
    try:
        cur = db().execute("INSERT INTO users(email,password_hash) VALUES(?,?)",
                           (email, generate_password_hash(pw)))
    except sqlite3.IntegrityError:
        return jsonify(error="Cet email est déjà utilisé."), 409
    db().execute("INSERT INTO profiles(user_id) VALUES(?)", (cur.lastrowid,))
    db().commit()
    start_session(cur.lastrowid, email)
    return jsonify(ok=True)


@app.post("/api/login")
def login():
    d = request.get_json(silent=True) or {}
    u = db().execute("SELECT * FROM users WHERE email=?", ((d.get("email") or "").strip().lower(),)).fetchone()
    if not u or not check_password_hash(u["password_hash"], d.get("password") or ""):
        return jsonify(error="Identifiants incorrects."), 401
    start_session(u["id"], u["email"])
    return jsonify(ok=True)


@app.post("/api/logout")
def logout():
    session.clear()
    return jsonify(ok=True)


@app.get("/api/me")
def me():
    if current_uid() is None:
        return jsonify(authenticated=False, ai_mode=llm.provider())
    return jsonify(authenticated=True, ai_mode=llm.provider(), profile=load_profile(session["uid"]))


@app.put("/api/profile")
@login_required
def update_profile():
    d = request.get_json(silent=True) or {}
    allowed = ["full_name", "headline", "phone", "city", "summary", "template"]
    sets = {k: str(d[k])[:2000] for k in allowed if k in d}
    if "template" in sets and sets["template"] not in ("classic", "modern"):
        return jsonify(error="Modèle inconnu."), 400
    if sets:
        db().execute(f"UPDATE profiles SET {', '.join(k + '=?' for k in sets)} WHERE user_id=?",
                     (*sets.values(), session["uid"]))
        db().commit()
    return jsonify(ok=True)


SECTIONS = {
    "experiences": ["title", "company", "company_type", "period", "description"],
    "education": ["degree", "school", "period"],
    "skills": ["name"],
}


@app.post("/api/<section>")
@login_required
def add_item(section):
    if section not in SECTIONS:
        return jsonify(error="Section inconnue."), 404
    d = request.get_json(silent=True) or {}
    cols = SECTIONS[section]
    if not str(d.get(cols[0], "")).strip():
        return jsonify(error=f"Le champ « {cols[0]} » est obligatoire."), 400
    vals = [str(d.get(c, ""))[:2000] for c in cols]
    cur = db().execute(f"INSERT INTO {section}(user_id,{','.join(cols)}) VALUES(?,{','.join('?' * len(cols))})",
                       (session["uid"], *vals))
    db().commit()
    return jsonify(ok=True, id=cur.lastrowid)


@app.put("/api/<section>/<int:item_id>")
@login_required
def edit_item(section, item_id):
    if section not in SECTIONS:
        return jsonify(error="Section inconnue."), 404
    d = request.get_json(silent=True) or {}
    sets = {c: str(d[c])[:2000] for c in SECTIONS[section] if c in d}
    if sets:
        db().execute(f"UPDATE {section} SET {', '.join(k + '=?' for k in sets)} WHERE id=? AND user_id=?",
                     (*sets.values(), item_id, session["uid"]))
        db().commit()
    return jsonify(ok=True)


@app.delete("/api/<section>/<int:item_id>")
@login_required
def delete_item(section, item_id):
    if section not in SECTIONS:
        return jsonify(error="Section inconnue."), 404
    db().execute(f"DELETE FROM {section} WHERE id=? AND user_id=?", (item_id, session["uid"]))
    db().commit()
    return jsonify(ok=True)


# --- IA module 1 : résumé professionnel
@app.post("/api/ai/summary")
@login_required
def ai_summary():
    profile = load_profile(session["uid"])
    if not profile["headline"] and not profile["experiences"] and not profile["skills"]:
        return jsonify(error="Renseignez au moins un poste visé, une expérience ou des compétences."), 400
    tone = (request.get_json(silent=True) or {}).get("tone", "professionnel")
    if tone not in ("professionnel", "dynamique", "sobre"):
        tone = "professionnel"
    try:
        result, mode = llm.generate_summary(profile, tone)
    except llm.LLMError as e:
        return jsonify(error=str(e)), e.status
    return jsonify(**result, mode=mode)


# ------------------------------------------------------------------ MODULE 2 : génération du CV
CV_TEMPLATE = """<!doctype html><html lang="fr"><head><meta charset="utf-8">
<title>CV {{ p.full_name }}</title>
<style>
body{font-family:{{ 'Georgia,serif' if p.template=='classic' else 'Segoe UI,Arial,sans-serif' }};
 max-width:780px;margin:24px auto;padding:0 24px;color:#1a1a1a;line-height:1.45}
h1{margin:0;font-size:28px}.sub{color:#555;margin:2px 0 10px}
h2{border-bottom:2px solid {{ '#222' if p.template=='classic' else '#2563eb' }};padding-bottom:3px;
 margin:20px 0 8px;font-size:15px;text-transform:uppercase;letter-spacing:.08em;
 color:{{ '#222' if p.template=='classic' else '#2563eb' }}}
.row{display:flex;justify-content:space-between;font-weight:600}.muted{color:#666;font-weight:400}
ul{margin:4px 0 10px 20px;padding:0}.chips span{display:inline-block;background:#eef2ff;border-radius:12px;
 padding:2px 10px;margin:2px 4px 2px 0;font-size:13px}
@media print{body{margin:0}.noprint{display:none}}
</style></head><body>
<button class="noprint" onclick="print()">Imprimer / PDF</button>
<h1>{{ p.full_name or 'Votre nom' }}</h1>
<div class="sub">{{ p.headline }}<br>{{ [p.email, p.phone, p.city]|select|join(' · ') }}</div>
{% if p.summary %}<h2>Profil</h2><p>{{ p.summary }}</p>{% endif %}
{% if p.experiences %}<h2>Expériences</h2>{% for e in p.experiences %}
<div class="row"><span>{{ e.title }}{% if e.company %} — {{ e.company }}{% endif %}</span><span class="muted">{{ e.period }}</span></div>
<ul>{% for l in e.description.split('\\n') if l.strip() %}<li>{{ l.strip('•-– ') }}</li>{% endfor %}</ul>{% endfor %}{% endif %}
{% if p.education %}<h2>Formation</h2>{% for e in p.education %}
<div class="row"><span>{{ e.degree }}{% if e.school %} — {{ e.school }}{% endif %}</span><span class="muted">{{ e.period }}</span></div>{% endfor %}{% endif %}
{% if p.skills %}<h2>Compétences</h2><div class="chips">{% for s in p.skills %}<span>{{ s.name }}</span>{% endfor %}</div>{% endif %}
</body></html>"""


@app.get("/cv")
@login_required
def render_cv():
    return render_template_string(CV_TEMPLATE, p=load_profile(session["uid"]))


# --- IA module 2 : reformulation d'une expérience
@app.post("/api/ai/rephrase/<int:exp_id>")
@login_required
def ai_rephrase(exp_id):
    e = db().execute("SELECT * FROM experiences WHERE id=? AND user_id=?", (exp_id, session["uid"])).fetchone()
    if not e:
        return jsonify(error="Expérience introuvable."), 404
    if not e["description"].strip():
        return jsonify(error="Ajoutez d'abord une description à cette expérience."), 400
    try:
        result, mode = llm.rephrase_experience(e["title"], e["description"],
                                                load_profile(session["uid"]))
    except llm.LLMError as err:
        return jsonify(error=str(err)), err.status
    return jsonify(**result, mode=mode)


# --- IA module 2 : adéquation à une offre d'emploi
@app.post("/api/ai/match")
@login_required
def ai_match():
    offer = ((request.get_json(silent=True) or {}).get("offer") or "").strip()
    if len(offer) < 30:
        return jsonify(error="Collez le texte de l'offre (30 caractères minimum)."), 400
    try:
        result, mode = llm.match_offer(load_profile(session["uid"]), offer)
    except llm.LLMError as e:
        return jsonify(error=str(e)), e.status
    return jsonify(**result, mode=mode)


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.getenv("PORT", "5000")), debug=os.getenv("DEBUG") == "1")
