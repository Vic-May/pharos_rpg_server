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


class PoisonBeforeTheTurnStarts(unittest.IsolatedAsyncioTestCase):
    """O veneno do início do turno vem antes de o ator receber as ações."""

    async def advance(self, poisoned, *others, roll=3):
        hero = actor("hero", type="player", initiative=20)
        state = session(hero, poisoned, *others)
        manager = MemoryManager(state)
        with patch("app.managers.connection.manager", manager), patch("random.randint", return_value=roll):
            await PlayerService.next_turn(state)
        turns = [p for t, p in manager.events if t == "TURN_UPDATE"]
        return state, manager, turns[-1] if turns else None

    def poisoned(self, identifier, hp=1, **extra):
        return actor(identifier, hp={"current": hp, "max": 20}, conditions=[condition(
            "Envenenado", saveAttribute="Constituição", saveDC=12)], **extra)

    async def test_player_at_1_hp_gets_a_death_save_turn(self):
        ana = self.poisoned("ana", type="player")
        _, manager, turn = await self.advance(ana)
        self.assertEqual(ana.hp.current, 0)
        self.assertEqual(turn["newActiveId"], "ana")
        self.assertIn("TESTE DE MORTE", turn["log"])
        self.assertEqual(turn["turnActions"], {"standard": True, "bonus": False, "reaction": False})
        # O dano chega antes do início do turno.
        kinds = [t for t, _ in manager.events]
        self.assertLess(kinds.index("HP_UPDATE"), kinds.index("TURN_UPDATE"))

    async def test_pet_at_1_hp_skips_the_turn(self):
        pet = self.poisoned("pet", type="pet")
        goblin = actor("goblin", initiative=5)
        state, _, turn = await self.advance(pet, goblin)
        self.assertEqual(pet.hp.current, 0)
        self.assertEqual(turn["newActiveId"], "goblin")
        self.assertTrue(any("inconsciente e pulou o turno" in line for line in state.logs))

    async def test_npc_at_1_hp_is_removed(self):
        rat = self.poisoned("rat")
        goblin = actor("goblin", initiative=5)
        state, _, turn = await self.advance(rat, goblin)
        self.assertNotIn("rat", state.combatants)
        self.assertEqual(turn["newActiveId"], "goblin")
        self.assertTrue(any("rat removido" in line for line in state.logs))

    async def test_npc_with_another_phase_waits_for_it(self):
        boss = self.poisoned("boss", phases=[{"name": "Fase 2", "maxHp": 30}])
        goblin = actor("goblin", initiative=5)
        state, _, turn = await self.advance(boss, goblin)
        self.assertEqual(boss.hp.current, 0)
        self.assertIn("boss", state.combatants)
        self.assertEqual(turn["newActiveId"], "goblin")
        self.assertTrue(any("aguarda a próxima fase" in line for line in state.logs))

    async def test_survivor_still_gets_a_normal_turn(self):
        ogre = self.poisoned("ogre", hp=10)
        _, _, turn = await self.advance(ogre)
        self.assertEqual(ogre.hp.current, 7)
        self.assertEqual(turn["turnActions"], {"standard": True, "bonus": True, "reaction": True})
        self.assertNotIn("TESTE DE MORTE", turn["log"])

    async def test_no_poison_when_down_or_when_the_condition_expires_now(self):
        down = self.poisoned("down", type="player", hp=0)
        _, manager, _ = await self.advance(down)
        self.assertFalse([p for t, p in manager.events if t == "HP_UPDATE"])

        expiring = actor("exp", hp={"current": 5, "max": 20}, conditions=[condition(
            "Envenenado", saveAttribute="Constituição", saveDC=12, durationTurns=1)])
        _, manager, _ = await self.advance(expiring)
        self.assertEqual(expiring.hp.current, 5)
        self.assertEqual(expiring.conditions, [])
