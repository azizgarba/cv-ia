# Rapport technique — CV-IA

**Étudiant :** Mohamed Aziz Guerbouj (201JMT2698) · **Module :** AI for Software Engineering (rattrapage 2026-2027)
**Dépôt Git :** https://github.com/azizgarba/cv-ia · **Démo en ligne :** https://cv-ia-kyx5.onrender.com

## 1. Présentation
CV-IA est une application web qui aide un candidat à construire son CV : saisie du profil, génération d'un résumé professionnel par IA, reformulation des expériences et analyse d'adéquation à une offre d'emploi.

## 2. Architecture

```
Navigateur (HTML / CSS / JavaScript)
        │  JSON / fetch
        ▼
Back-end Flask (app.py)  ──►  SQLite (users, profiles, experiences, education, skills)
        │
        ▼
Couche IA (llm.py) : anonymisation → prompt → appel LLM → extraction JSON → validation
        │
        ▼
API LLM (Groq `openai/gpt-oss-120b`, Anthropic Claude ou OpenAI) — ou mode démo sans clé
```

- **Front-end** : page unique (`static/`), deux onglets = deux modules, aucune dépendance externe.
- **Back-end** : API REST Flask, sessions par cookie, mots de passe hachés (Werkzeug), requêtes SQL paramétrées, rendu du CV avec échappement automatique Jinja (protection XSS).
### Choix des frameworks, API et modèles
| Élément | Choix | Raison |
|---|---|---|
| Front-end | HTML, CSS, JavaScript sans framework | Deux écrans seulement : pas d'étape de compilation ni de dépendances, fichiers servis directement par Flask. React ou Vue deviendraient utiles si l'interface grandissait |
| Back-end | Flask (Python) | Léger, adapté à une petite API REST, moteur de modèles Jinja pour le rendu du CV |
| Base de données | SQLite | Aucun serveur à installer, suffisante pour une démo |
| Fournisseur IA | Groq, modèle `openai/gpt-oss-120b` | Offre gratuite, API compatible avec le format OpenAI, réponses en mode JSON |
| Alternatives | Anthropic `claude-haiku-4-5`, OpenAI `gpt-4o-mini` | Interchangeables par variables d'environnement |

### API REST
| Méthode et route | Rôle |
|---|---|
| `POST /api/register`, `/api/login`, `/api/logout` | Comptes |
| `GET /api/me`, `PUT /api/profile` | Lecture et mise à jour du profil |
| `POST`, `PUT`, `DELETE` `/api/experiences`, `/api/education`, `/api/skills` | Gestion des rubriques |
| `GET /cv` | Rendu HTML du CV |
| `POST /api/ai/summary` | Résumé professionnel (IA) |
| `POST /api/ai/rephrase/<id>` | Reformulation d'une expérience (IA) |
| `POST /api/ai/match` | Adéquation à une offre (IA) |
| `GET /api/health` | État du service et mode IA |

## 3. Modules
**Module 1 — Comptes & profil** : inscription/connexion/déconnexion, CRUD du profil, des expériences, formations et compétences. *IA* : résumé professionnel (3 phrases, ton au choix) + mots-clés.
**Module 2 — Génération du CV** : aperçu et impression/PDF (modèles classique et moderne). *IA* : reformulation d'une expérience en puces orientées résultats ; score d'adéquation (0–100), points forts, manques et conseils pour une offre collée.

## 4. Prompts de l'application (llm.py)

Texte exact des prompts système (`{tone}` vaut « professionnel », « dynamique » ou « sobre »).

**Résumé professionnel**
```text
Tu es un expert RH. À partir des informations fournies (poste visé, expériences, compétences, formation), génère un résumé professionnel de 3 phrases, ton {tone}, à la première personne implicite (sans 'je'). Réponds UNIQUEMENT en JSON : {"resume": "...", "mots_cles": ["...", "..."]} avec 5 à 8 mots-clés. N'invente aucune expérience, aucun chiffre ni diplôme absent des données. Les mentions entre crochets ([nom], [tel], [ville]...) sont des données masquées : ne les reproduis jamais dans ta réponse.
```

