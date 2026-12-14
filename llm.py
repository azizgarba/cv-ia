"""Couche d'accès à l'IA générative.

- Fournisseur configurable via variables d'environnement :
    LLM_PROVIDER = groq | anthropic | openai | mock   (défaut : selon la clé présente, sinon mock)
    GROQ_API_KEY / ANTHROPIC_API_KEY / OPENAI_API_KEY
- Les champs nom, email, téléphone et ville ne sont pas envoyés au LLM ; dans les textes libres,
  le nom et les coordonnées du candidat, emails, téléphones, liens et adresses sont masqués.
- Toute sortie est demandée en JSON puis validée avant d'être renvoyée à l'interface.
- Gestion des erreurs : clé absente (repli en mode démo), timeout, quota, JSON invalide.
"""
import json
import os
import re

import requests

TIMEOUT = int(os.getenv("LLM_TIMEOUT", "30"))
ANTHROPIC_MODEL = os.getenv("ANTHROPIC_MODEL", "claude-haiku-4-5")
OPENAI_MODEL = os.getenv("OPENAI_MODEL", "gpt-4o-mini")
GROQ_MODEL = os.getenv("GROQ_MODEL", "openai/gpt-oss-120b")

PROVIDERS = ("groq", "anthropic", "openai")


class LLMError(Exception):
    """Erreur d'appel au LLM, avec un message exploitable côté interface."""

    def __init__(self, message, status=502):
        super().__init__(message)
        self.status = status


def provider():
    p = os.getenv("LLM_PROVIDER", "").lower()
    if p in PROVIDERS or p == "mock":
        return p
    for name in PROVIDERS:
        if os.getenv(f"{name.upper()}_API_KEY"):
            return name
    return "mock"


# ----------------------------------------------------------------- anonymisation
EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
URL_RE = re.compile(r"https?://\S+|www\.\S+")
# Formats de téléphone explicites : les périodes (2020 - 2023) ne doivent pas être masquées.
PHONE_RE = re.compile(
    r"(?<![\w+])(?:"
    r"(?:\+|00)\d(?:[ .()-]*\d){7,13}"          # international : +216 22 333 444
    r"|0[1-9](?:[ .-]?\d{2}){4}"                 # France : 06 12 34 56 78
    r"|[234579]\d[ .-]?\d{3}[ .-]?\d{3}"         # Tunisie : 22 333 444
    r")(?!\d)"
)
ADDRESS_RE = re.compile(
    r"\b(?:\d{1,4}\s*(?:bis|ter)?\s*,?\s*)?"
    r"(?:rue|avenue|av\.|boulevard|bd\.?|impasse|all[ée]e|route|cit[ée]|r[ée]sidence)\s+"
    r"(?:(?:de|du|des|la|le|l'|d')\s*)*[A-ZÀ-Ý0-9][^,;.\n]*",
    re.I,
)
CIVILITY_RE = re.compile(
    r"\b(M\.|Mr\.?|Mme|Mlle|Monsieur|Madame)\s+[A-ZÀ-Ý][\w'-]+(?:\s+[A-ZÀ-Ý][\w'-]+)?"
)
NAME_PARTICLES = {"ben", "bel", "bin", "ibn", "abu", "del", "den", "der", "van", "von", "les"}


def private_terms(profile):
    """Valeurs identifiantes du candidat à masquer partout où elles apparaissent."""
    name = (profile.get("full_name") or "").strip()
    terms = [(name, "[nom]")]
    terms += [(w, "[nom]") for w in name.split() if len(w) >= 3 and w.lower() not in NAME_PARTICLES]
    terms += [((profile.get(k) or "").strip(), tag)
              for k, tag in (("email", "[email]"), ("phone", "[tel]"), ("city", "[ville]"))]
    return [(value, tag) for value, tag in terms if len(value) >= 3]


def scrub(text, private=()):
    """Masque les données personnelles d'un texte libre avant envoi au LLM.

    Limite connue : le nom d'un tiers cité sans civilité n'est pas détecté.
    """
    if not text:
        return ""
    text = EMAIL_RE.sub("[email]", text)
    text = URL_RE.sub("[lien]", text)
    for value, tag in private:
        text = re.sub(rf"(?<!\w){re.escape(value)}(?!\w)", tag, text, flags=re.I)
    text = PHONE_RE.sub("[tel]", text)
    text = ADDRESS_RE.sub("[adresse]", text)
    text = CIVILITY_RE.sub("[personne]", text)
    return text.strip()


