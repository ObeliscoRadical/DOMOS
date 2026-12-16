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
from fastapi import APIRouter, Depends, HTTPException, Request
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
    new_password: str


def create_superadmin_router(db, get_current_user, raw_db):

    async def require_superadmin(user=Depends(get_current_user)):
        if not is_superadmin_user(user):
            raise HTTPException(status_code=403, detail="Acesso negado: Requer privilégios de Super Administrador")
        return user

    @superadmin_router.get("/metrics")
    async def get_saas_metrics(user=Depends(require_superadmin)):
        """Calcula métricas consolidadas do SaaS (MRR, ARR, clientes, utilizadores, obras e faturas)."""
        # Obter todas as empresas
        companies_cursor = raw_db.companies.find({}, {"_id": 0})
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
        Resolução MANUAL e auditada de uma compra que o sistema não consegue provar sozinho. O Super Admin
        confirma no painel do Stripe que NÃO houve (nem pode haver) pagamento → liberta; ou indica a sessão real.
        Nada é ativado aqui: a ativação continua a vir só do pagamento confirmado (webhook).
        """
        import checkout_guard as guard
        if len((input.note or "").strip()) < 10:
            raise HTTPException(status_code=400, detail="Indique na nota o que verificou no painel do Stripe (mín. 10 caracteres)")
        lock = await raw_db.checkout_locks.find_one({"attempt_id": attempt_id})
        if not lock:
            raise HTTPException(status_code=404, detail="Não há compra em aberto com esse identificador")
        actor = user.get("email")
        if input.decision == "not_paid_confirmed":
            await guard.audit(raw_db, lock, "manual_resolution", "not_paid_confirmed", actor, note=input.note.strip()[:500])
            await guard.release(raw_db, lock["company_id"], lock["plan"], lock.get("session_id"), "resolved_not_paid_manual", attempt_id, actor)
            return {"released": True}
        if input.decision == "adopt_session":
            sid = (input.session_id or "").strip()
            if not sid:
                raise HTTPException(status_code=400, detail="session_id em falta")
            await raw_db.checkout_attempts.update_one({"attempt_id": attempt_id}, {"$set": {"session_id": sid}})
            await raw_db.checkout_locks.update_one({"_id": lock["_id"]}, {"$set": {"session_id": sid, "state": "uncertain"}})
            await guard.audit(raw_db, {**lock, "session_id": sid}, "manual_resolution", "adopt_session", actor, note=input.note.strip()[:500])
            return {"adopted": sid, "next": "o utilizador/Super Admin pode usar «Verificar de novo» para obter o estado no Stripe"}
        raise HTTPException(status_code=400, detail="decision inválida (not_paid_confirmed | adopt_session)")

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
    async def reset_company_owner_password(company_id: str, input: PasswordResetInput, user=Depends(require_superadmin)):
        """Redefine a password do utilizador administrador da empresa."""
        if len(input.new_password) < 6:
            raise HTTPException(status_code=400, detail="A password deve ter pelo menos 6 caracteres")

        owner = await raw_db.users.find_one({"$or": [{"company_id": company_id}, {"company_access_ids": company_id}], "role": "admin"})
        if not owner:
            # Fallback para qualquer user da empresa
            owner = await raw_db.users.find_one({"$or": [{"company_id": company_id}, {"company_access_ids": company_id}]})
        
        if not owner:
            raise HTTPException(status_code=404, detail="Nenhum utilizador encontrado para esta empresa")

        password_hash = bcrypt.hashpw(input.new_password.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")
        await raw_db.users.update_one({"_id": owner["_id"]}, {"$set": {"password_hash": password_hash, "updated_at": datetime.now(timezone.utc).isoformat()}})

        logger.info("SuperAdmin %s reset password for user %s (%s)", user.get("email"), owner.get("email"), company_id)
        return {"success": True, "message": f"Password redefinida com sucesso para o utilizador {owner.get('email')}"}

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
        companies_cursor = raw_db.companies.find({}, {"_id": 0})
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

    return superadmin_router
