"""
Configuração explícita do Stripe e do lançamento de pagamentos (servidor).

• STRIPE_MODE        = "test" | "live"  (OBRIGATÓRIA e explícita; sem ela nada do Stripe funciona — nunca se deduz da chave)
• chave              : sk_/rk_ + test_/live_ tem de coincidir com STRIPE_MODE (senão configuração inválida)
• STRIPE_WEBHOOK_SECRET : whsec_ do endpoint desse mesmo modo
• CHECKOUT_ENABLED   = "true" | "1"  → abre NOVAS compras. Desligada por omissão. Não afeta confirmação (webhook),
                       reconciliação, verificação, cancelamento nem expiração de pagamentos já iniciados.
Eventos e sessões do Stripe cujo ``livemode`` não corresponda ao STRIPE_MODE são recusados/ignorados como prova.
"""
import os

TRUE_VALUES = ("true", "1")


def stripe_key() -> str:
    return os.environ.get("STRIPE_SECRET_KEY", "")


def webhook_secret() -> str:
    return os.environ.get("STRIPE_WEBHOOK_SECRET", "")


def configured_mode() -> str:
    v = (os.environ.get("STRIPE_MODE") or "").strip().lower()
    return v if v in ("test", "live") else ""


def key_mode(key: str = None) -> str:
    k = stripe_key() if key is None else key
    if k.startswith(("sk_test_", "rk_test_")):
        return "test"
    if k.startswith(("sk_live_", "rk_live_")):
        return "live"
    return ""


def config_valid() -> bool:
    """Chave + segredo do webhook presentes, modo explícito e chave coerente com o modo."""
    m = configured_mode()
    return bool(m and webhook_secret() and stripe_key() and key_mode() == m)


def new_checkouts_open() -> bool:
    """Só esta função decide abrir NOVOS checkouts."""
    flag = (os.environ.get("CHECKOUT_ENABLED") or "").strip().lower() in TRUE_VALUES
    return flag and config_valid()


def expected_livemode():
    m = configured_mode()
    return None if not m else (m == "live")


def livemode_ok(obj) -> bool:
    """O objeto (evento ou sessão) declara explicitamente o mesmo modo configurado. Ausente/diferente → falso."""
    exp = expected_livemode()
    try:
        lm = obj["livemode"]
    except Exception:
        return False
    return exp is not None and isinstance(lm, bool) and lm == exp
