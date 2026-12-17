"""
Endpoints extra do Portal Técnico:
- Ponto (clock in/out) → collection `attendance`
- Chat/Mensagens (técnico ↔ escritório) → collection `tech_messages`
- Agenda (obras/appointments do técnico)
- Perfil pessoal + upload de fotos
"""
from fastapi import APIRouter, Depends, HTTPException, UploadFile, File, Form, Request, BackgroundTasks
from fastapi.responses import FileResponse
from pydantic import BaseModel
from typing import List, Optional, Literal
from datetime import datetime, timezone, date as date_cls
from pathlib import Path
import os
import uuid
import shutil
import logging
import jwt
from multitenancy import resolve_company_context

# Ponto action labels/emojis (module-level constants)
PONTO_ACTION_LABELS = {"in": "ENTRADA", "out": "SAÍDA", "break_start": "INÍCIO PAUSA", "break_end": "FIM PAUSA"}
PONTO_ACTION_EMOJIS = {"in": "🟢", "out": "🔴", "break_start": "☕", "break_end": "🔵"}

logger = logging.getLogger(__name__)
ACTIVE_COMPANY_COOKIE = "active_company_id"

# Directório para fotos de obras
BASE_DIR = Path(__file__).resolve().parent
UPLOAD_DIR = BASE_DIR / "uploads" / "tech_photos"
UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
ALLOWED_EXT = {"jpg", "jpeg", "png", "webp", "heic", "heif"}
MAX_FILE_MB = 10


# ------------ Modelos ------------
class ClockPunch(BaseModel):
    action: Literal['in', 'out', 'break_start', 'break_end']
    work_id: Optional[str] = None
    note: Optional[str] = None
    latitude: Optional[float] = None
    longitude: Optional[float] = None
    address: Optional[str] = None


class TechMessageCreate(BaseModel):
    text: str
    work_id: Optional[str] = None


# ------------ Helpers ------------
def _today_iso():
    return date_cls.today().isoformat()


def _now_iso():
    return datetime.now(timezone.utc).isoformat()


def _get_tech_user_dep(db):
    """Factory pública para expor a dependência get_tech_user a outros módulos."""
    JWT_SECRET = os.environ["JWT_SECRET"]
    JWT_ALGO = "HS256"

    def _get_requested_company_id(request: Request) -> str | None:
        header_value = (request.headers.get("x-company-id") or "").strip()
        if header_value:
            return header_value
        cookie_value = (request.cookies.get(ACTIVE_COMPANY_COOKIE) or "").strip()
        return cookie_value or None

    async def get_tech_user(request: Request):
        auth = request.headers.get("Authorization", "")
        if not auth.startswith("Bearer "):
            raise HTTPException(status_code=401, detail="Não autenticado")
        try:
            payload = jwt.decode(auth[7:], JWT_SECRET, algorithms=[JWT_ALGO])
            ttype = payload.get("type")
            preferred_company_id = _get_requested_company_id(request)
            if ttype == "tech":
                emp = await db.employees.find_one({"id": payload["sub"]}, {"_id": 0, "password_hash": 0})
                if not emp or not emp.get("active", True):
                    raise HTTPException(status_code=401, detail="Funcionário inactivo")
                company_context = await resolve_company_context(db.raw, emp, preferred_company_id=preferred_company_id)
                return {**emp, "_is_admin": False, **company_context}
            elif ttype == "access":
                from bson import ObjectId as _OID
                u = await db.users.find_one({"_id": _OID(payload["sub"])})
                if not u:
                    raise HTTPException(status_code=403, detail="Utilizador não encontrado")
                is_admin = u.get("role") == "admin"
                perms = u.get("module_permissions") or {}
                if not is_admin and not perms.get("tech_portal"):
                    raise HTTPException(status_code=403, detail="Sem permissão para o portal técnico")
                company_context = await resolve_company_context(db.raw, u, preferred_company_id=preferred_company_id)
                return {
                    "id": str(u["_id"]),
                    "name": u.get("name"),
                    "email": u.get("email"),
                    "role": u.get("role"),
                    "_is_admin": True,
                    **company_context,
                }
            raise HTTPException(status_code=401, detail="Token inválido")
        except jwt.PyJWTError:
            raise HTTPException(status_code=401, detail="Token inválido ou expirado")

    return get_tech_user


