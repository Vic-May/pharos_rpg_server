"""Viagem Longa: o Mestre conduz as semanas e cada jogador escolhe sua Posição."""

import unittest

from app.services.engine import GameLogic
from tests.test_combat_regressions import MemoryManager, actor, session


def player(identifier):
    return actor(identifier, type="player")


class LongTravel(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        state = session(player("hero"), player("other"), actor("goblin"))
        self.manager = MemoryManager(state)
        self.engine = GameLogic(self.manager)
        self.gm = {"client_id": None, "role": None, "player_id": None}
        await self.send("GM_CONNECT", {"clientId": "gm-1"}, self.gm)
        self.hero = {"client_id": None, "role": None, "player_id": None}
        await self.send("JOIN_SESSION", {"clientId": "player-1", "combatant": player("hero").model_dump()}, self.hero)

    async def send(self, kind, payload=None, identity=None):
        await self.engine.handle_message("room", {"type": kind, "payload": payload}, identity)

    async def travel(self):
        return (await self.manager.get_state("room")).travel

    async def test_gm_runs_the_weeks(self):
        await self.send("GM_START_TRAVEL", None, self.gm)
        travel = await self.travel()
        self.assertEqual((travel.week, travel.positions), (1, {}))
        travel_id = travel.id

        await self.send("GM_ADVANCE_TRAVEL_WEEK", {"expectedWeek": 1}, self.gm)
        # Clique repetido com a semana antiga não pula outra semana.
        await self.send("GM_ADVANCE_TRAVEL_WEEK", {"expectedWeek": 1}, self.gm)
        travel = await self.travel()
        self.assertEqual((travel.id, travel.week), (travel_id, 2))

        # Abrir de novo não reinicia a viagem em andamento.
        await self.send("GM_START_TRAVEL", None, self.gm)
        self.assertEqual((await self.travel()).week, 2)

        await self.send("GM_END_TRAVEL", None, self.gm)
        self.assertIsNone(await self.travel())
        self.assertIn("1 semana(s)", (await self.manager.get_state("room")).logs[-1])

    async def test_every_travel_change_is_broadcast(self):
        await self.send("GM_START_TRAVEL", None, self.gm)
        await self.send("SET_TRAVEL_POSITION", {"clientId": "player-1", "combatantId": "hero", "position": "hunter"}, self.hero)
        self.assertEqual(self.manager.snapshots[-1]["travel"]["positions"], {"hero": "hunter"})

    async def test_players_cannot_run_the_travel(self):
        for kind, payload in (("GM_START_TRAVEL", {"clientId": "player-1"}),
                              ("GM_ADVANCE_TRAVEL_WEEK", {"clientId": "player-1", "expectedWeek": 1}),
                              ("GM_END_TRAVEL", {"clientId": "player-1"})):
            with self.assertRaises(ValueError):
                await self.send(kind, payload, self.hero)
        self.assertIsNone(await self.travel())

    async def test_player_picks_one_position_and_can_change_it(self):
        await self.send("GM_START_TRAVEL", None, self.gm)
        position = {"clientId": "player-1", "combatantId": "hero"}
        await self.send("SET_TRAVEL_POSITION", {**position, "position": "hunter"}, self.hero)
        await self.send("SET_TRAVEL_POSITION", {**position, "position": "scout"}, self.hero)
        self.assertEqual((await self.travel()).positions, {"hero": "scout"})
        await self.send("SET_TRAVEL_POSITION", {**position, "position": None}, self.hero)
        self.assertEqual((await self.travel()).positions, {})

    async def test_player_cannot_set_another_players_position(self):
        await self.send("GM_START_TRAVEL", None, self.gm)
        with self.assertRaisesRegex(ValueError, "seu personagem"):
            await self.send("SET_TRAVEL_POSITION", {
                "clientId": "player-1", "combatantId": "other", "attackerId": "hero", "position": "scout",
            }, self.hero)
        self.assertEqual((await self.travel()).positions, {})

    async def test_unknown_position_is_refused(self):
        await self.send("GM_START_TRAVEL", None, self.gm)
        with self.assertRaises(ValueError):
            await self.send("SET_TRAVEL_POSITION", {
                "clientId": "player-1", "combatantId": "hero", "position": "bard",
            }, self.hero)

    async def test_position_needs_an_open_travel(self):
        await self.send("SET_TRAVEL_POSITION", {"clientId": "player-1", "combatantId": "hero", "position": "scout"}, self.hero)
        self.assertIsNone(await self.travel())

    async def test_npcs_have_no_position(self):
        await self.send("GM_START_TRAVEL", None, self.gm)
        await self.send("SET_TRAVEL_POSITION", {"clientId": "gm-1", "combatantId": "goblin", "position": "scout"}, self.gm)
        self.assertEqual((await self.travel()).positions, {})

    async def test_old_snapshots_without_travel_still_load(self):
        state = await self.manager.get_state("room")
        raw = state.model_dump(exclude={"travel"})
        self.assertIsNone(type(state).model_validate(raw).travel)
