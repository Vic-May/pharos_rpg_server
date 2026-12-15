"""O combate começa pela maior iniciativa, mesmo depois de um combate anterior."""

import unittest
from unittest.mock import patch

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
