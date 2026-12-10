"""Aba Combate do mestre: iniciativa, inclusão manual e vida vão à sessão online."""

import unittest
from unittest.mock import patch

from tests.test_combat_regressions import MemoryManager, actor, session


class GMInitiative(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        from app.services.engine import GameLogic

        state = session(actor("a", initiative=18), actor("b", initiative=12), actor("c", initiative=5))
        state.turn_index = 1  # turno de "b"
        self.manager = MemoryManager(state)
        self.engine = GameLogic(self.manager)
        self.gm = {"client_id": None, "role": None, "player_id": None}
        await self.send("GM_CONNECT", {"clientId": "gm-1"})

    async def send(self, kind, payload):
        with patch("app.managers.connection.manager", self.manager):
            await self.engine.handle_message("room", {"type": kind, "payload": payload}, self.gm)

    async def state(self):
        return await self.manager.get_state("room")

    async def test_new_initiative_reorders_and_keeps_the_active_turn(self):
        await self.send("GM_UPDATE_COMBATANT", {"clientId": "gm-1", "combatantId": "c", "field": "initiative", "value": 20})
        state = await self.state()
        self.assertEqual(state.turn_order, ["c", "a", "b"])
        self.assertEqual(state.turn_order[state.turn_index], "b", "o turno continua de quem era")
        self.assertEqual(state.combatants["c"].initiative, 20)
        self.assertEqual(self.manager.snapshots[-1]["turn_order"], ["c", "a", "b"], "todos recebem a nova ordem")

    async def test_manual_add_keeps_the_active_turn(self):
        await self.send("GM_ADD_NPC", {"clientId": "gm-1", **actor("d", initiative=25).model_dump()})
        state = await self.state()
        self.assertEqual(state.turn_order, ["d", "a", "b", "c"])
        self.assertEqual(state.turn_order[state.turn_index], "b")

    async def test_gm_hp_change_still_works(self):
        await self.send("GM_UPDATE_COMBATANT", {"clientId": "gm-1", "combatantId": "a", "field": "hp_current", "value": 15})
        self.assertEqual((await self.state()).combatants["a"].hp.current, 15)
