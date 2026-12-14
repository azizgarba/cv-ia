import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
os.environ["LLM_PROVIDER"] = "mock"

import app as appmod  # noqa: E402
import llm  # noqa: E402


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(appmod, "DB_PATH", str(tmp_path / "t.db"))
    appmod.app.config["TESTING"] = True
    with appmod.app.test_client() as c:
        yield c


def signup(c, email="a@b.com"):
    return c.post("/api/register", json={"email": email, "password": "secret1"})


def test_auth_flow(client):
    assert client.get("/api/me").get_json()["authenticated"] is False
    assert signup(client).status_code == 200
    assert signup(client).status_code == 409
    client.post("/api/logout")
    assert client.post("/api/login", json={"email": "a@b.com", "password": "bad"}).status_code == 401
    assert client.post("/api/login", json={"email": "a@b.com", "password": "secret1"}).status_code == 200


def test_requires_login(client):
    assert client.put("/api/profile", json={}).status_code == 401
    assert client.post("/api/ai/summary").status_code == 401
    assert client.get("/cv").status_code == 401


def test_crud_and_isolation(client):
    signup(client)
    r = client.post("/api/experiences", json={"title": "Livreur", "description": "Livraison\nRelation client"})
    eid = r.get_json()["id"]
    client.post("/api/skills", json={"name": "Python"})
    assert client.post("/api/experiences", json={"title": ""}).status_code == 400
    prof = client.get("/api/me").get_json()["profile"]
    assert len(prof["experiences"]) == 1 and prof["skills"][0]["name"] == "Python"
    # un autre utilisateur ne peut pas supprimer/modifier
    other = appmod.app.test_client()
    other.post("/api/register", json={"email": "c@d.com", "password": "secret1"})
    other.delete(f"/api/experiences/{eid}")
    assert len(client.get("/api/me").get_json()["profile"]["experiences"]) == 1
    client.delete(f"/api/experiences/{eid}")
    assert client.get("/api/me").get_json()["profile"]["experiences"] == []


def test_ai_endpoints_demo_mode(client):
    signup(client)
    assert client.post("/api/ai/summary").status_code == 400  # profil vide
    client.put("/api/profile", json={"headline": "Dev web"})
    client.post("/api/skills", json={"name": "Python"})
    e = client.post("/api/experiences", json={"title": "Stage", "description": "Création d'API. Tests unitaires"})
    r = client.post("/api/ai/summary").get_json()
    assert r["mode"] == "demo" and r["resume"]
    r = client.post(f"/api/ai/rephrase/{e.get_json()['id']}").get_json()
    assert len(r["puces"]) >= 1
    r = client.post("/api/ai/match", json={"offer": "Nous cherchons un développeur Python pour notre équipe."}).get_json()
    assert 0 <= r["score"] <= 100
    assert client.post("/api/ai/match", json={"offer": "court"}).status_code == 400


def test_cv_render_escapes_html(client):
    signup(client)
    client.put("/api/profile", json={"full_name": "<script>alert(1)</script>"})
    html = client.get("/cv").get_data(as_text=True)
    assert "<script>alert(1)</script>" not in html


def test_scrub_removes_personal_data():
    t = llm.scrub("Écrire à jean@x.fr ou +216 22 333 444, voir https://site.com")
    assert "@" not in t and "216" not in t and "http" not in t


def test_extract_json_and_validation():
    assert llm.extract_json('texte ```json\n{"a": 1}\n``` fin') == {"a": 1}
    with pytest.raises(llm.LLMError):
        llm.extract_json("pas de json")
    with pytest.raises(llm.LLMError):
        llm._clean_str(123, 10)


def test_llm_errors_are_reported(client, monkeypatch):
    signup(client)
    client.put("/api/profile", json={"headline": "Dev"})
    monkeypatch.setenv("LLM_PROVIDER", "anthropic")
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    r = client.post("/api/ai/summary")
    assert r.status_code == 503 and "absente" in r.get_json()["error"]

    class Resp:
        status_code = 429
    monkeypatch.setenv("ANTHROPIC_API_KEY", "k")
    monkeypatch.setattr(llm.requests, "post", lambda *a, **k: Resp())
    r = client.post("/api/ai/summary")
    assert r.status_code == 429

    def boom(*a, **k):
        raise llm.requests.Timeout()
    monkeypatch.setattr(llm.requests, "post", boom)
    assert client.post("/api/ai/summary").status_code == 504


