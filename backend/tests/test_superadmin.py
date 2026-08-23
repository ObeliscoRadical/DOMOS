"""
Testes do Módulo Super Admin / Master SaaS Backoffice
"""
import pytest
from superadmin import is_superadmin_user, SUPERADMIN_EMAILS


def test_is_superadmin_verification():
    # Regular user
    assert is_superadmin_user({"email": "cliente@empresa.pt", "role": "user"}) is False
    assert is_superadmin_user({"email": "gerente@construcao.pt", "role": "admin", "is_superadmin": False}) is False

    # Superadmin by flag
    assert is_superadmin_user({"email": "custom@admin.pt", "is_superadmin": True}) is True
    assert is_superadmin_user({"email": "custom@admin.pt", "role": "superadmin"}) is True

    # Superadmin by master email
    assert is_superadmin_user({"email": "admin@domos.pt", "role": "admin"}) is True
    assert is_superadmin_user({"email": "admin@obelisco.pt", "role": "admin"}) is True
