"""
Módulo Super Admin / Desenvolvedor (Master SaaS Backoffice) — DOMOS.
Endpoints para métricas globais de faturação (MRR, ARR), gestão de clientes,
alteração manual de planos, redefinição de senhas e impersonação para suporte.
"""
from datetime import datetime, timezone, timedelta
from typing import Optional, Dict, Any, List
import logging
import os
import bcrypt
from bson import ObjectId
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel

logger = logging.getLogger(__name__)

superadmin_router = APIRouter(prefix="/api/superadmin", tags=["superadmin"])

# Bootstrap explícito do primeiro Super Admin: só com BOOTSTRAP_ADMIN=true e credenciais fornecidas
# por variáveis de ambiente (sem valores por omissão). Nunca há promoção por endereço de e-mail.
_WEAK_PASSWORDS = {"obelisco2024", "password", "123456", "12345678", "admin", "admin123", "changeme", "obelisco"}
MIN_BOOTSTRAP_PASSWORD_LEN = 12


def reserved_superadmin_emails() -> set:
    """E-mail do bootstrap (se ativo): bloqueado no cadastro público para ninguém o ocupar antes."""
    if os.environ.get("BOOTSTRAP_ADMIN", "").strip().lower() != "true":
        return set()
    e = os.environ.get("BOOTSTRAP_ADMIN_EMAIL", "").lower().strip()
    return {e} if e else set()


def is_superadmin_user(user: Dict[str, Any]) -> bool:
    """
    Super Admin = privilégio PERSISTIDO na base de dados (``is_superadmin: true``) ou papel
    reservado (``superadmin``/``master``/``founder``), que nenhuma API pública consegue atribuir.
    Nunca se deduz do endereço de e-mail nem do nome.
    """
    if not user:
        return False
    if user.get("is_superadmin") is True:
        return True
    return user.get("role") in ("superadmin", "master", "founder")


async def bootstrap_admin(raw_db, default_company_id: str = "", hash_password=None) -> str:
    """
    Cria (uma única vez) o Super Admin inicial, apenas se BOOTSTRAP_ADMIN=true.
    Exige BOOTSTRAP_ADMIN_EMAIL e BOOTSTRAP_ADMIN_PASSWORD (>=12 caracteres, não trivial).
    Nunca altera a palavra-passe nem os privilégios de uma conta já existente.
    Devolve: "disabled" | "created" | "exists". Configuração inválida -> RuntimeError (arranque falha).
    """
    if os.environ.get("BOOTSTRAP_ADMIN", "").strip().lower() != "true":
        return "disabled"
    email = os.environ.get("BOOTSTRAP_ADMIN_EMAIL", "").lower().strip()
    password = os.environ.get("BOOTSTRAP_ADMIN_PASSWORD", "")
    if "@" not in email:
        raise RuntimeError("BOOTSTRAP_ADMIN=true exige BOOTSTRAP_ADMIN_EMAIL válido")
    if len(password) < MIN_BOOTSTRAP_PASSWORD_LEN or password.lower() in _WEAK_PASSWORDS:
        raise RuntimeError(f"BOOTSTRAP_ADMIN_PASSWORD fraca: mínimo {MIN_BOOTSTRAP_PASSWORD_LEN} caracteres e não trivial")
    if await raw_db.users.find_one({"email": email}, {"_id": 1}):
        return "exists"
    await raw_db.users.insert_one({
        "email": email,
        "password_hash": hash_password(password),
        "name": "Super Admin",
        "role": "admin",
        "is_superadmin": True,
        "company_id": default_company_id or "",
        "company_access_ids": [default_company_id] if default_company_id else [],
        "created_at": datetime.now(timezone.utc).isoformat(),
    })
    return "created"


class PlanOverrideInput(BaseModel):
    plan: str  # "start" | "pro" | "complete"
    days: Optional[int] = None  # Pro/Complete: 1..31 (por omissão 30). Ignorado no Start.


class CompanyStatusInput(BaseModel):
    status: str  # "active" | "suspended"


class PasswordResetInput(BaseModel):
    new_password: Optional[str] = None   # omitido ⇒ o servidor gera uma palavra-passe forte e mostra-a UMA vez
    confirm_email: Optional[str] = None  # obrigatório se o alvo for um Super Admin (confirmação explícita)