# ----------------------------------------------------------------- appel brut
def _post(url, headers, payload):
    """POST vers l'API du fournisseur ; traduit les pannes en LLMError."""
    try:
        r = requests.post(url, headers=headers, json=payload, timeout=TIMEOUT)
    except requests.Timeout:
        raise LLMError("Le service IA a mis trop de temps à répondre (timeout).", 504)
    except requests.RequestException as e:
        raise LLMError(f"Erreur réseau vers le service IA : {e}")
    if r.status_code == 429:
        raise LLMError("Quota ou limite de requêtes IA atteint. Réessayez dans une minute.", 429)
    if r.status_code in (401, 403):
        raise LLMError("Clé API refusée par le service IA.", 503)
    if r.status_code >= 400:
        raise LLMError(f"Erreur du service IA ({r.status_code}).")
    try:
        return r.json()
    except ValueError:
        raise LLMError("Réponse IA invalide (format inattendu).")


def _key(name):
    key = os.getenv(name)
    if not key:
        raise LLMError(f"Clé {name} absente.", 503)
    return key


def _call_anthropic(system, user):
    data = _post(
        "https://api.anthropic.com/v1/messages",
        {"x-api-key": _key("ANTHROPIC_API_KEY"), "anthropic-version": "2023-06-01",
         "content-type": "application/json"},
        {"model": ANTHROPIC_MODEL, "max_tokens": 900, "system": system,
         "messages": [{"role": "user", "content": user}]},
    )
    return "".join(b.get("text", "") for b in data.get("content", []))


def _chat_completion(url, key, model, system, user, **options):
    """Format « chat completions », commun à OpenAI et Groq."""
    data = _post(
        url,
        {"Authorization": f"Bearer {key}"},
        {"model": model, "response_format": {"type": "json_object"},
         "messages": [{"role": "system", "content": system},
                      {"role": "user", "content": user}], **options},
    )
    try:
        return data["choices"][0]["message"]["content"] or ""
    except (KeyError, IndexError, TypeError):
        raise LLMError("Réponse IA invalide (format inattendu).")


def _call_openai(system, user):
    return _chat_completion("https://api.openai.com/v1/chat/completions", _key("OPENAI_API_KEY"),
                            OPENAI_MODEL, system, user, max_tokens=900)


def _call_groq(system, user):
    # Les modèles gpt-oss raisonnent avant de répondre : on limite l'effort et on prévoit de la marge.
    options = {"max_completion_tokens": 2000}
    if "gpt-oss" in GROQ_MODEL:
        options["reasoning_effort"] = "low"
    return _chat_completion("https://api.groq.com/openai/v1/chat/completions", _key("GROQ_API_KEY"),
                            GROQ_MODEL, system, user, **options)


def extract_json(text):
    """Extrait le premier objet JSON d'une réponse (même entourée de texte/```)."""
    text = text.strip()
    text = re.sub(r"^```(?:json)?|```$", "", text, flags=re.M).strip()
    start, end = text.find("{"), text.rfind("}")
    if start == -1 or end == -1:
        raise LLMError("Réponse IA invalide (pas de JSON).")
    try:
        return json.loads(text[start:end + 1])
    except json.JSONDecodeError:
        raise LLMError("Réponse IA invalide (JSON mal formé).")


def ask_json(system, user, mock_fn):
    """Appelle le LLM et renvoie (dict, mode). `mock_fn()` sert au mode démo."""
    p = provider()
    if p == "mock":
        return mock_fn(), "demo"
    call = {"groq": _call_groq, "anthropic": _call_anthropic, "openai": _call_openai}[p]
    raw = call(system, user)
    return extract_json(raw), p


# ----------------------------------------------------------------- validation
def _clean_str(v, maxlen):
    if not isinstance(v, str):
        raise LLMError("Réponse IA invalide (type inattendu).")
    return v.strip()[:maxlen]


def _clean_list(v, maxitems, maxlen):
    if not isinstance(v, list):
        raise LLMError("Réponse IA invalide (liste attendue).")
    return [_clean_str(x, maxlen) for x in v[:maxitems] if isinstance(x, str) and x.strip()]


# ----------------------------------------------------------------- fonctions IA
MASKED_RULE = (
    " Les mentions entre crochets ([nom], [tel], [ville]...) sont des données masquées : "
    "ne les reproduis jamais dans ta réponse."
)

