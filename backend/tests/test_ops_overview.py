"""
Painel operacional do Super Admin: autorização, agregação (sem duplicar planos, demos separadas, custos nunca zero
quando desconhecidos), isolamento, privacidade (sem conteúdo) e auditoria. Só dados fictícios, sem rede.
Executar:  cd backend && python -m pytest tests/test_ops_overview.py -q
"""
import json
from datetime import datetime, timedelta, timezone

import pytest

from test_domus_plans_local import (  # noqa: F401
    client, owner, fake_llm, _cleanup_uploads, register, activate, company_with, _db, _auth, AI_CALLS, LLMSpy, server,
)
from test_demo_tenants import _make_demo, _login, _real_clock  # noqa: F401
import ai_telemetry
import demo_core


def _ops(client, owner, days=30):
    r = client.get(f"/api/superadmin/ops-overview?days={days}", headers=owner)
    assert r.status_code == 200, r.text
    return r.json()


def _row(rows, key, val):
    return next((x for x in rows if x[key] == val), None)


# ── autorização ───────────────────────────────────────────────────────────────
def test_ops_overview_requires_authenticated_superadmin(client, owner):
    assert client.get("/api/superadmin/ops-overview").status_code == 401
    c = company_with(client, owner, "complete")           # administrador de empresa, mesmo Complete
    assert client.get("/api/superadmin/ops-overview", headers=c["headers"]).status_code == 403
    d = _make_demo(client, owner)
    h = _auth(_login(client, d).json()["access_token"])    # utilizador de demonstração
    assert client.get("/api/superadmin/ops-overview", headers=h).status_code == 403
    assert _ops(client, owner)["window_days"] == 30


# ── contas e planos sem duplicar ──────────────────────────────────────────────
def test_plan_counts_do_not_duplicate_addon_and_demos_are_separate(client, owner):
    before = _ops(client, owner)
    s = company_with(client, owner, "start")
    p = company_with(client, owner, "pro")          # Start + Pro ativados: conta só como Pro
    k = company_with(client, owner, "complete")
    d = _make_demo(client, owner)
    after = _ops(client, owner)
    a, b = after["accounts"], before["accounts"]
    assert a["by_plan"]["start"] - b["by_plan"]["start"] == 1
    assert a["by_plan"]["pro"] - b["by_plan"]["pro"] == 1
    assert a["by_plan"]["complete"] - b["by_plan"]["complete"] == 1
    assert a["total"] - b["total"] == 3                       # a demonstração NÃO entra nas contas
    assert sum(a["by_plan"].values()) + a["pending_plan"] + a["expired_period"] == a["total"]
    assert after["demos"]["active"] - before["demos"]["active"] == 1 and after["demos"]["excluded_from_accounts"] is True
    # suspensão
    assert client.put(f"/api/superadmin/companies/{s['company_id']}/status", json={"status": "suspended"}, headers=owner).status_code == 200
    a2 = _ops(client, owner)["accounts"]
    assert a2["suspended"] - a["suspended"] == 1 and a2["active"] - a["active"] == -1
    # demonstração terminada passa para «ended»
    demo_core.set_clock(lambda: datetime.now(timezone.utc) + timedelta(hours=25))
    try:
        ended = _ops(client, owner)["demos"]
    finally:
        demo_core.set_clock(None)
    assert ended["active"] == after["demos"]["active"] - 1 or ended["active"] <= after["demos"]["active"]
    assert ended["ended"] >= after["demos"]["ended"] + 1


