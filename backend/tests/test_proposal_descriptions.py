"""
Descrição da proposta: neutra para outros sectores, explícita quando definida, elétrica só com empresa E serviço elétricos, sem garantia inventada.
Cobre também a página pública de assinatura (dados que o cliente vê) sem enviar nada. Só dados fictícios.
Executar:  cd backend && python -m pytest tests/test_proposal_descriptions.py -q
"""
import uuid
import pytest

from test_domus_plans_local import (  # noqa: F401
    client, owner, fake_llm, _cleanup_uploads, register, activate, _db, _auth, server,
)
from test_demo_tenants import _make_demo, _login, _real_clock  # noqa: F401

NEUTRAL = "Proposta de serviços. Valores em euros, IVA não incluído."
ELECTRIC = "Proposta de serviços elétricos e de telecomunicações. Garantia de 2 anos sobre mão de obra e materiais fornecidos. Valores em euros, IVA não incluído."


def _company(client, owner, activities):
    email = f"prop-{uuid.uuid4().hex[:6]}@example.test"
    r = client.post("/api/auth/register", json={"name": "Resp Fictício", "email": email, "password": "segredo123",
                    "company_name": "Empresa Fictícia", "activities": activities}); client.cookies.clear()
    assert r.status_code == 200, r.text
    assert activate(client, owner, r.json()["company_id"], "start").status_code == 200
    return _auth(r.json()["access_token"]), r.json()["company_id"]


def _proposals(client, h, items, **extra):
    b = client.post("/api/budgets", json={"title": "Obra fictícia", "client_name": "Cliente Fictício", "items": items, **extra}, headers=h)
    assert b.status_code == 200, b.text
    r = client.post(f"/api/budgets/{b.json()['id']}/generate-proposals", headers=h)
    assert r.status_code == 200, r.text
    return r.json()


PAINT = [{"category": "Pintura", "name": "Pintura de sala", "unit": "m²", "quantity": 20, "unit_cost": 4, "margin": 1.0}]
ELEC = [{"category": "Cabos & Condutores", "name": "Cabo H07V-U 2.5", "unit": "m", "quantity": 50, "unit_cost": 1, "margin": 0.6}]


def test_painting_company_and_service_get_neutral_text_without_invented_warranty(client, owner):
    h, _ = _company(client, owner, ["pintura"])
    props = _proposals(client, h, PAINT)
    assert len(props) == 3 and all(p["description"] == NEUTRAL for p in props)
    assert all("elétric" not in p["description"] and "Garantia" not in p["description"] for p in props)


def test_electric_company_with_electric_service_keeps_the_historic_text(client, owner):
    h, _ = _company(client, owner, ["eletricidade"])
    assert all(p["description"] == ELECTRIC for p in _proposals(client, h, ELEC))


def test_electric_company_with_a_non_electric_service_is_neutral(client, owner):
    h, _ = _company(client, owner, ["eletricidade"])
    assert all(p["description"] == NEUTRAL for p in _proposals(client, h, PAINT))          # «Pintura de sala» numa empresa elétrica
    assert all(p["description"] == NEUTRAL for p in _proposals(client, h, []))              # sem linhas: nada a suportar


def test_non_electric_company_with_electric_looking_items_stays_neutral(client, owner):
    h, _ = _company(client, owner, ["pintura"])
    assert all(p["description"] == NEUTRAL for p in _proposals(client, h, ELEC))


def test_explicit_description_is_preserved(client, owner):
    from server import _proposal_description_for
    import asyncio
    loop = asyncio.new_event_loop()
    try:
        out = loop.run_until_complete(_proposal_description_for({"company_id": None}, {"proposal_description": "Texto explícito da empresa.", "items": ELEC}))
    finally:
        loop.close()
    assert out == "Texto explícito da empresa."


def test_company_without_configured_activities_is_never_presumed_electric(client, owner):
    h, cid = _company(client, owner, ["pintura"])
    _db(lambda x: x.companies.update_one({"id": cid}, {"$set": {"activities": []}}))
    assert all(p["description"] == NEUTRAL for p in _proposals(client, h, ELEC))
    assert client.get("/api/proposal-settings", headers=h).json()["company_info"]["subtitle"] == ""


def test_demo_company_is_neutral_so_a_painting_demo_never_says_electric(client, owner):
    d = _make_demo(client, owner)
    assert _db(lambda x: x.companies.find_one({"id": d["company_id"]}))["activities"] == ["outra"]
    h = _auth(_login(client, d).json()["access_token"])
    props = _proposals(client, h, PAINT)
    assert all(p["description"] == NEUTRAL for p in props)
    sp = client.get("/api/proposal-settings", headers=h).json()
    assert sp["warranty_text"] == "" and sp["company_info"]["subtitle"] == ""
    # guardar definições sem garantia explícita não a inventa
    assert client.put("/api/proposal-settings", json={"validity_days": 15}, headers=h).status_code == 200
    assert client.get("/api/proposal-settings", headers=h).json()["warranty_text"] == ""
    assert client.put("/api/proposal-settings", json={"warranty_text": "Garantia de 6 meses (definida pela empresa)"}, headers=h).status_code == 200
    assert client.get("/api/proposal-settings", headers=h).json()["warranty_text"].startswith("Garantia de 6 meses")


def test_signature_link_shows_the_same_description_and_sends_nothing(client, owner, monkeypatch):
    sent = []
    import service_orders
    monkeypatch.setattr(service_orders, "send_email_raw", lambda *a, **k: sent.append(a), raising=False)
    h, _ = _company(client, owner, ["pintura"])
    props = _proposals(client, h, PAINT)
    link = client.post(f"/api/proposals/{props[0]['id']}/sign-link", json={}, headers=h)
    assert link.status_code == 200, link.text
    token = link.json().get("token") or link.json().get("url", "").rstrip("/").split("/")[-1]
    pub = client.get(f"/api/public/proposal/{token}", headers={"x-forwarded-for": "10.9.8.7"})
    assert pub.status_code == 200, pub.text
    body = pub.json(); prop = body.get("proposal") or body
    assert prop["description"] == NEUTRAL and "elétric" not in str(prop)
    assert sent == []
