# CV-IA — Générateur de CV assisté par IA

Mini-projet *IA for Software Engineering* (ESPRIT, session de rattrapage 2026-2027).
Application web (front-end + back-end) qui aide à construire un CV, avec trois fonctions IA.

## Les deux modules

| Module | Partie de base | Partie IA |
|---|---|---|
| **1 · Comptes & profil** | Inscription / connexion, CRUD profil, expériences, formations, compétences | Génération du résumé professionnel + mots-clés (`POST /api/ai/summary`) |
| **2 · Génération du CV** | Rendu HTML du CV (2 modèles), impression / export PDF | Reformulation des expériences en puces (`/api/ai/rephrase/<id>`) et analyse d'adéquation à une offre (`/api/ai/match`) |

## Lancer en local

```bash
python -m venv venv && source venv/bin/activate      # Windows : venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env                                  # Windows : copy .env.example .env
python app.py                                         # http://localhost:5000
```

Clé gratuite : créer un compte sur https://console.groq.com/keys (sans carte bancaire), puis la coller dans `.env` après `GROQ_API_KEY=` et redémarrer l'application. Le fichier `.env` est chargé automatiquement et n'est jamais versionné.

Sans clé API, l'application démarre en **mode démo** (réponses IA simulées) : l'interface affiche un badge « IA : mode démo ».

## Variables d'environnement

| Variable | Rôle | Défaut |
|---|---|---|
| `GROQ_API_KEY` / `ANTHROPIC_API_KEY` / `OPENAI_API_KEY` | Clé du fournisseur LLM | — (mode démo) |
| `LLM_PROVIDER` | `groq`, `anthropic`, `openai` ou `mock` | auto |
| `GROQ_MODEL` / `ANTHROPIC_MODEL` / `OPENAI_MODEL` | Modèle utilisé | `openai/gpt-oss-120b` / `claude-haiku-4-5` / `gpt-4o-mini` |
| `LLM_TIMEOUT` | Délai max d'un appel (s) | 30 |
| `SECRET_KEY` | Clé de session Flask (à changer en production) | `dev-secret-change-me` |
| `DB_PATH` | Fichier SQLite | `./cvai.db` |

## Tests

```bash
python -m pytest -q
```

## Déploiement (Render, gratuit)

1. Pousser le dépôt sur GitHub.
2. Render → *New Web Service* → choisir le dépôt (le fichier `render.yaml` est détecté).
3. Ajouter les variables `GROQ_API_KEY` (ou `ANTHROPIC_API_KEY` / `OPENAI_API_KEY`) et `SECRET_KEY`.

Note : sur l'offre gratuite, SQLite est réinitialisé à chaque redéploiement ; suffisant pour une démo.

## Règles IA respectées

- Nom, email, téléphone et ville non transmis au LLM ; dans les textes libres, le nom et les coordonnées du candidat, les emails, téléphones, liens, adresses et noms précédés d'une civilité sont masqués.
- Limite : le nom d'un tiers cité sans civilité n'est pas détecté.
- Sortie demandée en JSON, **validée** (types, longueurs, score 0–100) avant affichage.
- Gestion des erreurs : clé absente, timeout (504), quota (429), clé refusée, JSON invalide (502) — messages clairs dans l'interface.

Voir `docs/RAPPORT.md` pour l'architecture et les prompts.
