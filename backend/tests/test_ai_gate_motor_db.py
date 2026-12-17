"""Regressão: um Database real do Motor/PyMongo não permite bool(); o gate não o pode testar como booleano."""
import asyncio

from motor.motor_asyncio import AsyncIOMotorClient

import ai_gate


class _Stop(Exception):
    pass


def test_require_ai_module_accepts_real_motor_database(monkeypatch):
    async def fake_has(raw, company_id, module_key):
        raise _Stop  # chegou à verificação do plano: passou o ponto que rebentava

    monkeypatch.setattr(ai_gate, "has_ai_module", fake_has)

    async def run():
        raw = AsyncIOMotorClient("mongodb://127.0.0.1:1", connect=False)["x"]  # sem rede
        try:
            await ai_gate.require_ai_module({"company_id": "c"}, "contabilista_ia", raw)
        except _Stop:
            return
        raise AssertionError("não chegou a has_ai_module")

    asyncio.run(run())