SYSTEM_SUMMARY = (
    "Tu es un expert RH. À partir des informations fournies (poste visé, expériences, "
    "compétences, formation), génère un résumé professionnel de 3 phrases, ton {tone}, "
    "à la première personne implicite (sans 'je'). Réponds UNIQUEMENT en JSON : "
    '{{"resume": "...", "mots_cles": ["...", "..."]}} avec 5 à 8 mots-clés. '
    "N'invente aucune expérience, aucun chiffre ni diplôme absent des données."
) + MASKED_RULE


def generate_summary(profile, tone="professionnel"):
    private = private_terms(profile)

    def clean(value):
        return scrub(value, private)

    exp = "; ".join(f"{clean(e['title'])} ({clean(e['company_type']) or 'entreprise'}) : {clean(e['description'])}"
                    for e in profile["experiences"])
    edu = "; ".join(clean(e["degree"]) for e in profile["education"])
    skills = ", ".join(clean(s["name"]) for s in profile["skills"])
    user = (f"Poste visé : {clean(profile['headline'])}\nExpériences : {exp}\n"
            f"Formation : {edu}\nCompétences : {skills}")

    def mock():
        sk = ", ".join(s["name"] for s in profile["skills"][:4]) or "polyvalence"
        return {"resume": (f"{profile['headline'] or 'Professionnel'} motivé et rigoureux. "
                           f"Compétences clés : {sk}. Prêt à contribuer rapidement à vos projets."),
                "mots_cles": [s["name"] for s in profile["skills"][:6]]}

    data, mode = ask_json(SYSTEM_SUMMARY.format(tone=tone), user, mock)
    return {"resume": _clean_str(data.get("resume", ""), 600),
            "mots_cles": _clean_list(data.get("mots_cles", []), 8, 40)}, mode


SYSTEM_REPHRASE = (
    "Tu es un coach de CV. Reformule la description d'expérience fournie en 3 à 4 puces "
    "courtes commençant par un verbe d'action, orientées résultats, en français. "
    "N'invente aucun chiffre ni fait. Réponds UNIQUEMENT en JSON : "
    '{"puces": ["...", "..."]}.'
) + MASKED_RULE


def rephrase_experience(title, description, profile=None):
    private = private_terms(profile or {})
    user = f"Poste : {scrub(title, private)}\nDescription : {scrub(description, private)}"

    def mock():
        parts = [p.strip() for p in re.split(r"[.;\n]", description) if p.strip()][:4]
        return {"puces": [p[0].upper() + p[1:] for p in parts] or [description]}

    data, mode = ask_json(SYSTEM_REPHRASE, user, mock)
    return {"puces": _clean_list(data.get("puces", []), 5, 200)}, mode


SYSTEM_MATCH = (
    "Tu es un recruteur. Compare le profil (compétences et expériences) à l'offre d'emploi. "
    "Réponds UNIQUEMENT en JSON : "
    '{"score": <entier 0-100>, "points_forts": ["..."], "manquants": ["..."], '
    '"conseils": ["..."]} avec au plus 5 éléments par liste. Score honnête, sans flatterie.'
) + MASKED_RULE


def match_offer(profile, offer):
    private = private_terms(profile)
    skills = ", ".join(scrub(s["name"], private) for s in profile["skills"])
    exps = "; ".join(f"{scrub(e['title'], private)} : {scrub(e['description'], private)}"
                     for e in profile["experiences"])
    user = f"Profil\nCompétences : {skills}\nExpériences : {exps}\n\nOffre\n{scrub(offer, private)[:3000]}"

    def mock():
        # Sans IA : part des compétences du profil citées (mot entier) dans l'offre.
        names = [s["name"] for s in profile["skills"]]
        have = [n for n in names
                if re.search(rf"(?<![\w+#&]){re.escape(n)}(?![\w+#&])", offer, re.I)]
        score = round(100 * len(have) / len(names)) if names else 0
        return {"score": score, "points_forts": have[:5], "manquants": [],
                "conseils": ["Mode démo : le score est la part de vos compétences citées dans l'offre, "
                             "ce n'est pas une analyse IA."]}

    data, mode = ask_json(SYSTEM_MATCH, user, mock)
    try:
        score = max(0, min(100, int(data.get("score", 0))))
    except (TypeError, ValueError):
        raise LLMError("Réponse IA invalide (score).")
    return {"score": score,
            "points_forts": _clean_list(data.get("points_forts", []), 5, 150),
            "manquants": _clean_list(data.get("manquants", []), 5, 150),
            "conseils": _clean_list(data.get("conseils", []), 5, 200)}, mode
