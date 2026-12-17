"""
Adaptador LOCAL de QA: faz as operações de Checkout (create/retrieve/list/expire) através da Stripe CLI já autorizada
por OAuth na máquina de quem testa — sem exportar chaves nem tokens. SÓ vive em preview/; não é código de produção
e NÃO substitui validar a configuração do SDK de produção (chave, versão da API, variáveis, rede).

Garantias (todas testadas com uma CLI falsa em preview/tests):
  • nunca passa `--live`, `--api-key` ou qualquer credencial em argumentos; remove STRIPE_* do ambiente do subprocesso
    (assim STRIPE_API_KEY não substitui a sessão OAuth);
  • exige a confirmação do ID da conta sandbox (acct_…) comparando com `stripe get /v1/account` antes de arrancar;
  • recusa (nunca devolve) qualquer objeto com livemode verdadeiro;
  • preserva a chave de idempotência (`--idempotency`) e os parâmetros exatos;
  • erros da CLI → exceções do SDK com a mesma semântica que o código de produção classifica (definitivo vs indeterminado);
  • nunca regista nem devolve saída bruta da CLI: mensagens passam por `redact()`.
"""
import json
import os
import re
import subprocess

import stripe

_SECRET_RE = re.compile(r"\b(?:sk|rk|pk|whsec|ek)_[A-Za-z0-9_]+")


def redact(text) -> str:
    return _SECRET_RE.sub("[redigido]", str(text))[:300]


def flatten(params: dict, prefix: str = "") -> list:
    """{'line_items':[{'quantity':1}]} → ['line_items[0][quantity]=1'] (forma que a API/CLI do Stripe espera)."""
    out = []
    for k, v in params.items():
        key = f"{prefix}[{k}]" if prefix else str(k)
        if v is None:
            continue
        if isinstance(v, dict):
            out += flatten(v, key)
        elif isinstance(v, (list, tuple)):
            for i, item in enumerate(v):
                if isinstance(item, dict):
                    out += flatten(item, f"{key}[{i}]")
                else:
                    out.append(f"{key}[{i}]={_scalar(item)}")
        else:
            out.append(f"{key}={_scalar(v)}")
    return out


def _scalar(v) -> str:
    return str(v).lower() if isinstance(v, bool) else str(v)


