"""
Módulo de Faturação, Assinaturas & Analytics de Monetização — DOMOS SaaS (2026).
Gerencia planos Start (€9.90), Pro (€29.90), Complete (€59.90), Stripe Checkout,
Customer Portal, Webhooks, Downgrade seguro e Tracking de Eventos Comerciais.
"""
from datetime import datetime, timezone, timedelta
from typing import Optional, Dict, Any, List
import logging
import os
import uuid
import stripe
from fastapi import APIRouter, Depends, HTTPException, Request, Header
from pydantic import BaseModel
from entitlements import (
    PLANS_METADATA,
    PLAN_START,
    PLAN_PRO,
    PLAN_COMPLETE,
    normalize_plan_name,
    get_plan_entitlements,
    is_feature_allowed_for_plan,
)

logger = logging.getLogger(__name__)

billing_router = APIRouter(prefix="/api/billing", tags=["billing"])

# Stripe API Key configuration
def get_stripe_key():
    return os.environ.get("STRIPE_SECRET_KEY", "")

def get_webhook_secret():
    return os.environ.get("STRIPE_WEBHOOK_SECRET", "")

if get_stripe_key():
    stripe.api_key = get_stripe_key()

# Plan Definitions for Billing UI & Checkout
PLANS = {
    PLAN_START: {
        **PLANS_METADATA[PLAN_START],
        "stripe_price_id_monthly": os.environ.get("STRIPE_PRICE_START_MONTHLY", ""),
        "stripe_price_id_yearly": os.environ.get("STRIPE_PRICE_START_YEARLY", ""),
        "features": PLANS_METADATA[PLAN_START]["highlights"],
    },
    PLAN_PRO: {
        **PLANS_METADATA[PLAN_PRO],
        "stripe_price_id_monthly": os.environ.get("STRIPE_PRICE_PRO_MONTHLY", ""),
        "stripe_price_id_yearly": os.environ.get("STRIPE_PRICE_PRO_YEARLY", ""),
        "features": PLANS_METADATA[PLAN_PRO]["highlights"],
    },
    PLAN_COMPLETE: {
        **PLANS_METADATA[PLAN_COMPLETE],
        "stripe_price_id_monthly": os.environ.get("STRIPE_PRICE_COMPLETE_MONTHLY", ""),
        "stripe_price_id_yearly": os.environ.get("STRIPE_PRICE_COMPLETE_YEARLY", ""),
        "features": PLANS_METADATA[PLAN_COMPLETE]["highlights"],
    },
}

class CheckoutSessionInput(BaseModel):
    plan_id: str
    interval: str = "month"  # "month" | "year"
    source_feature: Optional[str] = None  # Feature que provocou o clique de upgrade
    success_url: Optional[str] = None
    cancel_url: Optional[str] = None

class PortalSessionInput(BaseModel):
    return_url: Optional[str] = None

class TrackEventInput(BaseModel):
    event_name: str  # plan_viewed | locked_feature_clicked | upgrade_started | upgrade_completed | downgrade_requested | feature_unlocked
    target_plan: Optional[str] = None
    source_feature: Optional[str] = None
    metadata: Optional[Dict[str, Any]] = None

class DowngradeInput(BaseModel):
    target_plan: str
    reason: Optional[str] = None

