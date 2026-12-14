"""Multiataque: vários ataques na mesma ação, pagando a ação uma vez só."""

import unittest
from unittest.mock import patch

from pydantic import ValidationError

from app.services.player_service import PlayerService
from tests.test_combat_regressions import MemoryManager, actor, session


class Multiattack(unittest.TestCase):
    def test_attacks_per_action_defaults_to_one_and_is_capped(self):
        self.assertEqual(actor("lobo").attacksPerAction, 1)
        self.assertEqual(actor("hidra", attacksPerAction=5).attacksPerAction, 5)
        with self.assertRaises(ValidationError):
            actor("x", attacksPerAction=6)
        with self.assertRaises(ValidationError):
            actor("x", attacksPerAction=0)


class MultiattackInSession(unittest.IsolatedAsyncioTestCase):
    async def test_follow_up_attacks_are_free_and_the_action_is_spent_once(self):
        hydra = actor("hidra", attacksPerAction=3, turnActions={"standard": True, "bonus": True, "reaction": True})
        hero = actor("hero", type="player", hp={"current": 30, "max": 30})
        state = session(hydra, hero)

        def bite(cost):
            return {"attackerId": "hidra", "targetId": "hero", "actionName": "Mordida",
                    "costType": cost, "damageAmount": 4}

        with patch("app.managers.connection.manager", MemoryManager(state)):
            await PlayerService.resolve_action(state, bite("standard"))
            await PlayerService.resolve_action(state, bite("free"))
            await PlayerService.resolve_action(state, bite("free"))
            # A ação já foi paga: outro ataque "standard" é recusado.
            try:
                await PlayerService.resolve_action(state, bite("standard"))
            except ValueError:
                pass
        self.assertEqual(hero.hp.current, 18)
        self.assertFalse(hydra.turnActions.standard)