def test_llm_json_is_validated(client, monkeypatch):
    signup(client)
    client.put("/api/profile", json={"headline": "Dev"})
    monkeypatch.setenv("LLM_PROVIDER", "anthropic")
    monkeypatch.setattr(llm, "_call_anthropic", lambda s, u: '{"resume": 42, "mots_cles": []}')
    assert client.post("/api/ai/summary").status_code == 502
    monkeypatch.setattr(llm, "_call_anthropic", lambda s, u: 'Voici : {"resume": "Bon profil.", "mots_cles": ["a"]}')
    r = client.post("/api/ai/summary").get_json()
    assert r["resume"] == "Bon profil." and r["mode"] == "anthropic"


def test_scrub_keeps_dates_and_amounts():
    for text in ["Stage de 2020 - 2023", "Période 2021-2024", "Budget de 10 000 000 DT"]:
        assert llm.scrub(text) == text
    for phone in ["22 333 444", "+216 22 333 444", "06 12 34 56 78", "98765432"]:
        assert llm.scrub(f"Contact {phone}.") == "Contact [tel]."


def test_no_personal_data_is_sent_to_llm(client, monkeypatch):
    signup(client, "sami.trabelsi@example.com")
    client.put("/api/profile", json={"full_name": "Sami Trabelsi", "city": "Ariana",
                                     "headline": "Dev - sami.trabelsi@example.com"})
    eid = client.post("/api/experiences", json={
        "title": "Stage", "description": "Sami a livré à 12 rue de Carthage, Ariana. Suivi par Mme Leila Haddad"
    }).get_json()["id"]
    client.post("/api/skills", json={"name": "Tel 22 333 444"})
    sent = []

    def fake(system, user):
        sent.append(user)
        return '{"resume": "ok", "mots_cles": [], "puces": ["ok"], "score": 1}'

    monkeypatch.setenv("LLM_PROVIDER", "groq")
    monkeypatch.setattr(llm, "_call_groq", fake)
    client.post("/api/ai/summary")
    client.post(f"/api/ai/rephrase/{eid}")
    client.post("/api/ai/match", json={"offer": "Offre Python. Contact : Sami Trabelsi, 22 333 444, merci."})
    assert len(sent) == 3
    for secret in ["Sami", "Trabelsi", "Ariana", "Carthage", "Leila", "Haddad", "22 333 444", "@"]:
        assert not any(secret in message for message in sent), secret


def test_session_of_deleted_account_is_rejected(client, monkeypatch, tmp_path):
    signup(client)
    monkeypatch.setattr(appmod, "DB_PATH", str(tmp_path / "reset.db"))
    assert client.get("/api/me").get_json()["authenticated"] is False
    assert client.get("/cv").status_code == 401


def test_reused_id_does_not_open_another_account(client, monkeypatch, tmp_path):
    signup(client)
    monkeypatch.setattr(appmod, "DB_PATH", str(tmp_path / "reset.db"))
    signup(appmod.app.test_client(), "other@x.com")  # reçoit le même id
    assert client.get("/cv").status_code == 401


def test_demo_score_uses_whole_words():
    profile = {"skills": [{"name": "C"}, {"name": "R"}], "experiences": []}
    assert llm.match_offer(profile, "Nous cherchons un cuisinier pour notre restaurant.")[0]["score"] == 0
    assert llm.match_offer(profile, "Développeur C embarqué recherché rapidement.")[0]["score"] == 50


def test_groq_request_format(monkeypatch):
    seen = {}

    class Resp:
        status_code = 200

        def json(self):
            return {"choices": [{"message": {"content": '{"puces": ["Ok"]}'}}]}

    def post(url, **kwargs):
        seen.update(url=url, **kwargs)
        return Resp()

    monkeypatch.setenv("LLM_PROVIDER", "groq")
    monkeypatch.setenv("GROQ_API_KEY", "k")
    monkeypatch.setattr(llm.requests, "post", post)
    assert llm.rephrase_experience("Dev", "Code") == ({"puces": ["Ok"]}, "groq")
    assert seen["url"].startswith("https://api.groq.com/")
    assert seen["json"]["response_format"] == {"type": "json_object"}
