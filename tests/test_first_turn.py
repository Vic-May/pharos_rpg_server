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


STANCE = {"id": "guard", "name": "Guarda", "benefit": "", "restriction": "", "maneuver": ""}


class FirstTurnActions(unittest.IsolatedAsyncioTestCase):
    """Quem age no 1º turno (além de atacar ou passar o turno) também começa o combate."""

    def fight(self, first):
        # Combate montado, ninguém agiu: vez do primeiro, com um NPC na ordem.
        others = [actor("goblin", initiative=10)] if first.type != "npc" else [actor("hero", type="player", initiative=10)]
        state = session(first, *others)
        return state

    async def late_entry_keeps_turn(self, state, first_id):
        late = actor("late", initiative=40)
        state.combatants["late"] = late
        add_to_turn_order(state, late)
        self.assertEqual(state.turn_order[0], "late")
        self.assertEqual(active(state), first_id, "quem entra depois não toma o turno")

    async def run_with(self, state, action):
        with patch("app.managers.connection.manager", MemoryManager(state)):
            await action()

    async def test_stance_change(self):
        hero = actor("hero", type="player", initiative=20, stances=[STANCE],
                     turnActions={"standard": True, "bonus": True, "reaction": True})
        state = self.fight(hero)
        await self.run_with(state, lambda: PlayerService.change_stance(state, {"combatantId": "hero", "stanceId": "guard"}))
        self.assertTrue(state.combatStarted)
        await self.late_entry_keeps_turn(state, "hero")

    async def test_area_save_request(self):
        ogre = actor("ogre", initiative=20, turnActions={"standard": True, "bonus": True, "reaction": True})
        state = self.fight(ogre)
        await self.run_with(state, lambda: PlayerService.request_saving_throw(state, {
            "attackerId": "ogre", "attribute": "Destreza", "saveDC": 13, "targetIds": ["hero"], "costType": "standard"}))
        self.assertTrue(state.combatStarted)
        await self.late_entry_keeps_turn(state, "ogre")

    async def test_condition_save(self):
        hero = actor("hero", type="player", initiative=20, conditions=[{
            "id": "p", "name": "Envenenado", "appliedAtTurn": 0, "sourceId": "gm", "description": "",
            "saveAttribute": "Constituição", "saveDC": 12, "saveTiming": "start"}])
        state = self.fight(hero)
        await self.run_with(state, lambda: PlayerService.condition_save(state, {"combatantId": "hero", "conditionId": "p", "roll": 15}))
        self.assertTrue(state.combatStarted)
        await self.late_entry_keeps_turn(state, "hero")

    async def test_death_save(self):
        hero = actor("hero", type="player", initiative=20, hp={"current": 0, "max": 20})
        state = self.fight(hero)
        await self.run_with(state, lambda: PlayerService.roll_death_save(state, {"combatantId": "hero", "rollValue": 10}))
        self.assertTrue(state.combatStarted)
        await self.late_entry_keeps_turn(state, "hero")

    async def test_players_waiting_in_the_room_do_not_start_the_combat(self):
        # Só jogadores: trocar de postura enquanto espera não começa o combate.
        hero = actor("hero", type="player", initiative=5, stances=[STANCE],
                     turnActions={"standard": True, "bonus": True, "reaction": True})
        state = session(hero, actor("mage", type="player", initiative=3))
        await self.run_with(state, lambda: PlayerService.change_stance(state, {"combatantId": "hero", "stanceId": "guard"}))
        self.assertFalse(state.combatStarted)
        ogre = actor("ogre", initiative=20)
        state.combatants["ogre"] = ogre
        add_to_turn_order(state, ogre)
        self.assertEqual(active(state), "ogre", "o combate começa pela maior iniciativa")

    async def test_someone_else_acting_off_turn_does_not_start_the_combat(self):
        mage = actor("mage", type="player", initiative=5, stances=[STANCE],
                     turnActions={"standard": True, "bonus": True, "reaction": True})
        state = session(actor("goblin", initiative=20), mage)  # vez do goblin
        await self.run_with(state, lambda: PlayerService.change_stance(state, {"combatantId": "mage", "stanceId": "guard"}))
        self.assertFalse(state.combatStarted)