def create_billing_router(db, get_current_user):

    async def _log_monetization_event(company_id: str, user: dict, event_name: str, target_plan: str = None, source_feature: str = None, meta: dict = None):
        """Regista eventos de funil e conversão na coleção analytics_events."""
        try:
            company = await db.raw.companies.find_one({"id": company_id}, {"_id": 0}) if company_id else {}
            current_plan = normalize_plan_name((company.get("subscription") or {}).get("plan"))
            event_doc = {
                "id": str(uuid.uuid4()),
                "company_id": company_id,
                "user_id": user.get("id"),
                "user_email": user.get("email"),
                "event_name": event_name,
                "current_plan": current_plan,
                "target_plan": normalize_plan_name(target_plan) if target_plan else None,
                "source_feature": source_feature,
                "company_activities": company.get("activities") or ["eletricidade"],
                "metadata": meta or {},
                "timestamp": datetime.now(timezone.utc).isoformat(),
            }
            await db.raw.analytics_events.insert_one(event_doc)
        except Exception as e:
            logger.error("Erro ao registar analytics event: %s", str(e))

    @billing_router.get("/plans")
    async def get_available_plans():
        """List all SaaS subscription plans with 2026 monetization tiers."""
        return {
            "plans": list(PLANS.values()),
            "currency": "EUR",
            "stripe_configured": bool(get_stripe_key()),
        }

    @billing_router.get("/subscription")
    async def get_company_subscription(user=Depends(get_current_user)):
        """Get current company subscription status, plan details, entitlements and usage metrics."""
        company_id = user.get("company_id")
        if not company_id:
            raise HTTPException(status_code=400, detail="Empresa não identificada na sessão")

        company = await db.raw.companies.find_one({"id": company_id}, {"_id": 0})
        if not company:
            raise HTTPException(status_code=404, detail="Empresa não encontrada")

        sub_info = company.get("subscription") or {
            "plan": PLAN_START,
            "status": "active",
            "interval": "month",
            "trial_end": None,
            "current_period_end": (datetime.now(timezone.utc) + timedelta(days=30)).isoformat(),
            "cancel_at_period_end": False,
        }

        # Normaliza o plano (e.g. starter -> start, enterprise -> complete)
        raw_plan = sub_info.get("plan") or PLAN_START
        plan_id = normalize_plan_name(raw_plan)
        plan_meta = PLANS.get(plan_id, PLANS[PLAN_START])

        # Calcula os entitlements estruturados
        entitlements = get_plan_entitlements(plan_id, company)

        # Métricas de consumo real
        users_count = await db.raw.users.count_documents({"$or": [{"company_id": company_id}, {"company_access_ids": company_id}]})
        active_works_count = await db.raw.works.count_documents({"company_id": company_id, "status": {"$in": ["em_curso", "iniciado", "ativa", "ativo"]}})
        activities_count = len(company.get("activities") or ["eletricidade"])

        # Contagem mensal de faturas IA
        now = datetime.now(timezone.utc)
        start_of_month = now.replace(day=1, hour=0, minute=0, second=0).strftime("%Y-%m")
        ai_invoices_count = await db.raw.expenses.count_documents({
            "company_id": company_id,
            "created_at": {"$gte": start_of_month},
        })

        return {
            "subscription": {
                **sub_info,
                "plan": plan_id,
            },
            "plan": plan_meta,
            "entitlements": entitlements,
            "usage": {
                "users": {"current": users_count, "limit": plan_meta["limits"]["max_users"]},
                "active_works": {"current": active_works_count, "limit": plan_meta["limits"]["max_active_works"]},
                "activities": {"current": activities_count, "limit": plan_meta["limits"]["max_activities"]},
                "ai_invoices_this_month": {"current": ai_invoices_count, "limit": plan_meta["limits"]["max_ai_invoices_per_month"]},
            },
            "stripe_configured": bool(get_stripe_key()),
        }

    @billing_router.get("/entitlements")
    async def get_entitlements_endpoint(user=Depends(get_current_user)):
        """Endpoint rápido para validação de direitos de acesso e bloqueio de UI."""
        company_id = user.get("company_id")
        company = await db.raw.companies.find_one({"id": company_id}, {"_id": 0}) if company_id else None
        current_plan = normalize_plan_name((company or {}).get("subscription", {}).get("plan"))
        return get_plan_entitlements(current_plan, company)

    @billing_router.post("/track")
    async def track_monetization_event(input: TrackEventInput, user=Depends(get_current_user)):
        """Grava evento de tracking de intenção e conversão."""
        company_id = user.get("company_id")
        await _log_monetization_event(
            company_id=company_id,
            user=user,
            event_name=input.event_name,
            target_plan=input.target_plan,
            source_feature=input.source_feature,
            meta=input.metadata
        )
        return {"success": True}

    @billing_router.post("/create-checkout-session")
    async def create_checkout_session(input: CheckoutSessionInput, request: Request, user=Depends(get_current_user)):
        """Create Stripe Checkout Session for subscription with immediate upgrade fallback."""
        company_id = user.get("company_id")
        if not company_id:
            raise HTTPException(status_code=400, detail="Empresa não identificada")

        target_plan_id = normalize_plan_name(input.plan_id)
        plan = PLANS.get(target_plan_id)
        if not plan:
            raise HTTPException(status_code=400, detail="Plano inválido")

        company = await db.raw.companies.find_one({"id": company_id}, {"_id": 0})
        origin = request.headers.get("origin") or "https://app-domos.up.railway.app"
        success_url = input.success_url or f"{origin}/planos?session_id={{CHECKOUT_SESSION_ID}}&success=true"
        cancel_url = input.cancel_url or f"{origin}/planos?canceled=true"

        # Log do início de checkout
        await _log_monetization_event(
            company_id=company_id,
            user=user,
            event_name="upgrade_started",
            target_plan=target_plan_id,
            source_feature=input.source_feature,
        )

        stripe_key = get_stripe_key()
        if not stripe_key:
            logger.warning("Stripe key ausente. Aplicando upgrade simulado imediato para a empresa %s", company_id)
            period_end = (datetime.now(timezone.utc) + timedelta(days=365 if input.interval == "year" else 30)).isoformat()
            await db.raw.companies.update_one(
                {"id": company_id},
                {"$set": {
                    "subscription": {
                        "plan": target_plan_id,
                        "status": "active",
                        "interval": input.interval,
                        "current_period_end": period_end,
                        "updated_at": datetime.now(timezone.utc).isoformat(),
                    }
                }}
            )
            # Log de upgrade concluído
            await _log_monetization_event(
                company_id=company_id,
                user=user,
                event_name="upgrade_completed",
                target_plan=target_plan_id,
                source_feature=input.source_feature,
            )
            return {
                "url": success_url.replace("{CHECKOUT_SESSION_ID}", f"sim_{uuid.uuid4().hex[:12]}"),
                "simulated": True,
                "message": f"Plano {plan['name']} ativado com sucesso! As suas novas funcionalidades já estão disponíveis.",
            }

        stripe.api_key = stripe_key

        try:
            from country_engine import resolve_country, get_country_config
            country_code = resolve_country(company.get("country"))
            country_cfg = get_country_config(country_code)
            currency_code = country_cfg["currency"]["stripe_currency"]
            country_pricing = country_cfg["pricing"][target_plan_id]

            price_amount = int(country_pricing["cents_yearly"] if input.interval == "year" else country_pricing["cents_monthly"])
            
            customer_id = (company.get("subscription") or {}).get("stripe_customer_id")
            if not customer_id:
                customer = stripe.Customer.create(
                    email=user.get("email"),
                    name=company.get("name") or user.get("name"),
                    metadata={"company_id": company_id, "user_id": user.get("id"), "country": country_code},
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
                        "currency": currency_code,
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
                    "plan_id": target_plan_id,
                    "interval": input.interval,
                    "country": country_code,
                    "source_feature": input.source_feature or "",
                },
                success_url=success_url,
                cancel_url=cancel_url,
            )
            return {"url": session.url, "session_id": session.id}
        except Exception as e:
            logger.error("Erro ao criar Stripe checkout: %s", str(e))
            raise HTTPException(status_code=500, detail=f"Erro no processamento do Stripe: {str(e)}")

    @billing_router.post("/downgrade")
    async def request_downgrade(input: DowngradeInput, user=Depends(get_current_user)):
        """
        Executa o downgrade seguro com preservação total de património de dados.
        Nenhum dado é apagado; apenas os limites de acesso passam a vigorar.
        """
        company_id = user.get("company_id")
        if not company_id:
            raise HTTPException(status_code=400, detail="Empresa não identificada")

        target_plan_id = normalize_plan_name(input.target_plan)
        company = await db.raw.companies.find_one({"id": company_id}, {"_id": 0})
        if not company:
            raise HTTPException(status_code=404, detail="Empresa não encontrada")

        current_plan = normalize_plan_name((company.get("subscription") or {}).get("plan"))
        
        # Regista intenção / motivo no analytics
        await _log_monetization_event(
            company_id=company_id,
            user=user,
            event_name="downgrade_requested",
            target_plan=target_plan_id,
            meta={"reason": input.reason or "Sem motivo especificado"}
        )

        # Atualiza plano mantendo os dados intactos
        await db.raw.companies.update_one(
            {"id": company_id},
            {"$set": {
                "subscription.plan": target_plan_id,
                "subscription.status": "active",
                "subscription.downgraded_at": datetime.now(timezone.utc).isoformat(),
                "subscription.downgrade_reason": input.reason,
            }}
        )

        return {
            "success": True,
            "message": f"O seu plano foi atualizado para {PLANS[target_plan_id]['name']}. Todos os seus dados e histórico foram preservados com segurança.",
            "plan": target_plan_id,
        }

    @billing_router.post("/webhook")
    async def stripe_webhook(request: Request, stripe_signature: Optional[str] = Header(None, alias="stripe-signature")):
        """
        Webhook do Stripe para sincronização automática de assinaturas e pagamentos.
        Eventos tratados:
        - checkout.session.completed: Ativação inicial e upgrade
        - customer.subscription.updated: Renovação ou mudança de ciclo
        - customer.subscription.deleted: Cancelamento ao fim do ciclo
        - invoice.payment_succeeded: Sucesso no pagamento recorrente
        - invoice.payment_failed: Falha de pagamento
        """
        payload = await request.body()
        event = None

        stripe_webhook_secret = get_webhook_secret()
        if stripe_webhook_secret and stripe_signature:
            try:
                event = stripe.Webhook.construct_event(
                    payload, stripe_signature, stripe_webhook_secret
                )
            except Exception as e:
                logger.error("Erro ao validar assinatura do webhook Stripe: %s", str(e))
                raise HTTPException(status_code=400, detail=f"Webhook Error: {str(e)}")
        else:
            try:
                import json
                event = json.loads(payload)
            except Exception:
                raise HTTPException(status_code=400, detail="Invalid payload")

        event_type = event.get("type")
        data_object = event.get("data", {}).get("object", {})

        logger.info("Stripe webhook recebido: %s", event_type)

        # 1. Checkout Session Completed
        if event_type == "checkout.session.completed":
            metadata = data_object.get("metadata") or {}
            company_id = metadata.get("company_id")
            plan_id = normalize_plan_name(metadata.get("plan_id"))
            interval = metadata.get("interval", "month")
            customer_id = data_object.get("customer")
            subscription_id = data_object.get("subscription")

            if company_id and plan_id:
                period_end = (datetime.now(timezone.utc) + timedelta(days=365 if interval == "year" else 30)).isoformat()
                await db.raw.companies.update_one(
                    {"id": company_id},
                    {"$set": {
                        "subscription.plan": plan_id,
                        "subscription.status": "active",
                        "subscription.interval": interval,
                        "subscription.stripe_customer_id": customer_id,
                        "subscription.stripe_subscription_id": subscription_id,
                        "subscription.current_period_end": period_end,
                        "subscription.updated_at": datetime.now(timezone.utc).isoformat(),
                    }}
                )
                logger.info("Empresa %s ativada com sucesso no plano %s via Stripe", company_id, plan_id)

        # 2. Subscription Updated / Renewed
        elif event_type == "customer.subscription.updated":
            subscription_id = data_object.get("id")
            customer_id = data_object.get("customer")
            status = data_object.get("status")  # active, past_due, canceled
            current_period_end_ts = data_object.get("current_period_end")
            period_end = datetime.fromtimestamp(current_period_end_ts, timezone.utc).isoformat() if current_period_end_ts else None

            # Procura por stripe_customer_id ou stripe_subscription_id
            query = {"$or": [
                {"subscription.stripe_subscription_id": subscription_id},
                {"subscription.stripe_customer_id": customer_id},
            ]}
            await db.raw.companies.update_one(
                query,
                {"$set": {
                    "subscription.status": "active" if status in ("active", "trialing") else status,
                    "subscription.current_period_end": period_end,
                    "subscription.updated_at": datetime.now(timezone.utc).isoformat(),
                }}
            )

        # 3. Subscription Deleted / Canceled
        elif event_type == "customer.subscription.deleted":
            subscription_id = data_object.get("id")
            customer_id = data_object.get("customer")
            query = {"$or": [
                {"subscription.stripe_subscription_id": subscription_id},
                {"subscription.stripe_customer_id": customer_id},
            ]}
            # Downgrade gracioso para Start sem apagar dados
            await db.raw.companies.update_one(
                query,
                {"$set": {
                    "subscription.plan": PLAN_START,
                    "subscription.status": "canceled",
                    "subscription.canceled_at": datetime.now(timezone.utc).isoformat(),
                    "subscription.updated_at": datetime.now(timezone.utc).isoformat(),
                }}
            )
            logger.info("Assinatura cancelada no Stripe. Empresa revertida para o plano Start com dados preservados.")

        # 4. Invoice Payment Failed
        elif event_type == "invoice.payment_failed":
            customer_id = data_object.get("customer")
            if customer_id:
                await db.raw.companies.update_one(
                    {"subscription.stripe_customer_id": customer_id},
                    {"$set": {
                        "subscription.status": "past_due",
                        "subscription.last_payment_failed_at": datetime.now(timezone.utc).isoformat(),
                    }}
                )

        return {"received": True}

    @billing_router.post("/create-portal-session")
    async def create_portal_session(input: PortalSessionInput, request: Request, user=Depends(get_current_user)):
        """Create Stripe Customer Portal session."""
        company_id = user.get("company_id")
        company = await db.raw.companies.find_one({"id": company_id}, {"_id": 0}) if company_id else None
        customer_id = ((company or {}).get("subscription") or {}).get("stripe_customer_id")

        origin = request.headers.get("origin") or "https://app-domos.up.railway.app"
        return_url = input.return_url or f"{origin}/planos"

        stripe_key = get_stripe_key()
        if not stripe_key or not customer_id:
            return {
                "url": return_url,
                "simulated": True,
                "message": "Em modo de demonstração. Altere os planos diretamente nesta página.",
            }

        try:
            stripe.api_key = stripe_key
            session = stripe.billing_portal.Session.create(
                customer=customer_id,
                return_url=return_url,
            )
            return {"url": session.url}
        except Exception as e:
            logger.error("Erro ao criar Stripe customer portal: %s", str(e))
            raise HTTPException(status_code=500, detail=str(e))

    return billing_router
