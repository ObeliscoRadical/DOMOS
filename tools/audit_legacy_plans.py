#!/usr/bin/env python3
"""
Auditoria AGREGADA e SOMENTE LEITURA dos planos/subscrições existentes (antes de qualquer deploy do modelo Start/Pro/Complete).

• Só lê: usa apenas ``find``/``count``/``aggregate`` (um teste garante que não há operações de escrita no código).
• Saída: contagens por categoria. Sem nomes, e-mails, NIF, ids de empresa, URLs, chaves ou segredos.
  Estados/planos fora da lista conhecida aparecem como «outro» (nunca o valor bruto). Categorias com menos de
  ``--min-bucket`` empresas (por omissão 1 = tudo visível; use 3+ se partilhar o resultado) aparecem como «<N».
• Não grava ficheiros. A ligação vem de MONGO_URL / DB_NAME do SEU ambiente (nunca impressas, nunca em argumentos).

Uso (numa cópia limpa do repositório, com um utilizador/URL de LEITURA se possível):
    MONGO_URL=... DB_NAME=... python tools/audit_legacy_plans.py [--json] [--min-bucket 3]
Cada empresa é classificada com a MESMA regra do servidor (``entitlements.resolve_effective_plan``) e com a porta do Start
(``companies.is_default`` ou plano ativado). NADA é ativado nem alterado: este relatório serve para decidir a política de transição.
"""
import argparse
import json
import os
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "backend"))
from entitlements import PLAN_ALIASES, resolve_effective_plan  # noqa: E402

KNOWN_STATUS = {"active", "trialing", "expired", "pending_plan", "past_due", "canceled", "cancelled", "incomplete",
                "incomplete_expired", "unpaid", "paused", "suspended", "inactive"}
KNOWN_COMPANY_STATUS = {"active", "pending_plan", "suspended", "inactive", "blocked", "trial"}


def _safe(value, known, empty="vazio"):
    if value in (None, ""):
        return empty
    v = str(value).strip().lower()
    return v if v in known else "outro"


def classify(company: dict) -> dict:
    sub = company.get("subscription")
    eff = resolve_effective_plan(sub if isinstance(sub, dict) else None)
    sub = sub if isinstance(sub, dict) else {}
    is_default = bool(company.get("is_default"))
    plan_raw = _safe(sub.get("plan"), set(PLAN_ALIASES) | {"free", "trial"}, empty="sem_plano")
    status = _safe(sub.get("status"), KNOWN_STATUS, empty="sem_estado")
    if not isinstance(company.get("subscription"), dict):
        outcome = "sem_subscricao"
    elif not eff["activated"]:
        outcome = "nao_ativado"
    elif eff["plan"] == "start" and eff["stored_plan"] == "start":
        outcome = "start_ativo"
    elif eff["expired"]:
        outcome = "pago_sem_validade_ou_expirado__acesso_start"
    else:
        outcome = f"pago_valido__{eff['plan']}"
    blocked = (not eff["activated"]) and not is_default
    stripe_traces = any("stripe" in str(k).lower() for k in sub.keys())
    return {"outcome": outcome, "plan_raw": plan_raw, "status": status, "is_default": is_default,
            "start_gate_blocks": blocked, "stripe_traces": stripe_traces,
            "company_status": _safe(company.get("status"), KNOWN_COMPANY_STATUS, empty="sem_estado")}


def audit(db) -> dict:
    """``db``: base PyMongo (ou mongomock). Lê só os campos necessários (projeção), nunca dados pessoais."""
    proj = {"_id": 0, "subscription": 1, "is_default": 1, "status": 1}
    total = 0
    c_outcome, c_plan_status, c_gate, c_company, c_traces = Counter(), Counter(), Counter(), Counter(), Counter()
    for company in db.companies.find({}, proj):
        total += 1
        k = classify(company)
        c_outcome[k["outcome"]] += 1
        c_plan_status[f"{k['plan_raw']} / {k['status']}"] += 1
        c_gate["bloqueada_pelo_start_gate" if k["start_gate_blocks"] else "com_acesso_ou_empresa_padrao"] += 1
        c_company[k["company_status"]] += 1
        if k["stripe_traces"]:
            c_traces["subscription_com_campos_stripe"] += 1
    return {"total_empresas": total, "por_resultado": dict(c_outcome), "por_plano_e_estado": dict(c_plan_status),
            "start_gate": dict(c_gate), "estado_da_empresa": dict(c_company), "rastos_stripe": dict(c_traces),
            "nota": "Somente leitura. Nenhuma empresa foi alterada nem ativada."}


def suppress(report: dict, min_bucket: int) -> dict:
    if min_bucket <= 1:
        return report
    out = {}
    for k, v in report.items():
        out[k] = {n: (c if c >= min_bucket else f"<{min_bucket}") for n, c in v.items()} if isinstance(v, dict) and k != "nota" else v
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[1])
    ap.add_argument("--json", action="store_true", help="saída em JSON")
    ap.add_argument("--min-bucket", type=int, default=1, help="esconde contagens inferiores (ex.: 3)")
    a = ap.parse_args(argv)
    url, name = os.environ.get("MONGO_URL"), os.environ.get("DB_NAME")
    if not url or not name:
        print("Defina MONGO_URL e DB_NAME no seu ambiente (não são impressos).", file=sys.stderr)
        return 2
    from pymongo import MongoClient
    client = MongoClient(url, serverSelectionTimeoutMS=8000, appname="domus-audit-readonly")
    try:
        report = suppress(audit(client[name]), a.min_bucket)
    except Exception as e:   # nunca imprimir a mensagem (pode conter o URL de ligação)
        print(f"Falha ao ler a base de dados ({type(e).__name__}).", file=sys.stderr)
        return 1
    finally:
        client.close()
    if a.json:
        print(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True))
    else:
        print(f"Empresas: {report['total_empresas']}")
        for sec in ("por_resultado", "start_gate", "por_plano_e_estado", "estado_da_empresa", "rastos_stripe"):
            print(f"\n{sec}:")
            for n, c in sorted(report[sec].items()):
                print(f"  {n}: {c}")
        print("\n" + report["nota"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
