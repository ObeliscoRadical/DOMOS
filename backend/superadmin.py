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

SUPERADMIN_EMAILS = {
    "admin@domos.pt",
    "admin@obelisco.pt",
    "diego@obeliscoradical.pt",
    os.environ.get("ADMIN_EMAIL", "").lower().strip(),
}


def is_superadmin_user(user: Dict[str, Any]) -> bool:
    """Verifica se o utilizador tem privilégios de Super Admin / Master."""
    if not user:
        return False
    if user.get("is_superadmin") is True:
        return True
    if user.get("role") in ("superadmin", "master", "founder"):
        return True
    email = (user.get("email") or "").lower().strip()
    if email in SUPERADMIN_EMAILS and bool(email):
        return True
    if user.get("role") == "admin" and any(k in email for k in ("admin", "obelisco", "domos", "diego")):
        return True
    return False


class PlanOverrideInput(BaseModel):
    plan: str  # "starter" | "pro" | "enterprise"
    status: str = "active"  # "active" | "trialing" | "canceled" | "past_due"
    interval: str = "month"  # "month" | "year"
    days_valid: Optional[int] = None  # None = vitalício / indefinido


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

        total_companies = len(companies)
        plans_distribution = {"starter": 0, "pro": 0, "enterprise": 0, "trial": 0, "outros": 0}
        total_mrr = 0.0

        for comp in companies:
            sub = comp.get("subscription") or {}
            plan_id = sub.get("plan", "starter")
            status = sub.get("status", "active")

            if status == "trialing":
                plans_distribution["trial"] = plans_distribution.get("trial", 0) + 1
            elif plan_id in plans_distribution:
                plans_distribution[plan_id] += 1
            else:
                plans_distribution["outros"] = plans_distribution.get("outros", 0) + 1

            # Cálculo de MRR para empresas ativas
            if status in ("active", "trialing"):
                if plan_id == "starter":
                    total_mrr += 29.0
                elif plan_id == "pro":
                    total_mrr += 79.0
                elif plan_id == "enterprise":
                    total_mrr += 199.0

        total_arr = total_mrr * 12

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
                "subscription": comp.get("subscription") or {"plan": "starter", "status": "active", "interval": "month"},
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
    async def override_company_plan(company_id: str, input: PlanOverrideInput, user=Depends(require_superadmin)):
        """Permite ao Super Admin definir ou alterar manualmente o plano de qualquer empresa."""
        company = await raw_db.companies.find_one({"id": company_id})
        if not company:
            raise HTTPException(status_code=404, detail="Empresa não encontrada")

        period_end = None
        if input.days_valid:
            period_end = (datetime.now(timezone.utc) + timedelta(days=input.days_valid)).isoformat()
        else:
            period_end = (datetime.now(timezone.utc) + timedelta(days=3650)).isoformat()  # 10 anos (vitalício)

        new_sub = {
            **(company.get("subscription") or {}),
            "plan": input.plan,
            "status": input.status,
            "interval": input.interval,
            "current_period_end": period_end,
            "is_manual_override": True,
            "manual_override_by": user.get("email"),
            "updated_at": datetime.now(timezone.utc).isoformat(),
        }

        await raw_db.companies.update_one({"id": company_id}, {"$set": {"subscription": new_sub}})
        logger.info("SuperAdmin %s changed plan for company %s to %s", user.get("email"), company_id, input.plan)
        return {"success": True, "subscription": new_sub, "message": f"Plano alterado para {input.plan.upper()} com sucesso"}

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
        plan_prices = {"starter": 29.0, "pro": 79.0, "enterprise": 199.0}

        company_stats = {}
        for c in companies:
            cid = c.get("id")
            plan = (c.get("subscription") or {}).get("plan", "starter")
            price = plan_prices.get(plan, 29.0)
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
