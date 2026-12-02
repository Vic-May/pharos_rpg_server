"""Exaustão e carga (Livro de Regras): o servidor guarda e valida as ações."""

import unittest
from unittest.mock import patch

from app.models.domain import Combatant
from app.services.combat_utils import apply_burden_to_turn_actions, burden_block
from app.services.player_service import PlayerService
from tests.test_combat_regressions import MemoryManager, actor, session

ALL_ACTIONS = {"standard": True, "bonus": True, "reaction": True}


def player(identifier="hero", **updates):
    updates.setdefault("turnActions", dict(ALL_ACTIONS))
    return actor(identifier, type="player", **updates)


def resolve(attacker_id, cost_type, **extra):
    return {
        "attackerId": attacker_id,
        "targetId": "goblin",
        "actionName": "Golpe",
        "costType": cost_type,
        "damageAmount": 3,
        **extra,
    }


class BurdenRules(unittest.TestCase):
    def test_overloaded_loses_bonus_and_reaction(self):
        hero = player(encumbrance="overloaded")
        self.assertIsNone(burden_block(hero, "standard"))
        self.assertIsNotNone(burden_block(hero, "bonus"))
        self.assertIsNotNone(burden_block(hero, "reaction"))
        apply_burden_to_turn_actions(hero)
        self.assertEqual(hero.turnActions.model_dump(), {"standard": True, "bonus": False, "reaction": False})

    def test_unconscious_cannot_act(self):
        hero = player(exhaustionLevel=6)
        for cost in ("standard", "bonus", "reaction", "free"):
            self.assertIsNotNone(burden_block(hero, cost))
        apply_burden_to_turn_actions(hero)
        self.assertFalse(any(hero.turnActions.model_dump().values()))

    def test_defaults_keep_old_payloads_valid(self):
        hero = Combatant(**player().model_dump(exclude={"exhaustionLevel", "encumbrance"}))
        self.assertEqual((hero.exhaustionLevel, hero.encumbrance), (0, "light"))
        self.assertIsNone(burden_block(hero, "bonus"))

    def test_exhaustion_is_bounded(self):
        with self.assertRaises(ValueError):
            player(exhaustionLevel=7)


class BurdenInSession(unittest.IsolatedAsyncioTestCase):
    async def test_overloaded_bonus_attack_is_refused(self):
        hero = player(encumbrance="overloaded")
        goblin = actor("goblin")
        state = session(hero, goblin)
        with patch("app.managers.connection.manager", MemoryManager(state)):
            await PlayerService.resolve_action(state, resolve("hero", "bonus"))
            self.assertEqual(goblin.hp.current, 20)
            await PlayerService.resolve_action(state, resolve("hero", "standard"))
            self.assertEqual(goblin.hp.current, 17)

    async def test_unconscious_attack_is_refused(self):
        hero = player(exhaustionLevel=6)
        goblin = actor("goblin")
        state = session(hero, goblin)
        with patch("app.managers.connection.manager", MemoryManager(state)):
            await PlayerService.resolve_action(state, resolve("hero", "standard"))
            await PlayerService.resolve_action(state, resolve("hero", "free"))
        self.assertEqual(goblin.hp.current, 20)

    async def test_overloaded_cannot_change_stance(self):
        stance = {"id": "guard", "name": "Guarda", "benefit": "", "restriction": "", "maneuver": ""}
        hero = player(encumbrance="overloaded", stances=[stance])
        state = session(hero)
        with patch("app.managers.connection.manager", MemoryManager(state)):
            await PlayerService.change_stance(state, {"combatantId": "hero", "stanceId": "guard"})
        self.assertIsNone(hero.activeStanceId)

    async def test_new_turn_keeps_burden_blocks(self):
        hero = player(encumbrance="overloaded", turnActions={"standard": False, "bonus": False, "reaction": False})
        goblin = actor("goblin")
        state = session(goblin, hero)
        manager = MemoryManager(state)
        with patch("app.managers.connection.manager", manager):
            await PlayerService.next_turn(state)
        self.assertEqual(hero.turnActions.model_dump(), {"standard": True, "bonus": False, "reaction": False})
        turn = next(payload for kind, payload in manager.events if kind == "TURN_UPDATE")
        self.assertFalse(turn["turnActions"]["bonus"])

    async def test_update_burden_changes_maxima_speed_and_actions(self):
        hero = player(hp={"current": 18, "max": 20}, focus={"current": 9, "max": 9})
        state = session(hero)
        payload = {
            "combatantId": "hero",
            "exhaustionLevel": 4,
            "encumbrance": "overloaded",
            "hp": {"current": 10, "max": 10},
            "focus": {"current": 4, "max": 4},
            "speed": "0,75m",
        }
        with patch("app.managers.connection.manager", MemoryManager(state)):
            await PlayerService.update_burden(state, payload)
        self.assertEqual((hero.exhaustionLevel, hero.encumbrance, hero.speed), (4, "overloaded", "0,75m"))
        self.assertEqual((hero.hp.current, hero.hp.max), (10, 10))
        self.assertEqual((hero.focus.current, hero.focus.max), (4, 4))
        self.assertEqual(hero.turnActions.model_dump(), {"standard": True, "bonus": False, "reaction": False})
        self.assertIn("Exaustão 0 → 4", " ".join(state.logs))

    async def test_update_burden_does_not_raise_current_values(self):
        hero = player(hp={"current": 3, "max": 10}, focus={"current": 1, "max": 4}, exhaustionLevel=4)
        state = session(hero)
        payload = {
            "combatantId": "hero",
            "exhaustionLevel": 1,
            "encumbrance": "light",
            "hp": {"current": 20, "max": 20},
            "focus": {"current": 9, "max": 9},
        }
        with patch("app.managers.connection.manager", MemoryManager(state)):
            await PlayerService.update_burden(state, payload)
        self.assertEqual((hero.hp.current, hero.hp.max), (3, 20))
        self.assertEqual((hero.focus.current, hero.focus.max), (1, 9))

    async def test_update_burden_ignores_npcs(self):
        goblin = actor("goblin")
        state = session(goblin)
        payload = {
            "combatantId": "goblin",
            "exhaustionLevel": 6,
            "encumbrance": "overloaded",
            "hp": {"current": 1, "max": 1},
            "focus": {"current": 0, "max": 0},
        }
        with patch("app.managers.connection.manager", MemoryManager(state)):
            await PlayerService.update_burden(state, payload)
        self.assertEqual(goblin.exhaustionLevel, 0)

    async def test_reconnect_syncs_burden(self):
        old = player()
        incoming = player(exhaustionLevel=2, encumbrance="overloaded", speed="0,75m")
        state = session(old)
        with patch("app.managers.connection.manager", MemoryManager(state)):
            await PlayerService.join_session(state, {"combatant": incoming.model_dump()})
        self.assertEqual((old.exhaustionLevel, old.encumbrance, old.speed), (2, "overloaded", "0,75m"))
        self.assertFalse(old.turnActions.bonus)
