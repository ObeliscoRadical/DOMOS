"""
Testes de Faturação & Assinaturas Stripe (DOMOS SaaS)
"""
import pytest
from fastapi.testclient import TestClient


def test_billing_plans_structure():
    from billing import PLANS
    assert "starter" in PLANS
    assert "pro" in PLANS
    assert "enterprise" in PLANS

    assert PLANS["starter"]["price_monthly"] == 29.0
    assert PLANS["pro"]["price_monthly"] == 79.0
    assert PLANS["enterprise"]["price_monthly"] == 199.0

    assert PLANS["starter"]["limits"]["max_users"] == 2
    assert PLANS["pro"]["limits"]["max_users"] == 10
    assert PLANS["enterprise"]["limits"]["max_users"] == 9999
