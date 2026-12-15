"""Aba Combate do mestre: iniciativa, inclusão manual e vida vão à sessão online."""

import json
import unittest
from pathlib import Path
from unittest.mock import patch

from tests.test_combat_regressions import MemoryManager, actor, session


class GMSession(unittest.IsolatedAsyncioTestCase):
    """Sala com a, b e c (iniciativas 18, 12 e 5), no turno de "b", e o mestre conectado."""

    async def asyncSetUp(self):
        from app.services.engine import GameLogic

        state = session(actor("a", initiative=18), actor("b", initiative=12), actor("c", initiative=5))
        state.turn_index = 1  # turno de "b"
        state.combatStarted = True  # combate em andamento
        self.manager = MemoryManager(state)
        self.engine = GameLogic(self.manager)
        self.gm = {"client_id": None, "role": None, "player_id": None}
        await self.send("GM_CONNECT", {"clientId": "gm-1"})

    async def send(self, kind, payload):
        with patch("app.managers.connection.manager", self.manager):
            await self.engine.handle_message("room", {"type": kind, "payload": payload}, self.gm)

    async def state(self):
        return await self.manager.get_state("room")


class GMInitiative(GMSession):
    async def test_new_initiative_reorders_and_keeps_the_active_turn(self):
        await self.send("GM_UPDATE_COMBATANT", {"clientId": "gm-1", "combatantId": "c", "field": "initiative", "value": 20})
        state = await self.state()
        self.assertEqual(state.turn_order, ["c", "a", "b"])
        self.assertEqual(state.turn_order[state.turn_index], "b", "o turno continua de quem era")
        self.assertEqual(state.combatants["c"].initiative, 20)
        self.assertEqual(self.manager.snapshots[-1]["turn_order"], ["c", "a", "b"], "todos recebem a nova ordem")
        self.assertEqual(state.combatants["c"].focus.current, 7, "a iniciativa não vai para o foco")

    async def test_manual_add_keeps_the_active_turn(self):
        await self.send("GM_ADD_NPC", {"clientId": "gm-1", **actor("d", initiative=25).model_dump()})
        state = await self.state()
        self.assertEqual(state.turn_order, ["d", "a", "b", "c"])
        self.assertEqual(state.turn_order[state.turn_index], "b")

    async def test_gm_hp_change_still_works(self):
        await self.send("GM_UPDATE_COMBATANT", {"clientId": "gm-1", "combatantId": "a", "field": "hp_current", "value": 15})
        self.assertEqual((await self.state()).combatants["a"].hp.current, 15)

    async def test_unknown_field_is_refused_without_changing_anything(self):
        before = (await self.state()).model_dump()
        with self.assertRaises(ValueError):
            await self.send("GM_UPDATE_COMBATANT", {"clientId": "gm-1", "combatantId": "a", "field": "armorClass", "value": 3})
        self.assertEqual((await self.state()).model_dump(), before)

    async def test_gm_focus_change_still_works(self):
        await self.send("GM_UPDATE_COMBATANT", {"clientId": "gm-1", "combatantId": "a", "field": "current_focus", "value": 2})
        state = await self.state()
        self.assertEqual((state.combatants["a"].focus.current, state.combatants["a"].initiative), (2, 18))


class GMCombatTabContract(GMSession):
    """Mensagens exatas que a aba Combate do mestre (app) envia, geradas pelo
    código do cliente: vida -5 em "a", iniciativa 20 em "c" e Adicionar Manual
    com iniciativa 25, tudo durante o turno de "b"."""

    async def test_client_messages_keep_focus_order_and_turn(self):
        fixture = Path(__file__).parent / "fixtures" / "gm_combat_tab_messages.json"
        for message in json.loads(fixture.read_text()):
            await self.send(message["type"], message["payload"])
        state = await self.state()
        names = [state.combatants[c].name for c in state.turn_order]
        self.assertEqual(names, ["Bandido", "c", "a", "b"])
        self.assertEqual(state.turn_order[state.turn_index], "b", "o turno não pula")
        self.assertEqual(state.combatants["a"].hp.current, 15)
        self.assertEqual((state.combatants["c"].initiative, state.combatants["c"].focus.current), (20, 7))
