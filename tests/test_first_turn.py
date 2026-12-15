"""O combate começa pela maior iniciativa, mesmo depois de um combate anterior."""

import asyncio
import json
import unittest
from unittest.mock import patch

from app.models.domain import CombatSession
from app.services.engine import GameLogic
from app.services.gm_service import GMService
from app.services.player_service import PlayerService
from app.services.turn_order import add_to_turn_order
from tests.test_combat_regressions import MemoryManager, actor, session


def active(state):
    return state.turn_order[state.turn_index]


class FirstTurn(unittest.IsolatedAsyncioTestCase):
    async def test_before_anyone_acts_the_highest_initiative_starts(self):
        # O jogador com iniciativa 5 entra primeiro; o goblin (18) entra depois.
        state = session(actor("hero", type="player", initiative=5))
        state.combatants["goblin"] = actor("goblin", initiative=18)
        add_to_turn_order(state, state.combatants["goblin"])
        self.assertEqual(state.turn_order, ["goblin", "hero"])
        self.assertEqual(active(state), "goblin")

    async def test_leftover_from_the_last_combat_does_not_keep_the_turn(self):
        hero = actor("hero", type="player", initiative=5)
        mage = actor("mage", type="player", initiative=14)
        state = session(hero, mage)
        state.turn_order = ["mage", "hero"]
        state.turn_index = 1  # o combate anterior parou na vez do herói
        state.combatStarted = True
        with patch("app.managers.connection.manager", MemoryManager(state)):
            await GMService.end_combat(state)
        self.assertFalse(state.combatStarted)
        self.assertEqual(active(state), "mage", "volta para a maior iniciativa")

        ogre = actor("ogre", initiative=20)
        state.combatants["ogre"] = ogre
        add_to_turn_order(state, ogre)
        self.assertEqual(active(state), "ogre", "o novo combate começa pelo 20")

    async def test_once_the_combat_runs_the_active_turn_is_kept(self):
        state = session(actor("a", initiative=15), actor("b", initiative=10))
        state.turn_order = ["a", "b"]
        with patch("app.managers.connection.manager", MemoryManager(state)):
            await PlayerService.next_turn(state)
        self.assertTrue(state.combatStarted)
        self.assertEqual(active(state), "b")
        late = actor("late", initiative=30)
        state.combatants["late"] = late
        add_to_turn_order(state, late)
        self.assertEqual(active(state), "b", "quem entra no meio não rouba o turno")


class LegacyManager(MemoryManager):
    """Redis com um snapshot salvo antes do campo `combatStarted`."""

    def __init__(self, state):
        super().__init__(state)
        raw = json.loads(self.raw)
        raw.pop("combatStarted")
        self.raw = json.dumps(raw)

    async def get_state(self, session_id):
        await asyncio.sleep(0)
        return CombatSession.load_json(self.raw)


class LegacySnapshots(unittest.IsolatedAsyncioTestCase):
    """Sessões salvas antes do deploy: o combate em andamento não perde o turno."""

    def running_combat(self):
        # Combate em andamento: vez do herói (índice 1), goblin e herói na ordem.
        state = session(actor("goblin", initiative=18), actor("hero", type="player", initiative=12))
        state.turn_index = 1
        state.gmClientId = "gm-1"
        return state

    async def send(self, manager, *messages):
        engine = GameLogic(manager)
        with patch("app.managers.connection.manager", manager):
            for message in messages:
                await engine.handle_message("room", message, {"client_id": None, "role": None, "player_id": None})
        return await manager.get_state("room")

    def test_loading_a_legacy_snapshot(self):
        running = LegacyManager(self.running_combat())
        self.assertTrue(CombatSession.load_json(running.raw).combatStarted, "já há NPC na ordem")
        players_only = LegacyManager(session(actor("hero", type="player"), actor("mage", type="player")))
        self.assertFalse(CombatSession.load_json(players_only.raw).combatStarted)
        empty = LegacyManager(session())
        self.assertFalse(CombatSession.load_json(empty.raw).combatStarted)
        # Segundo turno de NPC ("id::2") também conta.
        second = self.running_combat()
        second.turn_order = ["goblin::2", "hero"]
        self.assertTrue(CombatSession.load_json(LegacyManager(second).raw).combatStarted)
        # Snapshot novo: o valor salvo vale, sem inferência.
        fresh = self.running_combat()
        fresh.combatStarted = False
        self.assertFalse(CombatSession.load_json(fresh.model_dump_json()).combatStarted)

    async def test_npc_joining_a_legacy_running_combat_keeps_the_turn(self):
        dragon = actor("dragon", initiative=25).model_dump()
        state = await self.send(LegacyManager(self.running_combat()),
                                {"type": "GM_ADD_NPC", "payload": {"clientId": "gm-1", **dragon}})
        self.assertEqual(state.turn_order[0], "dragon")
        self.assertEqual(active(state), "hero")
        self.assertTrue(state.combatStarted, "o snapshot salvo agora tem o campo")

    async def test_reconnection_in_a_legacy_running_combat_keeps_the_turn(self):
        hero = actor("hero", type="player", initiative=12).model_dump()
        mage = actor("mage", type="player", initiative=30).model_dump()
        state = await self.send(
            LegacyManager(self.running_combat()),
            {"type": "JOIN_SESSION", "payload": {"clientId": "p-hero", "combatant": hero}},
            {"type": "JOIN_SESSION", "payload": {"clientId": "p-mage", "combatant": mage}},
        )
        self.assertEqual(state.turn_order[0], "mage")
        self.assertEqual(active(state), "hero")

    async def test_legacy_players_only_session_starts_at_the_highest_initiative(self):
        legacy = session(actor("hero", type="player", initiative=5))
        legacy.gmClientId = "gm-1"
        ogre = actor("ogre", initiative=20).model_dump()
        state = await self.send(LegacyManager(legacy), {"type": "GM_ADD_NPC", "payload": {"clientId": "gm-1", **ogre}})
        self.assertEqual(active(state), "ogre")
        self.assertFalse(state.combatStarted)

    async def test_after_end_combat_the_next_combat_starts_fresh_and_then_keeps_its_turn(self):
        manager = LegacyManager(self.running_combat())
        ogre = actor("ogre", initiative=20).model_dump()
        late = actor("late", initiative=40).model_dump()
        state = await self.send(manager, {"type": "END_COMBAT", "payload": {"clientId": "gm-1"}})
        self.assertFalse(state.combatStarted)
        state = await self.send(manager, {"type": "GM_ADD_NPC", "payload": {"clientId": "gm-1", **ogre}})
        self.assertEqual(active(state), "ogre", "o novo combate começa pela maior iniciativa")
        state = await self.send(manager, {"type": "END_TURN", "payload": {"clientId": "gm-1"}})
        self.assertTrue(state.combatStarted)
        self.assertEqual(active(state), "hero")
        state = await self.send(manager, {"type": "GM_ADD_NPC", "payload": {"clientId": "gm-1", **late}})
        self.assertEqual(active(state), "hero", "com o combate rodando, quem entra não rouba o turno")
