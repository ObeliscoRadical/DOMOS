"""
Modelo comercial Domus: Start 15,90 € (uma vez) · Pro 14,90 € / 30 dias · Complete 29,90 € / 30 dias.
Sem renovação automática. (Testes unitários, sem rede nem Stripe.)
"""
from billing import public_plans
from entitlements import PLANS_METADATA


def test_billing_plans_structure():
    plans = {p["id"]: p for p in public_plans()}
    assert list(plans) == ["start", "pro", "complete"]
    assert plans["start"]["price"] == 15.90 and plans["start"]["billing"] == "one_time"
    assert plans["pro"]["price"] == 14.90 and plans["pro"]["duration_days"] == 30
    assert plans["complete"]["price"] == 29.90 and plans["complete"]["duration_days"] == 30
    assert all(p["auto_renew"] is False for p in plans.values())
    assert plans["start"]["ai_modules_count"] == 0
    assert plans["pro"]["ai_modules_count"] == 4
    assert plans["complete"]["ai_modules_count"] == 8
    assert PLANS_METADATA["start"]["ai_modules"] == []