class CliAdapter:
    def __init__(self, cli_path: str = "stripe", expected_account: str = "", timeout: int = 30, project: str = "", runner=subprocess.run):
        self.cli, self.expected, self.timeout, self.project, self._run_proc = cli_path, expected_account, timeout, project, runner

    # ── execução ────────────────────────────────────────────────────────────
    def _env(self) -> dict:
        return {k: v for k, v in os.environ.items() if not k.startswith("STRIPE_")}

    def _argv(self, args: list, idem: str = "") -> list:
        argv = [self.cli] + list(args)
        if idem:
            argv += ["--idempotency", idem]
        if self.project:
            argv += ["--project-name", self.project]
        assert "--live" not in argv and "--api-key" not in argv   # defesa em profundidade
        return argv

    def _call(self, args: list, idem: str = "", want_json: bool = True):
        try:
            p = self._run_proc(self._argv(args, idem), capture_output=True, text=True, timeout=self.timeout, env=self._env(), stdin=subprocess.DEVNULL)
        except subprocess.TimeoutExpired:
            raise stripe.APIConnectionError("a Stripe CLI não respondeu a tempo")
        except OSError:
            raise stripe.APIConnectionError("não foi possível executar a Stripe CLI")
        if not want_json:
            if p.returncode != 0:
                raise stripe.APIConnectionError("a Stripe CLI falhou")
            return p.stdout
        data = _parse_json(p.stdout) or _parse_json(p.stderr)
        if isinstance(data, dict) and "error" in data and isinstance(data["error"], dict):
            raise _map_error(data["error"])
        if p.returncode != 0 or not isinstance(data, dict):
            raise stripe.APIConnectionError("resposta ilegível da Stripe CLI")   # indeterminado: pode ter sido criado
        self._assert_test(data)
        return data

    @staticmethod
    def _assert_test(data: dict):
        objs = [data] + [x for x in (data.get("data") or []) if isinstance(x, dict)]
        if any(o.get("livemode") is True for o in objs):
            raise stripe.PermissionError("RECUSADO: a CLI devolveu um objeto em modo LIVE; este adaptador só trabalha em teste", http_status=403)

    # ── verificações de arranque ───────────────────────────────────────────
    def verify_account(self) -> str:
        if not re.fullmatch(r"acct_[A-Za-z0-9]+", self.expected or ""):
            raise SystemExit("Indique o ID do sandbox (acct_…) em STRIPE_SANDBOX_ACCOUNT_ID para confirmar a conta.")
        try:
            acct = self._call(["get", "/v1/account"])
        except stripe.StripeError as e:
            raise SystemExit(f"Não foi possível ler a conta pela Stripe CLI ({type(e).__name__}). Faça `stripe login` na conta sandbox.")
        if acct.get("id") != self.expected:
            raise SystemExit("RECUSADO: o ID da conta autorizada na Stripe CLI não é o sandbox confirmado. Nada foi iniciado.")
        return acct["id"]

    def webhook_secret(self) -> str:
        out = self._call(["listen", "--print-secret"], want_json=False)
        m = re.search(r"whsec_[A-Za-z0-9]+", out or "")
        if not m:
            raise SystemExit("A Stripe CLI não devolveu um segredo de webhook de teste (whsec_…).")
        return m.group(0)

    # ── operações de Checkout (mesma interface do SDK usada pelo código) ───
    def create(self, **kw):
        idem = kw.pop("idempotency_key", "") or ""
        kw.pop("api_key", None)
        return _obj(self._call(["checkout", "sessions", "create"] + _d(flatten(kw)), idem))

    def retrieve(self, sid, **kw):
        return _obj(self._call(["checkout", "sessions", "retrieve", sid]))

    def expire(self, sid, **kw):
        return _obj(self._call(["checkout", "sessions", "expire", sid]))

    def list(self, **kw):
        kw.pop("api_key", None)
        return _obj(self._call(["checkout", "sessions", "list"] + _d(flatten(kw))))

    def coupon_create(self, **kw):
        """Cupão de 100 % do sandbox (usado só com SANDBOX_COUPONS_ENABLED; ver backend/sandbox_coupons.py): `stripe coupons create`."""
        idem = kw.pop("idempotency_key", "") or ""
        kw.pop("api_key", None)
        return _obj(self._call(["coupons", "create"] + _d(flatten(kw)), idem))

    def install(self):
        stripe.Coupon.create = staticmethod(self.coupon_create)
        stripe.checkout.Session.create = staticmethod(self.create)
        stripe.checkout.Session.retrieve = staticmethod(self.retrieve)
        stripe.checkout.Session.expire = staticmethod(self.expire)
        stripe.checkout.Session.list = staticmethod(self.list)


def _d(pairs: list) -> list:
    out = []
    for p in pairs:
        out += ["-d", p]
    return out


def _obj(data: dict):
    return stripe.StripeObject.construct_from(data, "cli-adapter")


def _parse_json(text):
    text = (text or "").strip()
    if not text:
        return None
    try:
        return json.loads(text)
    except ValueError:
        i = text.find("{")
        if i >= 0:
            try:
                return json.loads(text[i:])
            except ValueError:
                return None
    return None


def _map_error(e: dict):
    typ, code, msg = e.get("type", ""), e.get("code", ""), redact(e.get("message", ""))
    if typ == "idempotency_error" or code in ("idempotency_key_in_use", "idempotency_error"):
        return stripe.IdempotencyError(msg, http_status=409 if code == "idempotency_key_in_use" else 400)
    if typ == "authentication_error":
        return stripe.AuthenticationError(msg, http_status=401)
    if typ == "permission_error" or code == "permission_error":
        return stripe.PermissionError(msg, http_status=403)
    if typ == "rate_limit_error" or code == "rate_limit":
        return stripe.RateLimitError(msg, http_status=429)
    if typ == "invalid_request_error":
        return stripe.InvalidRequestError(msg, param=e.get("param"), http_status=404 if code == "resource_missing" else 400)
    return stripe.APIError(msg, http_status=500)   # api_error e desconhecidos: indeterminado