def _email_digest(email: str) -> str:
    import hashlib
    return hashlib.sha256((email or "").lower().encode()).hexdigest()[:10]


async def grant_existing_superadmin(raw_db) -> str:
    """
    Promoção EXPLÍCITA de uma conta existente a Super Admin, sem shell (Render): só com SUPERADMIN_GRANT_EMAIL e
    SUPERADMIN_GRANT_CONFIRM_EMAIL iguais (definidos por quem controla o ambiente). Nunca deduz, nunca por e-mail presumido:
      • exatamente 1 utilizador com esse e-mail; nunca conta de demonstração; só faz ``$set is_superadmin`` (sem tocar em senha/papel);
      • idempotente; falhas/recusas nunca impedem o arranque; auditoria em ``admin_audit`` com hash curto (sem e-mail).
    Devolve: disabled | granted | already | refused:<motivo>.  Depois de concluído, remover as duas variáveis.
    """
    email = (os.environ.get("SUPERADMIN_GRANT_EMAIL") or "").strip().lower()
    confirm = (os.environ.get("SUPERADMIN_GRANT_CONFIRM_EMAIL") or "").strip().lower()
    if not email and not confirm:
        return "disabled"
    if not email or email != confirm or "@" not in email:
        return "refused:confirmacao_nao_coincide"
    try:
        users = await raw_db.users.find({"email": email}).to_list(5)
        if len(users) != 1:
            return "refused:utilizador_nao_unico_ou_inexistente"
        u = users[0]
        if u.get("is_demo") or str(u.get("email", "")).endswith("@demo.domus.invalid"):
            return "refused:conta_de_demonstracao"
        if u.get("is_superadmin") is True:
            return "already"
        await raw_db.users.update_one({"_id": u["_id"], "email": email}, {"$set": {"is_superadmin": True}})
        await raw_db.admin_audit.insert_one({"at": datetime.now(timezone.utc).isoformat(), "action": "superadmin_grant_env",
                                             "target_digest": _email_digest(email), "target_user_id": str(u.get("id") or u["_id"])})
        return "granted"
    except Exception as e:  # noqa: BLE001
        logger.error("Promoção explícita não concluída (%s)", type(e).__name__)
        return "refused:erro"


async def count_superadmins(raw_db) -> int:
    return await raw_db.users.count_documents({"$or": [{"is_superadmin": True}, {"role": {"$in": ["superadmin", "master", "founder"]}}]})


