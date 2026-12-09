"""Imobilizado, Distraído e Brecha (Livro de Regras) são condições válidas."""

import unittest
from unittest.mock import patch

from app.models.domain import ActiveCondition
from app.models.events import ApplyConditionPayload, ConditionPayload


class NewConditions(unittest.TestCase):
    def test_new_conditions_are_accepted_everywhere(self):
        for name in ("Imobilizado", "Distraído", "Brecha"):
            ActiveCondition(id="c", name=name, appliedAtTurn=0, sourceId="x", description="")
            ConditionPayload(targetId="t", conditionName=name, description="")
            ApplyConditionPayload(combatantId="t", conditionName=name, description="")

    def test_unknown_conditions_are_still_refused(self):
        with self.assertRaises(ValueError):
            ConditionPayload(targetId="t", conditionName="Sonolento", description="")


class ConditionSaves(unittest.IsolatedAsyncioTestCase):
    """O Mestre aplica com salvaguarda; no fim do turno, passar tira a condição."""

    async def asyncSetUp(self):
        from app.services.engine import GameLogic
        from tests.test_combat_regressions import MemoryManager, actor, session

        state = session(actor("hero", type="player"), actor("other", type="player"), actor("goblin"))
        self.manager = MemoryManager(state)
        self.engine = GameLogic(self.manager)
        self.gm = {"client_id": None, "role": None, "player_id": None}
        await self.send("GM_CONNECT", {"clientId": "gm-1"}, self.gm)
        self.hero = {"client_id": None, "role": None, "player_id": None}
        await self.send("JOIN_SESSION", {"clientId": "p-1", "combatant": actor("hero", type="player").model_dump()}, self.hero)

    async def send(self, kind, payload, identity):
        # Os serviços de condição avisam pelo gerenciador global de conexões.
        with patch("app.managers.connection.manager", self.manager):
            await self.engine.handle_message("room", {"type": kind, "payload": payload}, identity)

    async def conditions(self, cid="hero"):
        return (await self.manager.get_state("room")).combatants[cid].conditions

    async def apply(self, **extra):
        await self.send("APPLY_CONDITION", {
            "combatantId": "hero", "conditionName": "Envenenado", "description": "",
            "saveAttribute": "Constituição", "saveDC": 13, **extra,
        }, self.gm)
        return (await self.conditions())[0]

    async def test_gm_sets_source_attribute_and_dc(self):
        condition = await self.apply(sourceId="goblin")
        self.assertEqual((condition.sourceId, condition.saveAttribute, condition.saveDC), ("goblin", "Constituição", 13))
        await self.send("APPLY_CONDITION", {
            "combatantId": "other", "conditionName": "Brecha", "description": "", "sourceId": "fantasma",
        }, self.gm)
        brecha = (await self.conditions("other"))[0]
        self.assertEqual((brecha.sourceId, brecha.saveDC), ("gm", None), "origem desconhecida vira gm")

    async def test_passing_the_save_removes_the_condition(self):
        condition = await self.apply()
        await self.send("CONDITION_SAVE", {"clientId": "p-1", "combatantId": "hero", "conditionId": condition.id, "total": 12}, self.hero)
        self.assertEqual(len(await self.conditions()), 1, "12 contra CD 13: continua")
        await self.send("CONDITION_SAVE", {"clientId": "p-1", "combatantId": "hero", "conditionId": condition.id, "total": 13}, self.hero)
        self.assertEqual(await self.conditions(), [])
        self.assertIn("não está mais Envenenado", (await self.manager.get_state("room")).logs[-1])

    async def test_auto_fail_never_removes(self):
        condition = await self.apply()
        await self.send("CONDITION_SAVE", {
            "clientId": "p-1", "combatantId": "hero", "conditionId": condition.id, "total": 30, "autoFail": True,
        }, self.hero)
        self.assertEqual(len(await self.conditions()), 1)

    async def test_players_only_save_for_their_own_combatant(self):
        await self.send("APPLY_CONDITION", {
            "combatantId": "other", "conditionName": "Envenenado", "description": "",
            "saveAttribute": "Constituição", "saveDC": 13,
        }, self.gm)
        target = (await self.conditions("other"))[0]
        with self.assertRaisesRegex(ValueError, "seu personagem"):
            await self.send("CONDITION_SAVE", {
                "clientId": "p-1", "combatantId": "other", "attackerId": "hero", "conditionId": target.id, "total": 20,
            }, self.hero)
        self.assertEqual(len(await self.conditions("other")), 1)

    async def test_gm_saves_for_npcs(self):
        await self.send("APPLY_CONDITION", {
            "combatantId": "goblin", "conditionName": "Atordoado", "description": "",
            "saveAttribute": "Constituição", "saveDC": 10,
        }, self.gm)
        condition = (await self.conditions("goblin"))[0]
        await self.send("CONDITION_SAVE", {"clientId": "gm-1", "combatantId": "goblin", "conditionId": condition.id, "total": 15}, self.gm)
        self.assertEqual(await self.conditions("goblin"), [])

    async def test_conditions_without_a_save_ignore_the_command(self):
        await self.send("APPLY_CONDITION", {"combatantId": "hero", "conditionName": "Cego", "description": ""}, self.gm)
        condition = (await self.conditions())[0]
        await self.send("CONDITION_SAVE", {"clientId": "p-1", "combatantId": "hero", "conditionId": condition.id, "total": 30}, self.hero)
        self.assertEqual(len(await self.conditions()), 1)

    async def test_natural_twenty_passes_and_natural_one_fails(self):
        condition = await self.apply()
        await self.send("CONDITION_SAVE", {
            "clientId": "p-1", "combatantId": "hero", "conditionId": condition.id, "total": 25, "roll": 1,
        }, self.hero)
        self.assertEqual(len(await self.conditions()), 1, "1 natural falha mesmo com total alto")
        await self.send("CONDITION_SAVE", {
            "clientId": "p-1", "combatantId": "hero", "conditionId": condition.id, "total": 8, "roll": 20,
        }, self.hero)
        self.assertEqual(await self.conditions(), [], "20 natural passa")