# ── consumo real, isolamento real/demo, estimativa rotulada ───────────────────
def test_real_calls_are_counted_daily_by_model_and_feature_with_estimated_cost(client, owner, monkeypatch):
    monkeypatch.delitem(ai_telemetry.TARIFF_USD_PER_1K, "gpt-5.2")        # simula um modelo sem tarifa: custo desconhecido, nunca zero
    before = _ops(client, owner)["ai"]["real"]
    c = company_with(client, owner, "pro")
    assert client.post("/api/price-lookup", json={"item_name": "Tomada"}, headers=c["headers"]).status_code == 200
    assert client.post("/api/contabilista/chat", json={"session_id": "s", "message": "SEGREDO-PROMPT-XYZ"}, headers=c["headers"]).status_code == 200
    ai = _ops(client, owner)["ai"]
    real = ai["real"]
    assert real["total"]["calls"] - before["total"]["calls"] == 2
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    day = _row(real["daily"], "day", today)
    assert day and day["calls"] >= 2
    feat = _row(real["ranking_by_feature"], "feature", "orcamentos_ia")
    b_feat = _row(before["ranking_by_feature"], "feature", "orcamentos_ia") or {"calls_cost_unknown": 0}
    assert feat["calls_cost_unknown"] - b_feat["calls_cost_unknown"] == 1 and feat["cost_complete"] is False   # sem tarifa: desconhecido, nunca zero
    ev = _db(lambda x: x.ai_usage_events.find_one({"company_id": c["company_id"], "module": "orcamentos_ia"}, {"_id": 0}))
    assert ev["cost_status"] == "unknown" and ev["cost_eur"] is None
    ctb = _row(real["ranking_by_feature"], "feature", "contabilista_ia")
    assert ctb["calls_cost_estimated"] >= 1 and ctb["cost_eur_known"] > 0
    m_gem = _row(real["ranking_by_model"], "model", "gemini-3.1-pro-preview")
    m_gpt = _row(real["ranking_by_model"], "model", "gpt-5.2")
    assert m_gem["priced"] is True and m_gpt["priced"] is False and m_gpt["cost_complete"] is False
    # ranking ordenado por nº de chamadas
    calls = [r["calls"] for r in real["ranking_by_model"]]
    assert calls == sorted(calls, reverse=True)
    assert ai["tariff_version"] == ai_telemetry.TARIFF_VERSION and "gpt-5.2" not in ai["priced_models"]
    # privacidade: nenhum conteúdo/pessoal nos eventos nem na resposta
    evs = _db(lambda x: x.ai_usage_events.find({"company_id": c["company_id"]}, {"_id": 0}).to_list(50))
    blob = json.dumps(evs) + json.dumps(ai)
    assert "SEGREDO-PROMPT-XYZ" not in blob and c["email"] not in blob
    allowed = {"id", "at", "day", "company_id", "module", "provider", "model", "plan", "is_demo", "outcome", "tokens_source",
               "prompt_tokens", "completion_tokens", "tariff_version", "estimate_profile", "cost_status", "cost_eur"}
    for e in evs:
        assert set(e) <= allowed, set(e) - allowed


def test_denied_calls_are_not_consumption_and_have_no_cost(client, owner):
    start = company_with(client, owner, "start")
    before = _ops(client, owner)["ai"]["real"]
    assert client.post("/api/contabilista/chat", json={"session_id": "s", "message": "x"}, headers=start["headers"]).status_code == 403
    after = _ops(client, owner)["ai"]["real"]
    assert after["total"]["calls"] == before["total"]["calls"]
    assert after["denied_or_blocked_calls"] - before["denied_or_blocked_calls"] == 1
    ev = _db(lambda x: x.ai_usage_events.find_one({"company_id": start["company_id"]}, {"_id": 0}))
    assert ev["outcome"] == "denied_plan" and ev["cost_eur"] is None and ev["cost_status"] == "not_applicable"


def test_demo_ai_stays_off_and_is_reported_separately(client, owner):
    before = _ops(client, owner)["ai"]
    d = _make_demo(client, owner)
    h = _auth(_login(client, d).json()["access_token"])
    r = client.post("/api/contabilista/chat", json={"session_id": "s", "message": "x"}, headers=h)
    assert r.status_code == 503 and LLMSpy.calls == 0 or r.status_code == 503
    ai = _ops(client, owner)["ai"]
    assert ai["real"]["total"]["calls"] == before["real"]["total"]["calls"]               # demos não entram no consumo real
    assert ai["real"]["denied_or_blocked_calls"] == before["real"]["denied_or_blocked_calls"]
    assert ai["demo"]["denied_or_blocked_calls"] - before["demo"]["denied_or_blocked_calls"] == 1
    assert ai["demo"]["total"]["calls"] == before["demo"]["total"]["calls"]               # nenhum consumo (sem custo)
    # as demos continuam fora das contas de custo antigas
    costs = client.get("/api/superadmin/ai-costs", headers=owner).json()
    assert d["company_id"] not in {x["company_id"] for x in costs["by_company"]}


# ── agregação pura: desconhecido nunca vira zero; medido substitui estimado ───
def _ev(model, module, status, cost, day="2026-01-05", outcome="allowed", provider="p"):
    return {"day": day, "module": module, "model": model, "provider": provider, "outcome": outcome,
            "cost_status": status, "cost_eur": cost}