def create_superadmin_router(db, get_current_user, raw_db):

    async def require_superadmin(user=Depends(get_current_user)):
        if not is_superadmin_user(user):
            raise HTTPException(status_code=403, detail="Acesso negado: Requer privilégios de Super Administrador")
        return user

    @superadmin_router.get("/metrics")
    async def get_saas_metrics(user=Depends(require_superadmin)):
        """Calcula métricas consolidadas do SaaS (MRR, ARR, clientes, utilizadores, obras e faturas)."""
        # Obter todas as empresas
        companies_cursor = raw_db.companies.find({"is_demo": {"$ne": True}}, {"_id": 0})   # demonstrações nunca contam como receita/clientes
        companies = await companies_cursor.to_list(1000)

        from entitlements import resolve_effective_plan
        total_companies = len(companies)
        plans_distribution = {"start": 0, "pro": 0, "complete": 0, "pendente": 0, "expirado": 0}
        total_mrr = 0.0  # receita de períodos de 30 dias em vigor (Pro 14,90 / Complete 29,90)
        period_price = {"pro": 14.90, "complete": 29.90}

        for comp in companies:
            eff = resolve_effective_plan(comp.get("subscription"))
            if not eff["activated"]:
                plans_distribution["pendente"] += 1
            elif eff["expired"]:
                plans_distribution["expirado"] += 1
            else:
                plans_distribution[eff["plan"]] += 1
                total_mrr += period_price.get(eff["plan"], 0.0)

        total_arr = total_mrr * 12  # indicativo (renovação manual, sem recorrência garantida)

        # Contagens globais na plataforma
        total_users = await raw_db.users.count_documents({})
        total_works = await raw_db.works.count_documents({})
        total_invoices = await raw_db.invoices.count_documents({})
        total_proposals = await raw_db.proposals.count_documents({})
        total_expenses = await raw_db.expenses.count_documents({})

        # Novos clientes nos últimos 30 dias
        thirty_days_ago = (datetime.now(timezone.utc) - timedelta(days=30)).isoformat()
        new_companies_30d = await raw_db.companies.count_documents({"created_at": {"$gte": thirty_days_ago}})

        return {
            "mrr": round(total_mrr, 2),
            "arr": round(total_arr, 2),
            "total_companies": total_companies,
            "new_companies_30d": new_companies_30d,
            "total_users": total_users,
            "total_works": total_works,
            "total_invoices": total_invoices,
            "total_proposals": total_proposals,
            "total_expenses_ai": total_expenses,
            "plans_distribution": plans_distribution,
        }

    @superadmin_router.get("/companies")
    async def list_saas_companies(search: Optional[str] = None, plan: Optional[str] = None, user=Depends(require_superadmin)):
        """Lista todas as empresas clientes com detalhes de faturamento, responsável e estatísticas de uso."""
        query: Dict[str, Any] = {}
        if plan:
            query["subscription.plan"] = plan

        companies_cursor = raw_db.companies.find(query, {"_id": 0}).sort("created_at", -1)
        companies = await companies_cursor.to_list(1000)

        results = []
        for comp in companies:
            comp_id = comp.get("id")
            
            # Buscar responsável (primeiro admin da empresa)
            owner = await raw_db.users.find_one(
                {"$or": [{"company_id": comp_id}, {"company_access_ids": comp_id}], "role": "admin"},
                {"_id": 0, "name": 1, "email": 1, "created_at": 1}
            )

            # Contagens agregadas
            users_count = await raw_db.users.count_documents({"$or": [{"company_id": comp_id}, {"company_access_ids": comp_id}]})
            works_count = await raw_db.works.count_documents({"company_id": comp_id})
            invoices_count = await raw_db.invoices.count_documents({"company_id": comp_id})
            expenses_count = await raw_db.expenses.count_documents({"company_id": comp_id})

            comp_data = {
                **comp,
                "owner": owner or {"name": "Sem responsável", "email": comp.get("email") or "—"},
                "subscription": comp.get("subscription") or {"plan": None, "status": "pending_plan"},
                "stats": {
                    "users_count": users_count,
                    "works_count": works_count,
                    "invoices_count": invoices_count,
                    "expenses_count": expenses_count,
                }
            }

            if search:
                s = search.lower()
                c_name = (comp.get("name") or "").lower()
                c_email = (comp.get("email") or "").lower()
                o_name = (owner.get("name") if owner else "").lower()
                o_email = (owner.get("email") if owner else "").lower()
                if not (s in c_name or s in c_email or s in o_name or s in o_email):
                    continue

            results.append(comp_data)

        return {"companies": results, "total": len(results)}

    @superadmin_router.put("/companies/{company_id}/plan")
    async def activate_company_plan(company_id: str, input: PlanOverrideInput, user=Depends(require_superadmin)):
        """
        Ativação ADMINISTRATIVA de planos (manual, sem cobrança). O pagamento Stripe usa a mesma lógica.

          • start    → ativa o Domus Start (pagamento único, sem expiração). Idempotente.
          • pro / complete → período de 30 dias (ou ``days`` entre 1 e 31), renovação MANUAL: repetir a
            ativação do mesmo plano ainda válido prolonga a partir do fim atual; mudar de plano começa
            um período novo (Pro e Complete são alternativas ao Start, não se acumulam).
            Exige o Start já ativado.
        """
        from plan_activation import apply_plan_activation
        sub = await apply_plan_activation(raw_db, company_id, input.plan, input.days, user.get("email"), "superadmin")
        key = (input.plan or "").lower().strip()
        logger.info("SuperAdmin %s ativou plano %s para a empresa %s", user.get("email"), key, company_id)
        return {"success": True, "subscription": sub, "message": f"Plano {key.upper()} ativado (manual, sem cobrança)"}

    class CheckoutResolveInput(BaseModel):
        decision: str                      # "not_paid_confirmed" | "adopt_session"
        note: str                          # o que foi verificado no painel do Stripe (obrigatório, fica em auditoria)
        session_id: Optional[str] = None   # para adopt_session

    @superadmin_router.get("/checkout-attempts")
    async def list_checkout_attempts(company_id: Optional[str] = None, user=Depends(require_superadmin)):
        """Compras em aberto/por esclarecer (reservas) com a última verificação e as últimas linhas de auditoria."""
        flt = {"company_id": company_id} if company_id else {}
        locks = await raw_db.checkout_locks.find(flt, {"_id": 0}).to_list(200)
        out = []
        for lk in locks:
            audit = await raw_db.checkout_audit.find({"attempt_id": lk.get("attempt_id")}, {"_id": 0}).sort("at", -1).to_list(20)
            out.append({**lk, "audit": audit})
        return {"count": len(out), "open": out}

    @superadmin_router.post("/checkout-attempts/{attempt_id}/resolve")
    async def resolve_checkout_attempt(attempt_id: str, input: CheckoutResolveInput, user=Depends(require_superadmin)):
        """
        Resolução manual DESATIVADA nesta versão (decisão defensiva): uma nota de auditoria não é prova do provedor.
        O pedido fica registado em auditoria, mas a reserva e a tentativa ficam exatamente como estavam; a única
        forma de libertar é a prova positiva obtida do provedor pela reconciliação automática («Verificar de novo»,
        webhook `checkout.session.expired`, fecho confirmado). Nada é ativado nem libertado aqui.
        """
        import checkout_guard as guard
        lock = await raw_db.checkout_locks.find_one({"attempt_id": attempt_id})
        if not lock:
            raise HTTPException(status_code=404, detail="Não há compra em aberto com esse identificador")
        await guard.audit(raw_db, lock, "manual_resolution_refused", input.decision, user.get("email"), note=(input.note or "").strip()[:500])
        raise HTTPException(status_code=409, detail={
            "code": "manual_resolution_disabled",
            "message": "A resolução manual está desativada: só o estado comprovado pelo provedor liberta a reserva. Use «Verificar de novo» (reconciliação automática).",
        })

    @superadmin_router.put("/companies/{company_id}/status")
    async def set_company_status(company_id: str, input: CompanyStatusInput, user=Depends(require_superadmin)):
        """Ativa ou suspende uma empresa cliente."""
        company = await raw_db.companies.find_one({"id": company_id})
        if not company:
            raise HTTPException(status_code=404, detail="Empresa não encontrada")

        await raw_db.companies.update_one(
            {"id": company_id},
            {"$set": {"status": input.status, "updated_at": datetime.now(timezone.utc).isoformat()}}
        )
        return {"success": True, "status": input.status, "message": f"Empresa marcada como {input.status}"}

    @superadmin_router.post("/companies/{company_id}/reset-password")
    async def reset_company_owner_password(company_id: str, input: PasswordResetInput, response: Response, user=Depends(require_superadmin)):
        """
        Redefine a palavra-passe do administrador da empresa. Sem ``new_password`` o servidor gera uma forte e devolve-a UMA vez
        (no-store). Alvo Super Admin exige ``confirm_email`` igual ao do alvo; contas de demonstração são recusadas.
        Auditoria em ``admin_audit`` sem e-mail nem palavra-passe.
        """
        owner = await raw_db.users.find_one({"$or": [{"company_id": company_id}, {"company_access_ids": company_id}], "role": "admin"})
        if not owner:
            owner = await raw_db.users.find_one({"$or": [{"company_id": company_id}, {"company_access_ids": company_id}]})
        if not owner:
            raise HTTPException(status_code=404, detail="Nenhum utilizador encontrado para esta empresa")
        if owner.get("is_demo"):
            raise HTTPException(status_code=403, detail="As contas de demonstração não têm recuperação de palavra-passe.")
        if is_superadmin_user(owner) and (input.confirm_email or "").strip().lower() != str(owner.get("email", "")).lower():
            raise HTTPException(status_code=409, detail={"code": "confirm_email_required",
                                "message": "O alvo é um Super Admin: confirme o e-mail exato da conta (confirm_email)."})
        generated = input.new_password is None
        if generated:
            from demo_tenants import generate_password
            new_password = generate_password()
        else:
            new_password = input.new_password
            if len(new_password) < 8:
                raise HTTPException(status_code=400, detail="A password deve ter pelo menos 8 caracteres")
        password_hash = bcrypt.hashpw(new_password.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")
        await raw_db.users.update_one({"_id": owner["_id"]}, {"$set": {"password_hash": password_hash, "updated_at": datetime.now(timezone.utc).isoformat()}})
        try:
            await raw_db.admin_audit.insert_one({"at": datetime.now(timezone.utc).isoformat(), "action": "password_reset",
                                                 "actor_id": user.get("id"), "target_digest": _email_digest(owner.get("email", "")),
                                                 "generated": generated, "target_superadmin": is_superadmin_user(owner)})
        except Exception:
            logger.error("Auditoria de reposição não gravada")
        logger.info("Palavra-passe redefinida (alvo %s)", _email_digest(owner.get("email", "")))
        out = {"success": True, "message": f"Password redefinida com sucesso para o utilizador {owner.get('email')}"}
        if generated:
            response.headers["Cache-Control"] = "no-store"
            out.update(password=new_password, password_shown_once=True)
        return out

    @superadmin_router.get("/users")
    async def list_all_platform_users(search: Optional[str] = None, user=Depends(require_superadmin)):
        """Lista todos os utilizadores registados na plataforma DOMOS."""
        query = {}
        if search:
            s = search.lower()
            query["$or"] = [
                {"name": {"$regex": s, "$options": "i"}},
                {"email": {"$regex": s, "$options": "i"}},
            ]

        users_cursor = raw_db.users.find(query, {"password_hash": 0}).sort("created_at", -1)
        users = await users_cursor.to_list(1000)

        formatted = []
        for u in users:
            comp = await raw_db.companies.find_one({"id": u.get("company_id")}, {"_id": 0, "name": 1})
            formatted.append({
                "id": str(u["_id"]),
                "name": u.get("name", "—"),
                "email": u.get("email", "—"),
                "role": u.get("role", "user"),
                "is_superadmin": is_superadmin_user(u),
                "company_id": u.get("company_id"),
                "company_name": comp.get("name") if comp else "—",
                "created_at": u.get("created_at"),
            })
        return {"users": formatted, "total": len(formatted)}

    @superadmin_router.get("/ai-costs")
    async def get_ai_costs_analytics(user=Depends(require_superadmin)):
        """Calcula custos consolidados e detalhados de tokens de IA por empresa e módulo."""
        from ai_usage import MODEL_PRICING, USD_TO_EUR

        # Buscar todas as empresas
        companies_cursor = raw_db.companies.find({"is_demo": {"$ne": True}}, {"_id": 0})   # demos nunca entram nestas contas
        companies = await companies_cursor.to_list(1000)

        # Buscar logs reais de IA
        logs_cursor = raw_db.ai_usage_logs.find({}).sort("created_at", -1)
        logs = await logs_cursor.to_list(2000)

        # Mapeamento de planos para preços mensais
        plan_prices = {"start": 0.0, "pro": 14.90, "complete": 29.90}

        company_stats = {}
        for c in companies:
            cid = c.get("id")
            from entitlements import resolve_effective_plan as _eff
            plan = _eff(c.get("subscription"))["plan"]
            price = plan_prices.get(plan, 0.0)
            company_stats[cid] = {
                "company_id": cid,
                "company_name": c.get("name", "Sem Nome"),
                "plan": plan,
                "monthly_revenue_eur": price,
                "total_calls": 0,
                "total_tokens": 0,
                "prompt_tokens": 0,
                "completion_tokens": 0,
                "cost_usd": 0.0,
                "cost_eur": 0.0,
            }

        modules_stats = {
            "faturas_ocr": {"name": "Leitor de Faturas & OCR (Gemini Pro)", "calls": 0, "tokens": 0, "cost_eur": 0.0},
            "cfo_virtual": {"name": "CFO Virtual & Tesouraria", "calls": 0, "tokens": 0, "cost_eur": 0.0},
            "contabilista": {"name": "Assistente Contabilista IA", "calls": 0, "tokens": 0, "cost_eur": 0.0},
            "despesas": {"name": "Categorização de Despesas", "calls": 0, "tokens": 0, "cost_eur": 0.0},
            "propostas": {"name": "Importador de Propostas", "calls": 0, "tokens": 0, "cost_eur": 0.0},
        }

        # Processar logs registrados
        for log in logs:
            cid = log.get("company_id")
            mod = log.get("module", "despesas")
            tokens = log.get("total_tokens", 0)
            c_usd = log.get("cost_usd", 0.0)
            c_eur = log.get("cost_eur", c_usd * USD_TO_EUR)

            if cid in company_stats:
                company_stats[cid]["total_calls"] += 1
                company_stats[cid]["total_tokens"] += tokens
                company_stats[cid]["prompt_tokens"] += log.get("prompt_tokens", 0)
                company_stats[cid]["completion_tokens"] += log.get("completion_tokens", 0)
                company_stats[cid]["cost_usd"] += c_usd
                company_stats[cid]["cost_eur"] += c_eur

            if mod not in modules_stats:
                modules_stats[mod] = {"name": mod.replace("_", " ").title(), "calls": 0, "tokens": 0, "cost_eur": 0.0}
            modules_stats[mod]["calls"] += 1
            modules_stats[mod]["tokens"] += tokens
            modules_stats[mod]["cost_eur"] += c_eur

        # Se houver poucas chamadas registradas (início), incluir estimativa baseada nas faturas e despesas existentes
        for c in companies:
            cid = c.get("id")
            if company_stats[cid]["total_calls"] == 0:
                # Contar despesas e faturas no banco para estimar
                exp_count = await raw_db.expenses.count_documents({"company_id": cid})
                inv_count = await raw_db.invoices.count_documents({"company_id": cid})
                est_calls = exp_count + inv_count
                est_tokens = (exp_count * 1200) + (inv_count * 1800)
                est_cost_usd = (est_tokens / 1000) * 0.0004
                est_cost_eur = est_cost_usd * USD_TO_EUR

                company_stats[cid]["total_calls"] = est_calls
                company_stats[cid]["total_tokens"] = est_tokens
                company_stats[cid]["cost_usd"] = round(est_cost_usd, 4)
                company_stats[cid]["cost_eur"] = round(est_cost_eur, 4)

                modules_stats["faturas_ocr"]["calls"] += inv_count
                modules_stats["faturas_ocr"]["tokens"] += (inv_count * 1800)
                modules_stats["faturas_ocr"]["cost_eur"] += (inv_count * 1800 / 1000 * 0.0004 * USD_TO_EUR)

                modules_stats["despesas"]["calls"] += exp_count
                modules_stats["despesas"]["tokens"] += (exp_count * 1200)
                modules_stats["despesas"]["cost_eur"] += (exp_count * 1200 / 1000 * 0.0003 * USD_TO_EUR)

        # Consolidar totais
        total_calls = sum(c["total_calls"] for c in company_stats.values())
        total_tokens = sum(c["total_tokens"] for c in company_stats.values())
        total_cost_usd = sum(c["cost_usd"] for c in company_stats.values())
        total_cost_eur = sum(c["cost_eur"] for c in company_stats.values())
        total_mrr = sum(c["monthly_revenue_eur"] for c in company_stats.values())

        # Calcular margens por empresa
        companies_list = []
        for c in company_stats.values():
            rev = c["monthly_revenue_eur"]
            cost = c["cost_eur"]
            margin_eur = rev - cost
            margin_pct = (margin_eur / rev * 100) if rev > 0 else 0.0
            companies_list.append({
                **c,
                "cost_usd": round(c["cost_usd"], 4),
                "cost_eur": round(c["cost_eur"], 4),
                "margin_eur": round(margin_eur, 2),
                "margin_percent": round(margin_pct, 1),
            })

        # Ordenar empresas por maior custo de IA
        companies_list.sort(key=lambda x: x["cost_eur"], reverse=True)

        avg_cost_per_company = (total_cost_eur / len(companies)) if companies else 0.0
        gross_profit = total_mrr - total_cost_eur
        gross_profit_pct = (gross_profit / total_mrr * 100) if total_mrr > 0 else 0.0

        return {
            "summary": {
                "total_cost_eur": round(total_cost_eur, 4),
                "total_cost_usd": round(total_cost_usd, 4),
                "total_tokens": total_tokens,
                "total_calls": total_calls,
                "avg_cost_per_company_eur": round(avg_cost_per_company, 4),
                "total_mrr": round(total_mrr, 2),
                "gross_profit_eur": round(gross_profit, 2),
                "gross_profit_percent": round(gross_profit_pct, 1),
            },
            "by_company": companies_list,
            "by_module": [
                {
                    "module": k,
                    "name": v["name"],
                    "calls": v["calls"],
                    "tokens": v["tokens"],
                    "cost_eur": round(v["cost_eur"], 4),
                }
                for k, v in modules_stats.items()
            ],
            "recent_logs": logs[:30],
        }

    @superadmin_router.get("/ops-overview")
    async def ops_overview(days: int = 30, user=Depends(require_superadmin)):
        """
        Painel operacional (só Super Admin, decisão no servidor): contas, planos, demos, consumo diário de IA e
        rankings por modelo e funcionalidade. Só metadados: nunca conteúdo de prompts nem dados pessoais.
        Custos: apenas ``measured``/``estimated`` com tarifa versionada; desconhecido devolve null, nunca 0.
        """
        import ai_telemetry
        import demo_core
        from entitlements import resolve_effective_plan
        days = max(1, min(int(days), 90))

        # ── Contas reais (demos excluídas): cada empresa conta UMA vez, no plano efetivo (Pro/Complete não duplicam o Start)
        real = await raw_db.companies.find({"is_demo": {"$ne": True}}, {"_id": 0, "id": 1, "status": 1, "subscription": 1}).to_list(5000)
        plans = {"start": 0, "pro": 0, "complete": 0}
        pending = expired = suspended = 0
        for c in real:
            if c.get("status") == "suspended":
                suspended += 1
            eff = resolve_effective_plan(c.get("subscription"))
            if not eff["activated"]:
                pending += 1
            elif eff["expired"]:
                expired += 1
            else:
                plans[eff["plan"]] += 1
        active = len(real) - suspended

        # ── Demos: separadas
        now = demo_core.now_utc()
        demos = await raw_db.demo_tenants.find({}, {"_id": 0, "expires_at": 1, "state": 1}).to_list(5000)
        demo_live = demo_ended = 0
        for d in demos:
            exp = demo_core.parse_dt(d.get("expires_at"))
            if d.get("state") == "active" and exp and now < exp:
                demo_live += 1
            else:
                demo_ended += 1

        # ── Consumo de IA (janela UTC)
        since = (now - timedelta(days=days - 1)).strftime("%Y-%m-%d")
        LIMIT = 50000
        evs = await raw_db.ai_usage_events.find({"day": {"$gte": since}}, {"_id": 0, "company_id": 0}).to_list(LIMIT)
        # (company_id excluído da projeção; a separação real/demo usa is_demo gravado no evento)
        real_evs = [e for e in evs if not e.get("is_demo")]
        demo_evs = [e for e in evs if e.get("is_demo")]
        try:
            await raw_db.admin_audit.insert_one({
                "at": now.isoformat(), "action": "ops_overview_view", "actor_id": user.get("id"), "days": days})
        except Exception:   # a auditoria nunca decide
            logger.error("Auditoria do painel operacional não gravada")

        return {
            "window_days": days,
            "window_start_utc": since,
            "accounts": {
                "total": len(real), "active": active, "suspended": suspended,
                "by_plan": plans, "pending_plan": pending, "expired_period": expired,
                "note": "Cada empresa conta uma só vez no plano efetivo; Pro/Complete incluem o Start e não duplicam.",
            },
            "demos": {"active": demo_live, "ended": demo_ended, "total": len(demos), "excluded_from_accounts": True},
            "ai": {
                "real": ai_telemetry.aggregate(real_evs),
                "demo": ai_telemetry.aggregate(demo_evs),
                "truncated": len(evs) >= LIMIT,
                "tariff_version": ai_telemetry.TARIFF_VERSION,
                "estimate_profile_version": ai_telemetry.ESTIMATE_PROFILE_VERSION,
                "currency": "EUR",
                "priced_models": sorted(ai_telemetry.TARIFF_USD_PER_1K.keys()),
                "cost_rules": "measured = tokens do fornecedor × tarifa; estimated = perfil de tokens versionado × tarifa; unknown = sem tarifa/tokens (null, nunca zero).",
                "privacy": "Sem conteúdo de prompts, respostas, ficheiros nem dados pessoais; só metadados.",
                "counted_at": "autorização no servidor (antes da chamada ao fornecedor)",
            },
        }

    return superadmin_router