def create_tech_extras_router(db, get_current_user):
    """Cria router com dependências independentes (tech auth próprio)."""
    tech_extra_router = APIRouter(prefix="/api/tech", tags=["tech-extras"])
    get_tech_user = _get_tech_user_dep(db)

    # ============================================================
    # PONTO (Timesheet / Clock in-out)
    # ============================================================
    @tech_extra_router.get("/timesheet/today")
    async def get_today_timesheet(user=Depends(get_tech_user)):
        emp_id = user.get("id")
        today = _today_iso()
        att = await db.attendance.find_one(
            {"employee_id": emp_id, "date": today}, {"_id": 0}
        )
        return att or {"employee_id": emp_id, "date": today, "punches": [], "total_hours": 0}

    @tech_extra_router.post("/timesheet/punch")
    async def punch_timesheet(input: ClockPunch, background_tasks: BackgroundTasks, user=Depends(get_tech_user)):
        emp_id = user.get("id")
        today = _today_iso()
        now = _now_iso()

        att = await db.attendance.find_one({"employee_id": emp_id, "date": today})
        punches = (att or {}).get("punches", [])
        punches.append({
            "id": str(uuid.uuid4()),
            "action": input.action,
            "at": now,
            "work_id": input.work_id,
            "note": input.note,
            "latitude": input.latitude,
            "longitude": input.longitude,
            "address": input.address,
        })

        # Calcula horas trabalhadas somando pares in→out
        total = 0.0
        stack = None
        for p in sorted(punches, key=lambda x: x["at"]):
            if p["action"] == "in" and stack is None:
                stack = datetime.fromisoformat(p["at"])
            elif p["action"] == "out" and stack is not None:
                delta = (datetime.fromisoformat(p["at"]) - stack).total_seconds() / 3600
                total += max(0, delta)
                stack = None

        doc = {
            "employee_id": emp_id,
            "date": today,
            "punches": punches,
            "total_hours": round(total, 2),
            "updated_at": now,
        }
        if att:
            await db.attendance.update_one({"employee_id": emp_id, "date": today}, {"$set": doc})
        else:
            doc["id"] = str(uuid.uuid4())
            doc["created_at"] = now
            await db.attendance.insert_one(doc)

        doc.pop("_id", None)

        # Telegram notification for ponto entries — uses PONTO BOT
        try:
            from service_orders import send_ponto_notification
            emoji = PONTO_ACTION_EMOJIS.get(input.action, "📍")
            label = PONTO_ACTION_LABELS.get(input.action, input.action.upper())
            hora = datetime.fromisoformat(now).strftime("%H:%M")
            msg = f"{emoji} <b>{user.get('name', '')}</b> registou <b>{label}</b>\n⏰ Hora: {hora}"
            if input.address:
                msg += f"\n📍 Local: {input.address}"
            elif input.latitude and input.longitude:
                msg += f"\n📍 GPS: {input.latitude:.5f}, {input.longitude:.5f}"
            await send_ponto_notification(msg)
        except Exception as e:
            import logging as _log
            _log.getLogger(__name__).warning(f"Ponto bot notification failed: {e}")

        return doc

    @tech_extra_router.get("/timesheet/week")
    async def get_week_timesheet(user=Depends(get_tech_user)):
        """Últimos 7 dias."""
        from datetime import timedelta
        emp_id = user.get("id")
        today = date_cls.today()
        dates = [(today - timedelta(days=i)).isoformat() for i in range(7)]
        recs = await db.attendance.find(
            {"employee_id": emp_id, "date": {"$in": dates}}, {"_id": 0}
        ).sort("date", -1).to_list(20)
        return recs

    # ============================================================
    # AGENDA — Obras / Compromissos do técnico
    # ============================================================
    @tech_extra_router.get("/works/my")
    async def list_my_works(user=Depends(get_tech_user)):
        emp_id = user.get("id")
        # Obras onde o técnico está atribuído (assigned_employee_ids)
        works = await db.works.find(
            {"$or": [
                {"assigned_employee_ids": emp_id},
                {"assigned_employees": emp_id},
                {"team_member_ids": emp_id},
            ]},
            {"_id": 0}
        ).sort("scheduled_date", 1).to_list(100)
        return works

    @tech_extra_router.get("/appointments/my")
    async def list_my_appointments(user=Depends(get_tech_user)):
        """Agenda do portal técnico.

        - Admin em modo supervisor: pode ver todos os compromissos, incluindo contas previstas.
        - Técnico real: vê apenas compromissos operacionais atribuídos a si, nunca pagamentos futuros.
        """
        emp_id = user.get("id")
        from datetime import timedelta
        today = date_cls.today()
        end = (today + timedelta(days=30)).isoformat()
        date_filter = {"date": {"$gte": today.isoformat(), "$lte": end}}
        if user.get("_is_admin"):
            q = date_filter
        else:
            q = {
                **date_filter,
                "employee_ids": emp_id,
                "is_predicted_bill": {"$ne": True},
            }
        appts = await db.appointments.find(q, {"_id": 0}).sort("date", 1).to_list(200)
        return appts

    # ============================================================
    # EXECUÇÃO DA OBRA (read-only)
    # ============================================================
    @tech_extra_router.get("/works")
    async def tech_list_works(user=Depends(get_tech_user)):
        """Lista todas as obras (light). Read-only para técnicos."""
        works = await db.works.find({}, {"_id": 0}).sort("created_at", -1).to_list(500)
        # calcular progresso rápido
        result = []
        for w in works:
            items = w.get("items") or []
            sale_total = 0.0
            executed = 0.0
            done = in_prog = pending = 0
            for it in items:
                qty = float(it.get("quantity") or 0)
                uc = float(it.get("predicted_unit_cost") or 0)
                marg = float(it.get("margin") or 0)
                line_sale = uc * (1 + marg) * qty
                sale_total += line_sale
                st = it.get("execution_status") or "pending"
                exec_q = float(it.get("executed_quantity") or 0)
                if st == "done":
                    done += 1
                    executed += line_sale
                elif st == "in_progress":
                    in_prog += 1
                    executed += (line_sale * (exec_q / qty)) if qty > 0 else 0
                else:
                    pending += 1
            pct = round((executed / sale_total * 100) if sale_total > 0 else 0, 1)
            result.append({
                "id": w.get("id"),
                "title": w.get("title"),
                "client_name": w.get("client_name"),
                "status": w.get("status"),
                "start_date": w.get("start_date"),
                "items_total": len(items),
                "items_done": done,
                "items_in_progress": in_prog,
                "items_pending": pending,
                "execution_pct": pct,
            })
        return result

    @tech_extra_router.get("/works/{work_id}/execution")
    async def tech_work_execution(work_id: str, user=Depends(get_tech_user)):
        w = await db.works.find_one({"id": work_id}, {"_id": 0})
        if not w:
            raise HTTPException(status_code=404, detail="Obra não encontrada")
        # Agendamentos associados a esta obra (próximos e recentes)
        appts = await db.appointments.find({"work_id": work_id}, {"_id": 0}).sort("date", -1).limit(20).to_list(20)
        return {
            "id": w.get("id"),
            "title": w.get("title"),
            "client_name": w.get("client_name"),
            "client_phone": w.get("client_phone"),
            "status": w.get("status"),
            "notes": w.get("notes"),
            "start_date": w.get("start_date"),
            "end_date": w.get("end_date"),
            "appointments": appts,
            "items": [{
                "id": it.get("id"),
                "name": it.get("name"),
                "category": it.get("category"),
                "unit": it.get("unit"),
                "quantity": it.get("quantity"),
                "executed_quantity": it.get("executed_quantity", 0),
                "execution_status": it.get("execution_status", "pending"),
                "is_extra": it.get("is_extra", False),
            } for it in (w.get("items") or [])],
        }

    # ============================================================
    # CHAT / MENSAGENS
    # ============================================================
    @tech_extra_router.get("/messages")
    async def list_messages(user=Depends(get_tech_user)):
        """Todas as mensagens deste técnico (com o escritório)."""
        emp_id = user.get("id")
        msgs = await db.tech_messages.find(
            {"employee_id": emp_id}, {"_id": 0}
        ).sort("created_at", 1).to_list(500)
        # marca como lidas pelo técnico
        await db.tech_messages.update_many(
            {"employee_id": emp_id, "from_role": "admin", "read_by_tech": {"$ne": True}},
            {"$set": {"read_by_tech": True}}
        )
        return msgs

    @tech_extra_router.post("/messages")
    async def create_tech_message(input: TechMessageCreate, background_tasks: BackgroundTasks, user=Depends(get_tech_user)):
        emp_id = user.get("id")
        doc = {
            "id": str(uuid.uuid4()),
            "employee_id": emp_id,
            "employee_name": user.get("name"),
            "from_role": "tech",
            "text": input.text,
            "work_id": input.work_id,
            "read_by_tech": True,
            "read_by_admin": False,
            "created_at": _now_iso(),
        }
        await db.tech_messages.insert_one(doc)
        doc.pop("_id", None)
        # Notificar todos os admins
        try:
            from notifications import create_notification
            admins = await db.users.find({"role": "admin"}, {"password_hash": 0}).to_list(50)
            preview = (input.text or "")[:80]
            for a in admins:
                admin_id = str(a.get("_id") or a.get("id") or "")
                if not admin_id:
                    continue
                await create_notification(
                    db, user_id=admin_id, user_kind="user", type="chat",
                    title=f"Nova mensagem de {user.get('name', 'técnico')}",
                    message=preview,
                    link="/mensagens-tecnicos",
                    meta={"employee_id": emp_id, "message_id": doc["id"]},
                )
        except Exception as e:
            import logging as _log
            _log.getLogger(__name__).warning(f"notify admins on tech message failed: {e}")
        # Push notification to admins
        try:
            from push_notifications import send_push_to_role, PushMessage
            preview = (input.text or "")[:60]
            background_tasks.add_task(send_push_to_role, db, "admin", PushMessage(
                title=f"💬 {user.get('name', 'Técnico')}",
                body=preview,
                tag=f"chat-{emp_id}",
                url="/mensagens-tecnicos",
            ))
        except Exception:
            pass
        return doc

    # Admin: ver todas as threads
    @tech_extra_router.get("/admin/messages/threads")
    async def list_message_threads_admin(user=Depends(get_current_user)):
        """Uma linha por técnico com contagem de não-lidas."""
        pipeline = [
            {"$sort": {"created_at": -1}},
            {"$group": {
                "_id": "$employee_id",
                "employee_name": {"$first": "$employee_name"},
                "last_message": {"$first": "$text"},
                "last_at": {"$first": "$created_at"},
                "unread": {"$sum": {"$cond": [
                    {"$and": [{"$eq": ["$from_role", "tech"]}, {"$ne": ["$read_by_admin", True]}]}, 1, 0
                ]}},
            }},
            {"$project": {"_id": 0, "employee_id": "$_id", "employee_name": 1, "last_message": 1, "last_at": 1, "unread": 1}},
            {"$sort": {"last_at": -1}}
        ]
        threads = await db.tech_messages.aggregate(pipeline).to_list(100)
        return threads

    @tech_extra_router.get("/admin/messages/{employee_id}")
    async def list_messages_admin(employee_id: str, user=Depends(get_current_user)):
        msgs = await db.tech_messages.find(
            {"employee_id": employee_id}, {"_id": 0}
        ).sort("created_at", 1).to_list(500)
        # marca como lidas pelo admin
        await db.tech_messages.update_many(
            {"employee_id": employee_id, "from_role": "tech", "read_by_admin": {"$ne": True}},
            {"$set": {"read_by_admin": True}}
        )
        return msgs

    @tech_extra_router.post("/admin/messages/{employee_id}")
    async def create_admin_message(employee_id: str, input: TechMessageCreate, background_tasks: BackgroundTasks, user=Depends(get_current_user)):
        emp = await db.employees.find_one({"id": employee_id}, {"_id": 0, "name": 1})
        if not emp:
            raise HTTPException(status_code=404, detail="Funcionário não encontrado")
        doc = {
            "id": str(uuid.uuid4()),
            "employee_id": employee_id,
            "employee_name": emp.get("name"),
            "from_role": "admin",
            "admin_name": user.get("name", "Escritório"),
            "text": input.text,
            "work_id": input.work_id,
            "read_by_tech": False,
            "read_by_admin": True,
            "created_at": _now_iso(),
        }
        await db.tech_messages.insert_one(doc)
        doc.pop("_id", None)
        # Notificar o técnico
        try:
            from notifications import create_notification
            await create_notification(
                db, user_id=employee_id, user_kind="employee", type="chat",
                title=f"Nova mensagem de {user.get('name', 'Escritório')}",
                message=(input.text or "")[:80],
                link="/tech/chat",
                meta={"message_id": doc["id"]},
            )
        except Exception as e:
            import logging as _log
            _log.getLogger(__name__).warning(f"notify tech on admin message failed: {e}")
        # Push notification to the technician
        try:
            from push_notifications import send_push_to_user, PushMessage
            preview = (input.text or "")[:60]
            background_tasks.add_task(send_push_to_user, db, employee_id, PushMessage(
                title=f"💬 {user.get('name', 'Escritório')}",
                body=preview,
                tag=f"chat-admin-{employee_id}",
                url="/tech/chat",
            ))
        except Exception:
            pass
        return doc

    # ============================================================
    # PERFIL
    # ============================================================
    @tech_extra_router.get("/profile")
    async def get_profile(user=Depends(get_tech_user)):
        if user.get("_is_admin"):
            # Admin em modo supervisor — devolve os próprios dados de admin
            return {
                "id": user.get("id"),
                "name": user.get("name"),
                "email": user.get("email"),
                "role": user.get("role"),
                "active": True,
                "_is_admin_view": True,
            }
        emp = await db.employees.find_one({"id": user.get("id")}, {"_id": 0, "password_hash": 0})
        if not emp:
            raise HTTPException(status_code=404, detail="Funcionário não encontrado")
        return emp

    # ============================================================
    # UPLOAD DE FOTOS (obra / material)
    # ============================================================
    @tech_extra_router.post("/upload/photo")
    async def upload_photo(
        file: UploadFile = File(...),
        guide_id: Optional[str] = Form(None),
        work_id: Optional[str] = Form(None),
        caption: Optional[str] = Form(None),
        user=Depends(get_tech_user),
    ):
        emp_id = user.get("id")
        if '.' not in (file.filename or ''):
            raise HTTPException(status_code=400, detail="Ficheiro sem extensão")
        ext = file.filename.rsplit(".", 1)[-1].lower()
        if ext not in ALLOWED_EXT:
            raise HTTPException(status_code=400, detail=f"Formato não suportado. Use: {', '.join(ALLOWED_EXT)}")

        # Validação de tamanho
        contents = await file.read()
        if len(contents) > MAX_FILE_MB * 1024 * 1024:
            raise HTTPException(status_code=413, detail=f"Ficheiro maior que {MAX_FILE_MB}MB")

        filename = f"{uuid.uuid4().hex}.{ext}"
        dest = UPLOAD_DIR / filename
        with open(dest, "wb") as f:
            f.write(contents)

        doc = {
            "id": str(uuid.uuid4()),
            "employee_id": emp_id,
            "filename": filename,
            "original_name": file.filename,
            "guide_id": guide_id,
            "work_id": work_id,
            "caption": caption,
            "url": f"/api/tech/photos/{filename}",
            "created_at": _now_iso(),
        }
        await db.tech_photos.insert_one(doc)
        doc.pop("_id", None)
        return doc

    @tech_extra_router.get("/photos/{filename}")
    async def get_photo(filename: str):
        # Público (protegido pelo hash uuid — segurança por obscuridade + serve renders locais)
        path = UPLOAD_DIR / filename
        if not path.exists():
            raise HTTPException(status_code=404, detail="Foto não encontrada")
        meta = await db.raw.tech_photos.find_one({"filename": filename}, {"_id": 0, "company_id": 1})
        if meta:
            import demo_core
            await demo_core.assert_company_live(db.raw, meta.get("company_id"))   # foto de demonstração terminada → 404
        return FileResponse(path)

    @tech_extra_router.get("/photos")
    async def list_my_photos(guide_id: Optional[str] = None, work_id: Optional[str] = None, user=Depends(get_tech_user)):
        q = {"employee_id": user.get("id")}
        if guide_id: q["guide_id"] = guide_id
        if work_id: q["work_id"] = work_id
        photos = await db.tech_photos.find(q, {"_id": 0}).sort("created_at", -1).to_list(200)
        return photos

    # ─── Técnico a Caminho ─────────────────────────────────────────────────────
    class OnMyWayInput(BaseModel):
        latitude: Optional[float] = None
        longitude: Optional[float] = None

    @tech_extra_router.post("/works/{work_id}/on-my-way")
    async def tech_on_my_way(work_id: str, data: OnMyWayInput, user=Depends(get_tech_user)):
        """O técnico clica 'Estou a Caminho' — notifica o cliente via WhatsApp."""
        import urllib.parse
        work = await db.works.find_one({"id": work_id}, {"_id": 0})
        if not work:
            raise HTTPException(status_code=404, detail="Obra não encontrada")

        tech_name = user.get("name") or user.get("email") or "O técnico"
        client_name = work.get("client_name") or "Cliente"
        work_title = work.get("title") or "obra"
        client_phone = work.get("client_phone") or work.get("contact_phone") or ""

        # Limpar telefone para formato E.164
        phone_clean = "".join(c for c in client_phone if c.isdigit())
        if phone_clean and not phone_clean.startswith("351"):
            phone_clean = f"351{phone_clean}"

        # Link Google Maps com localização do técnico
        maps_link = ""
        if data.latitude and data.longitude:
            maps_link = f"https://www.google.com/maps?q={data.latitude},{data.longitude}"

        # Mensagem para o cliente
        msg_parts = [f"Olá {client_name}! 👋"]
        msg_parts.append(f"\n{tech_name} está a caminho para a {work_title}.")
        if maps_link:
            msg_parts.append(f"\n📍 Localização atual: {maps_link}")
        msg_parts.append("\nChegada prevista em breve. Obrigado! 🙏")
        whatsapp_message = "".join(msg_parts)

        whatsapp_url = None
        if phone_clean:
            whatsapp_url = f"https://api.whatsapp.com/send?phone={phone_clean}&text={urllib.parse.quote(whatsapp_message)}"

        # Registo de notificação interna
        notif = {
            "id": str(uuid.uuid4()),
            "company_id": work.get("company_id") or user.get("company_id"),
            "work_id": work_id,
            "type": "tech_on_way",
            "message": f"{tech_name} está a caminho para a obra '{work_title}'.",
            "maps_link": maps_link,
            "client_phone": client_phone,
            "tech_name": tech_name,
            "created_at": _now_iso(),
            "read": False,
        }
        await db.notifications.insert_one(notif)

        return {
            "success": True,
            "whatsapp_url": whatsapp_url,
            "maps_link": maps_link,
            "message": whatsapp_message,
        }

    return tech_extra_router