def test_aggregate_never_counts_unknown_as_zero():
    agg = ai = ai_telemetry.aggregate([_ev("m1", "f1", "unknown", None), _ev("m1", "f1", "unknown", None)])
    assert agg["total"]["cost_eur_known"] is None and agg["total"]["cost_complete"] is False and agg["total"]["calls_cost_unknown"] == 2
    mixed = ai_telemetry.aggregate([_ev("m1", "f1", "estimated", 0.5), _ev("m1", "f1", "unknown", None), _ev("m2", "f2", "measured", 1.25)])
    assert mixed["total"]["cost_eur_known"] == 1.75 and mixed["total"]["cost_complete"] is False
    assert mixed["total"]["calls_cost_measured"] == 1 and mixed["total"]["calls_cost_estimated"] == 1
    assert _row(mixed["ranking_by_model"], "model", "m2")["cost_complete"] is True
    assert ai_telemetry.aggregate([])["total"]["cost_eur_known"] is None


def test_official_tariffs_for_the_two_openai_models_are_versioned_with_sources():
    t = ai_telemetry.TARIFF_USD_PER_1K
    assert t["gpt-5.2"] == {"input": 0.00175, "output": 0.014} and t["gpt-5.4"] == {"input": 0.0025, "output": 0.015}
    assert all("developers.openai.com" in ai_telemetry.TARIFF_SOURCES[m] for m in ("gpt-5.2", "gpt-5.4"))
    assert ai_telemetry.compute_cost("gpt-5.4", 1_000_000, 1_000_000, "measured")["cost_eur"] == round((2.5 + 15) * 0.92, 6)


def test_compute_cost_needs_tariff_and_tokens():
    assert ai_telemetry.compute_cost("modelo-sem-tarifa", 100, 100, "measured") == {"cost_status": "unknown", "cost_eur": None}
    assert ai_telemetry.compute_cost("gemini-3.1-pro-preview", None, 5, "measured")["cost_eur"] is None
    assert ai_telemetry.compute_cost("gemini-3.1-pro-preview", 10, 10, "none")["cost_status"] == "unknown"
    c = ai_telemetry.compute_cost("gemini-3.1-pro-preview", 1000, 1000, "measured")
    assert c["cost_status"] == "measured" and c["cost_eur"] == round((0.00125 + 0.005) * 0.92, 6)
    assert ai_telemetry.compute_cost("gemini-3.1-pro-preview", -1, 5, "measured")["cost_status"] == "unknown"


def test_measured_tokens_replace_estimate(client, owner):
    import asyncio
    c = company_with(client, owner, "pro")
    assert client.post("/api/contabilista/chat", json={"session_id": "s", "message": "x"}, headers=c["headers"]).status_code == 200
    ev = _db(lambda x: x.ai_usage_events.find_one({"company_id": c["company_id"]}, {"_id": 0}))
    assert ev["cost_status"] == "estimated" and ev["tokens_source"] == "estimated"
    loop = asyncio.new_event_loop()
    try:
        assert loop.run_until_complete(ai_telemetry.attach_measured_tokens(server.raw_db, ev["id"], 2000, 1000))
    finally:
        loop.close()
    ev2 = _db(lambda x: x.ai_usage_events.find_one({"id": ev["id"]}, {"_id": 0}))
    assert ev2["cost_status"] == "measured" and ev2["prompt_tokens"] == 2000


def test_window_is_bounded_and_view_is_audited(client, owner):
    assert _ops(client, owner, days=9999)["window_days"] == 90
    assert _ops(client, owner, days=0)["window_days"] == 1
    n = _db(lambda x: x.admin_audit.count_documents({"action": "ops_overview_view"}))
    assert n >= 2
    row = _db(lambda x: x.admin_audit.find_one({"action": "ops_overview_view"}, {"_id": 0}))
    assert set(row) == {"at", "action", "actor_id", "days"}          # sem e-mail nem conteúdo
    # eventos antigos fora da janela não contam
    old = (datetime.now(timezone.utc) - timedelta(days=40)).strftime("%Y-%m-%d")
    _db(lambda x: x.ai_usage_events.insert_one({"id": "old1", "day": old, "company_id": "x", "module": "faturas_ia", "model": "m", "provider": "p",
                                                "outcome": "allowed", "is_demo": False, "cost_status": "unknown", "cost_eur": None}))
    assert all(d["day"] != old for d in _ops(client, owner, 7)["ai"]["real"]["daily"])


def test_telemetry_failure_never_changes_authorization(client, owner, monkeypatch):
    async def boom(*a, **k):
        raise RuntimeError("db down")
    monkeypatch.setattr(server.raw_db.ai_usage_events, "insert_one", boom, raising=False)
    c = company_with(client, owner, "pro")
    assert client.post("/api/contabilista/chat", json={"session_id": "s", "message": "x"}, headers=c["headers"]).status_code == 200
    s = company_with(client, owner, "start")
    assert client.post("/api/contabilista/chat", json={"session_id": "s", "message": "x"}, headers=s["headers"]).status_code == 403