class ConditionsFromAbilities(unittest.IsolatedAsyncioTestCase):
    """Habilidades e magias aplicam condições pelo RESOLVE_ACTION."""

    async def asyncSetUp(self):
        from app.services.engine import GameLogic
        from tests.test_combat_regressions import MemoryManager, actor, session

        self.manager = MemoryManager(session(
            actor("mago", type="player", turnActions={"standard": True, "bonus": True, "reaction": True}),
            actor("goblin"), actor("orc"),
        ))
        self.engine = GameLogic(self.manager)
        self.gm = {"client_id": None, "role": None, "player_id": None}
        await self.send({"type": "GM_CONNECT", "payload": {"clientId": "gm-1"}})

    async def send(self, message):
        with patch("app.managers.connection.manager", self.manager):
            await self.engine.handle_message("room", message, self.gm)

    async def cast(self, *targets):
        await self.send({"type": "RESOLVE_ACTION", "payload": {
            "clientId": "gm-1", "attackerId": "mago", "actionName": "Clarão", "costType": "standard",
            "targets": [{"targetId": t, "damageAmount": 0} for t in targets],
            "appliedConditions": [
                {"targetId": t, "conditionName": "Cego", "durationTurns": 1, "description": "",
                 "saveAttribute": "Constituição", "saveDC": 14}
                for t in targets
            ],
        }})

    async def test_failed_targets_get_the_condition_with_source_and_save(self):
        await self.cast("goblin")
        state = await self.manager.get_state("room")
        blind = state.combatants["goblin"].conditions[0]
        self.assertEqual(
            (blind.name, blind.sourceId, blind.saveAttribute, blind.saveDC, blind.durationTurns),
            ("Cego", "mago", "Constituição", 14, 1),
        )
        self.assertEqual(state.combatants["orc"].conditions, [])

    async def test_the_same_condition_does_not_stack(self):
        await self.cast("goblin")
        state = await self.manager.get_state("room")
        state.combatants["mago"].turnActions.standard = True
        self.manager.raw = state.model_dump_json()
        await self.cast("goblin")
        self.assertEqual(len((await self.manager.get_state("room")).combatants["goblin"].conditions), 1)

    async def test_player_level_survives_the_snapshot(self):
        # O nível entra na CD de habilidades e magias calculada no app.
        state = await self.manager.get_state("room")
        state.combatants["mago"].level = 4
        self.manager.raw = state.model_dump_json()
        self.assertEqual((await self.manager.get_state("room")).combatants["mago"].level, 4)
