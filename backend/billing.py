"""
Módulo de Faturação & Assinaturas Stripe — DOMOS SaaS.
Gerencia planos, Stripe Checkout, Stripe Customer Portal e Webhooks.
"""
from datetime import datetime, timezone, timedelta
from typing import Optional, Dict, Any, List
import logging
import os
import uuid
import stripe
from fastapi import APIRouter, Depends, HTTPException, Request, Header
from pydantic import BaseModel

logger = logging.getLogger(__name__)

billing_router = APIRouter(prefix="/api/billing", tags=["billing"])

# Stripe API Key configuration
STRIPE_SECRET_KEY = os.environ.get("STRIPE_SECRET_KEY", "")
STRIPE_WEBHOOK_SECRET = os.environ.get("STRIPE_WEBHOOK_SECRET", "")
if STRIPE_SECRET_KEY:
    stripe.api_key = STRIPE_SECRET_KEY

# Plan Definitions & Limits
PLANS = {
    "starter": {
        "id": "starter",
        "name": "Starter",
        "tagline": "Para profissionais independentes e microequipas",
        "price_monthly": 29.0,
        "price_yearly": 290.0,
        "currency": "EUR",
        "stripe_price_id_monthly": os.environ.get("STRIPE_PRICE_STARTER_MONTHLY", ""),
        "stripe_price_id_yearly": os.environ.get("STRIPE_PRICE_STARTER_YEARLY", ""),
        "limits": {
            "max_users": 2,
            "max_active_works": 5,
            "max_ai_invoices_per_month": 50,
            "has_gps_tracking": True,
            "has_cfo_virtual": False,
            "has_transport_guides": True,
            "has_priority_support": False,
        },
        "features": [
            "Até 2 utilizadores / técnicos",
            "Até 5 obras ativas em simultâneo",
            "50 faturas/recibos lidos por IA / mês",
            "Orçamentos, propostas e assinatura digital",
            "Ponto de presença básico",
            "Exportação de relatórios PDF",
        ],
    },
    "pro": {
        "id": "pro",
        "name": "Pro",
        "tagline": "O plano ideal para empresas de serviços e construção em expansão",
        "is_popular": True,
        "price_monthly": 79.0,
        "price_yearly": 790.0,
        "currency": "EUR",
        "stripe_price_id_monthly": os.environ.get("STRIPE_PRICE_PRO_MONTHLY", ""),
        "stripe_price_id_yearly": os.environ.get("STRIPE_PRICE_PRO_YEARLY", ""),
        "limits": {
            "max_users": 10,
            "max_active_works": 25,
            "max_ai_invoices_per_month": 250,
            "has_gps_tracking": True,
            "has_cfo_virtual": True,
            "has_transport_guides": True,
            "has_priority_support": True,
        },
        "features": [
            "Até 10 utilizadores / técnicos",
            "Até 25 obras ativas em simultâneo",
            "250 faturas lidas por IA / mês",
            "CFO Virtual com análise preditiva de caixa",
            "Ponto com GPS e ordens de serviço em tempo real",
            "Guias de Transporte AT e Relatórios Anuais",
            "Disparo de lembretes automáticos no WhatsApp",
            "Suporte prioritário",
        ],
    },
    "enterprise": {
        "id": "enterprise",
        "name": "Enterprise",
        "tagline": "Para grandes empresas, frotas e operações sem restrições",
        "price_monthly": 199.0,
        "price_yearly": 1990.0,
        "currency": "EUR",
        "stripe_price_id_monthly": os.environ.get("STRIPE_PRICE_ENTERPRISE_MONTHLY", ""),
        "stripe_price_id_yearly": os.environ.get("STRIPE_PRICE_ENTERPRISE_YEARLY", ""),
        "limits": {
            "max_users": 9999,
            "max_active_works": 9999,
            "max_ai_invoices_per_month": 9999,
            "has_gps_tracking": True,
            "has_cfo_virtual": True,
            "has_transport_guides": True,
            "has_priority_support": True,
        },
        "features": [
            "Utilizadores e técnicos ilimitados",
            "Obras e projetos ilimitados",
            "Faturas e leituras por IA ilimitadas",
            "Multi-empresa / Múltiplas filiais consolidadas",
            "Assistente Contabilista IA com suporte a CAE personalizado",
            "Gestor de conta dedicado & Onboarding personalizado",
            "SLA de resposta garantido 24/7",
        ],
    },
}


class CheckoutSessionInput(BaseModel):
    plan_id: str
    interval: str = "month"  # "month" | "year"
    success_url: Optional[str] = None
    cancel_url: Optional[str] = None


class PortalSessionInput(BaseModel):
    return_url: Optional[str] = None


