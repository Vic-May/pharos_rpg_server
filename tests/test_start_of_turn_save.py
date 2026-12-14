"""Salvaguarda para sair de uma condição no início do turno (ex.: Raízes Constritoras)."""

import unittest
from unittest.mock import patch

from tests.test_combat_regressions import MemoryManager, actor, session


class StartOfTurnSave(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        from app.services.engine import GameLogic

        state = session(
            actor("druida", type="player", initiative=15),
            actor("goblin", initiative=10),
        )
        state.turn_index = 0
        self.manager = MemoryManager(state)
        self.engine = GameLogic(self.manager)
        self.gm = {"client_id": None, "role": None, "player_id": None}
        await self.send("GM_CONNECT", {"clientId": "gm-1"})

    async def send(self, kind, payload):
        with patch("app.managers.connection.manager", self.manager):
            await self.engine.handle_message("room", {"type": kind, "payload": payload}, self.gm)

    async def state(self):
        return await self.manager.get_state("room")

    async def test_resolve_action_carries_the_exit_save(self):
        await self.send(
            "RESOLVE_ACTION",
            {
                "clientId": "gm-1",
                "attackerId": "druida",
                "actionName": "Raízes Constritoras",
                "costType": "free",
                "targets": [{"targetId": "goblin", "damageAmount": 0}],
                "appliedConditions": [
                    {
                        "targetId": "goblin",
                        "conditionName": "Imobilizado",
                        "description": "Preso pelas raízes",
                        "saveAttribute": "Força",
                        "saveDC": 13,
                        "saveTiming": "start",
                    }
                ],
            },
        )
        condition = (await self.state()).combatants["goblin"].conditions[0]
        self.assertEqual((condition.saveAttribute, condition.saveDC, condition.saveTiming), ("Força", 13, "start"))

    async def test_apply_condition_defaults_to_start_of_turn(self):
        # Livro: salvaguardas repetidas de condição rodam no início do turno do afetado.
        await self.send(
            "APPLY_CONDITION",
            {"clientId": "gm-1", "combatantId": "goblin", "conditionName": "Cego", "description": "",
             "saveAttribute": "Constituição", "saveDC": 12},
        )
        s = await self.state()
        self.assertEqual(s.combatants["goblin"].conditions[0].saveTiming, "start")
        self.assertTrue(any("no início do turno" in line for line in s.logs))

    async def test_start_save_on_the_creature_turn(self):
        await self.send(
            "APPLY_CONDITION",
            {"clientId": "gm-1", "combatantId": "goblin", "conditionName": "Imobilizado", "description": "",
             "saveAttribute": "Força", "saveDC": 5, "saveTiming": "start"},
        )
        self.assertTrue(any("no início do turno" in line for line in (await self.state()).logs))
        await self.send("END_TURN", {"clientId": "gm-1"})  # vez do goblin
        cid = (await self.state()).combatants["goblin"].conditions[0].id
        await self.send("CONDITION_SAVE", {"clientId": "gm-1", "combatantId": "goblin", "conditionId": cid, "roll": 20})
        self.assertEqual((await self.state()).combatants["goblin"].conditions, [])

    async def test_start_save_is_refused_on_the_second_turn(self):
        s = await self.state()
        goblin = s.combatants["goblin"]
        goblin.turnsPerRound = 2
        s.turn_order = ["druida", "goblin", "goblin::2"]
        s.turn_index = 2
        goblin.conditions = []
        self.manager.raw = s.model_dump_json()
        await self.send(
            "APPLY_CONDITION",
            {"clientId": "gm-1", "combatantId": "goblin", "conditionName": "Imobilizado", "description": "",
             "saveAttribute": "Força", "saveDC": 5, "saveTiming": "start"},
        )
        cid = (await self.state()).combatants["goblin"].conditions[0].id
        with self.assertRaisesRegex(ValueError, "primeiro turno"):
            await self.send("CONDITION_SAVE", {"clientId": "gm-1", "combatantId": "goblin", "conditionId": cid, "roll": 20})
