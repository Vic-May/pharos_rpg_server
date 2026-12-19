"""Encerrar o combate pede iniciativa nova; quem não rolar recebe a do servidor."""

import random
import unittest
from unittest.mock import patch

from app.services.turn_order import resolve_pending_initiative
from tests.test_combat_regressions import MemoryManager, actor, session


class InitiativeReroll(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        from app.services.engine import GameLogic

        heroi = actor("heroi", type="player", initiative=17, initiativeBonus=4)
        maga = actor("maga", type="player", initiative=12)  # ficha antiga: sem initiativeBonus
        state = session(heroi, maga, actor("goblin", initiative=5))
        state.combatantOwners = {"heroi": "p-heroi", "maga": "p-maga"}
        state.combatStarted = True
        self.manager = MemoryManager(state)
        self.engine = GameLogic(self.manager)
        self.gm = {"client_id": None, "role": None, "player_id": None}
        await self.send("GM_CONNECT", {"clientId": "gm-1"})
        await self.send("END_COMBAT", {"clientId": "gm-1"})

    async def send(self, kind, payload, identity=None):
        with patch("app.managers.connection.manager", self.manager):
            await self.engine.handle_message("room", {"type": kind, "payload": payload}, identity or self.gm)

    async def state(self):
        return await self.manager.get_state("room")

    async def test_end_combat_marks_players_pending(self):
        s = await self.state()
        self.assertEqual(set(s.combatants), {"heroi", "maga"})
        self.assertTrue(all(c.initiativePending for c in s.combatants.values()))

    async def test_player_sets_own_initiative_once(self):
        player = {"client_id": "p-maga", "role": None, "player_id": None}
        await self.send("SET_INITIATIVE", {"clientId": "p-maga", "combatantId": "maga", "initiative": 19}, player)
        s = await self.state()
        self.assertEqual(s.combatants["maga"].initiative, 19)
        self.assertFalse(s.combatants["maga"].initiativePending)
        self.assertEqual(s.turn_order, ["maga", "heroi"], "a ordem segue a iniciativa nova")
        self.assertIn("🎲 maga rolou a iniciativa: 19.", s.logs)

        # Já resolvida: um segundo envio não muda nada.
        await self.send("SET_INITIATIVE", {"clientId": "p-maga", "combatantId": "maga", "initiative": 2}, player)
        self.assertEqual((await self.state()).combatants["maga"].initiative, 19)

    async def test_player_cannot_set_someone_else(self):
        player = {"client_id": "p-maga", "role": None, "player_id": None}
        with self.assertRaises(ValueError):
            await self.send("SET_INITIATIVE", {"clientId": "p-maga", "combatantId": "heroi", "initiative": 20}, player)
        self.assertTrue((await self.state()).combatants["heroi"].initiativePending)

    async def test_out_of_range_value_is_refused(self):
        player = {"client_id": "p-maga", "role": None, "player_id": None}
        with self.assertRaises(ValueError):
            await self.send("SET_INITIATIVE", {"clientId": "p-maga", "combatantId": "maga", "initiative": 500}, player)

    async def test_enemy_entry_rolls_for_pending_players(self):
        player = {"client_id": "p-maga", "role": None, "player_id": None}
        await self.send("SET_INITIATIVE", {"clientId": "p-maga", "combatantId": "maga", "initiative": 3}, player)
        with patch("app.services.turn_order.random.randint", return_value=11):
            await self.send("GM_ADD_NPC", {"clientId": "gm-1", **actor("orc", initiative=9).model_dump()})
        s = await self.state()
        self.assertEqual(s.combatants["heroi"].initiative, 15, "d20 (11) + bônus da ficha (4)")
        self.assertFalse(s.combatants["heroi"].initiativePending)
        self.assertEqual(s.combatants["maga"].initiative, 3, "quem rolou mantém o valor")
        self.assertEqual(s.turn_order, ["heroi", "orc", "maga"])
        self.assertIn("🎲 Iniciativa de heroi (rolada pelo servidor): D20 (11) + 4 = 15", s.logs)

    async def test_gm_edit_clears_pending(self):
        await self.send("GM_UPDATE_COMBATANT", {"clientId": "gm-1", "combatantId": "heroi", "field": "initiative", "value": 8})
        self.assertFalse((await self.state()).combatants["heroi"].initiativePending)

    async def test_reconnect_keeps_pending_and_updates_bonus(self):
        sheet = actor("heroi", type="player", initiative=17, initiativeBonus=6).model_dump()
        player = {"client_id": "p-heroi", "role": None, "player_id": None}
        await self.send("JOIN_SESSION", {"clientId": "p-heroi", "combatant": sheet}, player)
        heroi = (await self.state()).combatants["heroi"]
        self.assertTrue(heroi.initiativePending)
        self.assertEqual(heroi.initiativeBonus, 6)


class ResolvePending(unittest.TestCase):
    def test_legacy_sheet_uses_dexterity(self):
        maga = actor("maga", type="player", initiativePending=True,
                     attributes={"Destreza": {"name": "Destreza", "value": 6, "modifier": -2}})
        state = session(maga)
        resolve_pending_initiative(state, random.Random(0))
        rolled = random.Random(0).randint(1, 20)
        self.assertEqual(state.combatants["maga"].initiative, rolled - 2)
        self.assertIn(f"D20 ({rolled}) - 2 = {rolled - 2}", state.logs[-1])