def create_billing_router(db, get_current_user):

    @billing_router.get("/plans")
    async def get_available_plans():
        """List all SaaS subscription plans."""
        return {
            "plans": list(PLANS.values()),
            "currency": "EUR",
            "stripe_configured": bool(STRIPE_SECRET_KEY),
        }

    @billing_router.get("/subscription")
    async def get_company_subscription(user=Depends(get_current_user)):
        """Get current company subscription status, plan details and usage metrics."""
        company_id = user.get("company_id")
        if not company_id:
            raise HTTPException(status_code=400, detail="Empresa não identificada na sessão")

        company = await db.raw.companies.find_one({"id": company_id}, {"_id": 0})
        if not company:
            raise HTTPException(status_code=404, detail="Empresa não encontrada")

        sub_info = company.get("subscription") or {
            "plan": "starter",
            "status": "active",
            "interval": "month",
            "trial_end": None,
            "current_period_end": (datetime.now(timezone.utc) + timedelta(days=30)).isoformat(),
            "cancel_at_period_end": False,
        }

        plan_id = sub_info.get("plan", "starter")
        plan_meta = PLANS.get(plan_id, PLANS["starter"])

        # Calculate current usage
        users_count = await db.raw.users.count_documents({"$or": [{"company_id": company_id}, {"company_access_ids": company_id}]})
        active_works_count = await db.raw.works.count_documents({"company_id": company_id, "status": {"$in": ["em_curso", "iniciado", "ativa", "ativo"]}})
        
        # Monthly AI expenses count
        now = datetime.now(timezone.utc)
        start_of_month = now.replace(day=1, hour=0, minute=0, second=0).strftime("%Y-%m")
        ai_invoices_count = await db.raw.expenses.count_documents({
            "company_id": company_id,
            "created_at": {"$gte": start_of_month},
        })

        return {
            "subscription": sub_info,
            "plan": plan_meta,
            "usage": {
                "users": {"current": users_count, "limit": plan_meta["limits"]["max_users"]},
                "active_works": {"current": active_works_count, "limit": plan_meta["limits"]["max_active_works"]},
                "ai_invoices_this_month": {"current": ai_invoices_count, "limit": plan_meta["limits"]["max_ai_invoices_per_month"]},
            },
            "stripe_configured": bool(STRIPE_SECRET_KEY),
        }

    @billing_router.post("/create-checkout-session")
    async def create_checkout_session(input: CheckoutSessionInput, request: Request, user=Depends(get_current_user)):
        """Create Stripe Checkout Session for subscription."""
        company_id = user.get("company_id")
        if not company_id:
            raise HTTPException(status_code=400, detail="Empresa não identificada")

        plan = PLANS.get(input.plan_id)
        if not plan:
            raise HTTPException(status_code=400, detail="Plano inválido")

        company = await db.raw.companies.find_one({"id": company_id}, {"_id": 0})
        origin = request.headers.get("origin") or "https://app-domos.up.railway.app"
        success_url = input.success_url or f"{origin}/planos?session_id={{CHECKOUT_SESSION_ID}}&success=true"
        cancel_url = input.cancel_url or f"{origin}/planos?canceled=true"

        # If Stripe is not configured (e.g. local dev / demo), simulate checkout upgrade
        if not STRIPE_SECRET_KEY:
            logger.warning("Stripe key missing. Simulating subscription upgrade for company %s", company_id)
            period_end = (datetime.now(timezone.utc) + timedelta(days=365 if input.interval == "year" else 30)).isoformat()
            await db.raw.companies.update_one(
                {"id": company_id},
                {"$set": {
                    "subscription": {
                        "plan": plan["id"],
                        "status": "active",
                        "interval": input.interval,
                        "current_period_end": period_end,
                        "updated_at": datetime.now(timezone.utc).isoformat(),
                    }
                }}
            )
            return {
                "url": success_url.replace("{CHECKOUT_SESSION_ID}", f"sim_{uuid.uuid4().hex[:12]}"),
                "simulated": True,
                "message": f"Plano {plan['name']} ativado com sucesso em modo demonstração!",
            }

        try:
            price_amount = int((plan["price_yearly"] if input.interval == "year" else plan["price_monthly"]) * 100)
            
            # Find or prepare customer
            customer_id = (company.get("subscription") or {}).get("stripe_customer_id")
            if not customer_id:
                customer = stripe.Customer.create(
                    email=user.get("email"),
                    name=company.get("name") or user.get("name"),
                    metadata={"company_id": company_id, "user_id": user.get("id")},
                )
                customer_id = customer.id
                await db.raw.companies.update_one(
                    {"id": company_id},
                    {"$set": {"subscription.stripe_customer_id": customer_id}}
                )

            session = stripe.checkout.Session.create(
                customer=customer_id,
                payment_method_types=["card"],
                mode="subscription",
                line_items=[{
                    "price_data": {
                        "currency": "eur",
                        "product_data": {
                            "name": f"DOMOS {plan['name']} ({'Anual' if input.interval == 'year' else 'Mensal'})",
                            "description": plan["tagline"],
                        },
                        "unit_amount": price_amount,
                        "recurring": {"interval": "year" if input.interval == "year" else "month"},
                    },
                    "quantity": 1,
                }],
                metadata={
                    "company_id": company_id,
                    "plan_id": plan["id"],
                    "interval": input.interval,
                },
                success_url=success_url,
                cancel_url=cancel_url,
            )
            return {"url": session.url, "simulated": False}

        except Exception as e:
            logger.error("Failed to create Stripe checkout session: %s", e)
            raise HTTPException(status_code=500, detail=f"Erro ao gerar checkout Stripe: {str(e)}")

    @billing_router.post("/create-portal-session")
    async def create_portal_session(input: PortalSessionInput, request: Request, user=Depends(get_current_user)):
        """Create Stripe Billing Portal session for managing cards and invoices."""
        company_id = user.get("company_id")
        company = await db.raw.companies.find_one({"id": company_id}, {"_id": 0})
        customer_id = (company.get("subscription") or {}).get("stripe_customer_id")

        origin = request.headers.get("origin") or "https://app-domos.up.railway.app"
        return_url = input.return_url or f"{origin}/planos"

        if not STRIPE_SECRET_KEY or not customer_id:
            return {"url": return_url, "simulated": True, "message": "Portal Stripe indisponível sem chave de produção"}

        try:
            portal = stripe.billing_portal.Session.create(
                customer=customer_id,
                return_url=return_url,
            )
            return {"url": portal.url, "simulated": False}
        except Exception as e:
            logger.error("Failed to create Stripe portal session: %s", e)
            raise HTTPException(status_code=500, detail=f"Erro ao abrir portal Stripe: {str(e)}")

    @billing_router.post("/webhook")
    async def stripe_webhook(request: Request, stripe_signature: Optional[str] = Header(None, alias="Stripe-Signature")):
        """Listen to real-time subscription events from Stripe."""
        payload = await request.body()
        event = None

        if STRIPE_WEBHOOK_SECRET and stripe_signature:
            try:
                event = stripe.Webhook.construct_event(payload, stripe_signature, STRIPE_WEBHOOK_SECRET)
            except Exception as e:
                logger.error("Stripe webhook verification error: %s", e)
                raise HTTPException(status_code=400, detail="Invalid Stripe webhook signature")
        else:
            try:
                import json
                event = json.loads(payload.decode("utf-8"))
            except Exception:
                raise HTTPException(status_code=400, detail="Invalid payload")

        event_type = event.get("type", "")
        data_object = (event.get("data") or {}).get("object") or {}

        logger.info("Stripe Webhook received: %s", event_type)

        if event_type == "checkout.session.completed":
            company_id = data_object.get("metadata", {}).get("company_id")
            plan_id = data_object.get("metadata", {}).get("plan_id", "starter")
            interval = data_object.get("metadata", {}).get("interval", "month")
            customer_id = data_object.get("customer")
            subscription_id = data_object.get("subscription")

            if company_id:
                await db.raw.companies.update_one(
                    {"id": company_id},
                    {"$set": {
                        "subscription": {
                            "plan": plan_id,
                            "status": "active",
                            "interval": interval,
                            "stripe_customer_id": customer_id,
                            "stripe_subscription_id": subscription_id,
                            "updated_at": datetime.now(timezone.utc).isoformat(),
                        }
                    }}
                )

        elif event_type in ("customer.subscription.updated", "customer.subscription.deleted"):
            customer_id = data_object.get("customer")
            status = data_object.get("status", "canceled")
            cancel_at_period_end = data_object.get("cancel_at_period_end", False)
            current_period_end = data_object.get("current_period_end")

            period_end_iso = (
                datetime.fromtimestamp(current_period_end, timezone.utc).isoformat()
                if current_period_end
                else None
            )

            if customer_id:
                await db.raw.companies.update_one(
                    {"subscription.stripe_customer_id": customer_id},
                    {"$set": {
                        "subscription.status": status,
                        "subscription.cancel_at_period_end": cancel_at_period_end,
                        "subscription.current_period_end": period_end_iso,
                        "subscription.updated_at": datetime.now(timezone.utc).isoformat(),
                    }}
                )

        return {"received": True}

    return billing_router