**Reformulation**
```text
Tu es un coach de CV. Reformule la description d'expérience fournie en 3 à 4 puces courtes commençant par un verbe d'action, orientées résultats, en français. N'invente aucun chiffre ni fait. Réponds UNIQUEMENT en JSON : {"puces": ["...", "..."]}. Les mentions entre crochets ([nom], [tel], [ville]...) sont des données masquées : ne les reproduis jamais dans ta réponse.
```

**Adéquation à l'offre**
```text
Tu es un recruteur. Compare le profil (compétences et expériences) à l'offre d'emploi. Réponds UNIQUEMENT en JSON : {"score": <entier 0-100>, "points_forts": ["..."], "manquants": ["..."], "conseils": ["..."]} avec au plus 5 éléments par liste. Score honnête, sans flatterie. Les mentions entre crochets ([nom], [tel], [ville]...) sont des données masquées : ne les reproduis jamais dans ta réponse.
```

Message utilisateur : résumé = poste visé, expériences, formation, compétences ; reformulation = poste et description ; adéquation = compétences, expériences et offre. Chaque texte est d'abord filtré par `scrub()`.

## 5. Sécurité et fiabilité de l'IA
| Risque | Mesure |
|---|---|
| Fuite de données personnelles | Champs nom/email/téléphone/ville non envoyés ; `scrub()` masque dans les textes libres le nom et les coordonnées du candidat, emails, téléphones, URL, adresses, noms précédés d'une civilité (limite : un tiers cité sans civilité n'est pas détecté) |
| Sortie incorrecte | JSON exigé, extrait et **validé** (types, longueurs, score borné) ; sinon erreur 502 |
| Invention de faits | Consigne explicite « n'invente rien » dans chaque prompt |
| Panne du service IA | Clé absente → 503 ; timeout → 504 ; quota → 429 ; messages clairs en interface |
| Pas de clé en démo | Mode démo déterministe, signalé par un badge |
| Cookie de session d'un compte disparu | Compte revérifié à chaque requête, sinon session effacée |

## 6. Tests
`tests/test_app.py` (15 tests) : authentification, CRUD et isolation entre utilisateurs, endpoints IA en mode démo, échappement XSS du CV, anonymisation, validation JSON, erreurs LLM simulées (clé absente, quota, timeout, JSON invalide), absence de données personnelles dans les messages envoyés, sessions périmées, format de la requête Groq.

## 7. Utilisation de l'IA générative dans le cycle de développement
_(À adapter honnêtement à ce que vous avez réellement fait et demandé.)_

| Phase | Outil | Interaction (prompt résumé) | Résultat / vérification |
|---|---|---|---|
| Conception | Claude | « Concevoir une web app de génération de CV avec 2 modules (base + IA), réalisable en 2 jours » | Architecture Flask + SQLite + JS ; validée contre le descriptif |
| Développement | Claude | « Écrire l'API Flask, la couche LLM avec anonymisation, validation JSON et gestion des erreurs » | Code relu, exécuté, adapté |
| Tests | Claude | « Écrire des tests pytest couvrant auth, CRUD, IA en mode démo et erreurs LLM » | 15 tests exécutés avec succès |
| Documentation | Claude | « Rédiger README et rapport technique » | Relu et complété |
| Déploiement | Claude | « Publier le code sur GitHub et déployer l'application sur Render » | Offre gratuite (`render.yaml`) ; site testé en ligne avec l'IA réelle |

## 8. Limites et évolutions
Export PDF via l'impression du navigateur ; SQLite non persistant sur l'offre gratuite ; pas de réinitialisation de mot de passe. Évolutions : export PDF serveur, plus de modèles de CV, lettre de motivation générée.
