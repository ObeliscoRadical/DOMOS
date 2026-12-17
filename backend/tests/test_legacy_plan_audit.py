"""A auditoria de planos legados: agregada, sem dados pessoais, sem escrita."""
import json, os, re, sys, subprocess
from pathlib import Path
import pytest
from mongomock import MongoClient

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools")); sys.path.insert(0, str(ROOT / "backend"))
import audit_legacy_plans as A  # noqa: E402

SECRETISH = re.compile(r"(sk|rk|pk|whsec)_[A-Za-z0-9]|@|mongodb|https?://")


def _db():
    db = MongoClient()["t"]
    docs = [
        {"id": "SEGREDO-ID-1", "name": "Empresa Ana Silva LDA", "email": "ana@example.test", "nif": "123456789", "is_default": True},
        {"id": "i2", "name": "N2", "subscription": {"plan": None, "status": "pending_plan"}},
        {"id": "i3", "name": "N3", "subscription": {"plan": "pro", "status": "past_due", "stripe_customer_id": "cus_X", "current_period_end": "2099-01-01T00:00:00+00:00"}},
        {"id": "i4", "name": "N4", "subscription": {"plan": "enterprise", "status": "canceled"}},
        {"id": "i5", "name": "N5", "subscription": {"plan": "professional", "status": "active"}},
        {"id": "i6", "name": "N6", "subscription": {"plan": "pro", "status": "active", "current_period_end": "2099-01-01T00:00:00+00:00"}},
        {"id": "i7", "name": "N7", "subscription": {"plan": "starter", "status": "active"}},
        {"id": "i8", "name": "N8", "subscription": {"plan": "plano-estranho@x.test", "status": "estado https://x"}},
    ]
    db.companies.insert_many(docs)
    return db, docs


def test_audit_counts_match_server_rules_and_leak_nothing():
    db, _ = _db()
    r = A.audit(db)
    assert r["total_empresas"] == 8
    assert r["por_resultado"] == {"sem_subscricao": 1, "nao_ativado": 4, "pago_sem_validade_ou_expirado__acesso_start": 1,
                                  "pago_valido__pro": 1, "start_ativo": 1}
    # empresa padrão sem subscrição NÃO é bloqueada; as outras 4 não ativadas são-no
    assert r["start_gate"] == {"com_acesso_ou_empresa_padrao": 4, "bloqueada_pelo_start_gate": 4}
    assert r["rastos_stripe"] == {"subscription_com_campos_stripe": 1}
    txt = json.dumps(r, ensure_ascii=False)
    assert not SECRETISH.search(txt) and "Ana" not in txt and "SEGREDO" not in txt and "123456789" not in txt and "cus_X" not in txt
    assert "outro / outro" in r["por_plano_e_estado"]       # valores desconhecidos nunca aparecem em bruto


def test_audit_never_modifies_data():
    db, docs = _db()
    before = list(db.companies.find({}))
    A.audit(db)
    assert list(db.companies.find({})) == before


def test_audit_source_has_no_write_operations():
    src = (ROOT / "tools" / "audit_legacy_plans.py").read_text()
    code = "\n".join(l for l in src.splitlines() if not l.strip().startswith("#"))
    for op in ("insert_", "update_", "delete_", "replace_", "drop", "bulk_write", "create_index", "$set", "$unset", "save("):
        assert op not in code.replace("insert_default", ""), op
    assert "find(" in code


def test_min_bucket_suppresses_small_counts():
    db, _ = _db()
    s = A.suppress(A.audit(db), 3)
    assert all(v == "<3" or v >= 3 for v in s["por_resultado"].values())


def test_cli_requires_env_and_prints_no_connection_info(tmp_path):
    env = {k: v for k, v in os.environ.items() if k not in ("MONGO_URL", "DB_NAME")}
    r = subprocess.run([sys.executable, str(ROOT / "tools" / "audit_legacy_plans.py")], env=env, capture_output=True, text=True)
    assert r.returncode == 2
    env2 = dict(env, MONGO_URL="mongodb://user:pass-SECRET@127.0.0.1:1/x?serverSelectionTimeoutMS=300", DB_NAME="x")
    r = subprocess.run([sys.executable, str(ROOT / "tools" / "audit_legacy_plans.py")], env=env2, capture_output=True, text=True, timeout=60)
    assert r.returncode == 1 and "SECRET" not in r.stdout + r.stderr and "127.0.0.1" not in r.stdout + r.stderr
