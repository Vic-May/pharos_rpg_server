"""Condições do livro (15/12): Envenenado, Desequilibrado e Silenciado."""

import unittest
from unittest.mock import patch

from app.services.player_service import PlayerService
from tests.test_combat_regressions import MemoryManager, actor, session


def condition(name, **extra):
    return {"id": name.lower(), "name": name, "appliedAtTurn": 0, "sourceId": "gm", "description": "", **extra}


class PoisonAndBalance(unittest.IsolatedAsyncioTestCase):
    async def test_poisoned_takes_1d4_at_the_start_of_the_turn(self):
        hero = actor("hero", type="player", initiative=15)
        goblin = actor("goblin", initiative=10, conditions=[condition(
            "Envenenado", saveAttribute="Constituição", saveDC=12)])
        state = session(hero, goblin)
        manager = MemoryManager(state)
        with patch("app.managers.connection.manager", manager), patch("random.randint", return_value=3):
            await PlayerService.next_turn(state)
        self.assertEqual(goblin.hp.current, 17)
        self.assertTrue(any("3 de dano de veneno" in line for line in state.logs))
        hp_events = [p for t, p in manager.events if t == "HP_UPDATE"]
        self.assertEqual(hp_events[-1]["newHp"], 17)
        # A condição continua até passar na salvaguarda de CON (no início do turno).
        self.assertEqual(goblin.conditions[0].saveTiming, "start")

    async def test_unbalanced_loses_the_condition_after_one_attack(self):
        attacker = actor("ogro", turnActions={"standard": True, "bonus": True, "reaction": True},
                         conditions=[condition("Desequilibrado")])
        target = actor("hero", type="player")
        state = session(attacker, target)
        with patch("app.managers.connection.manager", MemoryManager(state)):
            await PlayerService.resolve_action(state, {
                "attackerId": "ogro", "targetId": "hero", "actionName": "Clava",
                "costType": "free", "damageAmount": 0, "isAttack": True})
        self.assertEqual(attacker.conditions, [])
        self.assertTrue(any("recuperou o equilíbrio" in line for line in state.logs))

    async def test_non_attack_actions_keep_desequilibrado(self):
        attacker = actor("ogro", conditions=[condition("Desequilibrado")])
        state = session(attacker)
        with patch("app.managers.connection.manager", MemoryManager(state)):
            await PlayerService.resolve_action(state, {
                "attackerId": "ogro", "actionName": "Grito", "costType": "free"})
        self.assertEqual([c.name for c in attacker.conditions], ["Desequilibrado"])

    def test_new_conditions_are_accepted(self):
        hero = actor("hero", conditions=[condition("Silenciado"), condition("Desequilibrado")])
        self.assertEqual([c.name for c in hero.conditions], ["Silenciado", "Desequilibrado"])
