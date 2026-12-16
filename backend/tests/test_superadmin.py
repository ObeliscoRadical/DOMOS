"""
Super Admin = privilégio persistido; nunca deduzido do e-mail. (Ver também test_domus_plans_local.py.)
"""
from superadmin import is_superadmin_user, reserved_superadmin_emails


def test_is_superadmin_verification():
    assert is_superadmin_user({"email": "cliente@empresa.pt", "role": "user"}) is False
    assert is_superadmin_user({"email": "gerente@construcao.pt", "role": "admin", "is_superadmin": False}) is False
    # Superadmin só por flag persistida ou papel reservado
    assert is_superadmin_user({"email": "custom@x.pt", "is_superadmin": True}) is True
    assert is_superadmin_user({"email": "custom@x.pt", "role": "superadmin"}) is True
    # E-mails "parecidos" ou até reservados NÃO bastam sem a flag persistida
    for email in ("admin@domos.pt", "admin@obelisco.pt", "diego@obeliscoradical.pt", "admin.x@gmail.com", "domos@x.pt"):
        assert is_superadmin_user({"email": email, "role": "admin"}) is False
    assert reserved_superadmin_emails() == set() or all("@" in e for e in reserved_superadmin_emails())
