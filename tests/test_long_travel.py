"""Viagem Longa: o Mestre conduz as semanas e cada jogador escolhe sua Posição."""

import unittest
from unittest.mock import patch

from app.services.engine import AuthorizationError, GameLogic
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

        await self.send("GM_ADVANCE_TRAVEL_WEEK", {"expectedWeek": 1, "allowEmpty": True}, self.gm)
        # Clique repetido com a semana antiga não pula outra semana.
        await self.send("GM_ADVANCE_TRAVEL_WEEK", {"expectedWeek": 1, "allowEmpty": True}, self.gm)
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


class TravelPoolAndChecks(unittest.IsolatedAsyncioTestCase):
    """Pool de mantimentos, testes julgados pelo Mestre e o resultado da semana."""

    async def asyncSetUp(self):
        state = session(player("ana"), player("bia"), player("caio"))
        self.manager = MemoryManager(state)
        self.engine = GameLogic(self.manager)
        self.gm = {"client_id": None, "role": None, "player_id": None}
        await self.send("GM_CONNECT", {"clientId": "gm-1"}, self.gm)
        self.ids = {}
        for name in ("ana", "bia", "caio"):
            identity = {"client_id": None, "role": None, "player_id": None}
            await self.send("JOIN_SESSION", {"clientId": f"c-{name}", "combatant": player(name).model_dump()}, identity)
            self.ids[name] = identity
        await self.send("GM_START_TRAVEL", None, self.gm)

    async def send(self, kind, payload=None, identity=None):
        await self.engine.handle_message("room", {"type": kind, "payload": payload}, identity)

    async def as_player(self, name, kind, **payload):
        await self.send(kind, {"clientId": f"c-{name}", "combatantId": name, **payload}, self.ids[name])

    async def state(self):
        return await self.manager.get_state("room")

    async def week_mail(self, name):
        return [m for m in (await self.state()).travelMail.get(name, []) if m.kind == "week"][-1]

    async def end_week(self, *dice):
        week = (await self.state()).travel.week
        with patch("app.services.travel_service.roll", side_effect=list(dice)):
            await self.send("GM_ADVANCE_TRAVEL_WEEK", {"expectedWeek": week, "allowEmpty": True}, self.gm)

    async def set_dexterity(self, name, modifier):
        """A Destreza da caça vem da ficha que o servidor tem."""
        state = await self.state()
        attrs = state.combatants[name].attributes
        attrs["Destreza"] = attrs["Constituição"].model_copy(update={"name": "Destreza", "modifier": modifier})
        self.manager.raw = state.model_dump_json()

    async def check(self, name, position, total=15, **extra):
        await self.as_player(name, "SET_TRAVEL_POSITION", position=position)
        await self.as_player(name, "TRAVEL_CHECK", label="Teste", total=total, rolls=[total], **extra)

    async def test_check_is_reported_once_and_the_gm_decides(self):
        await self.check("ana", "scout", total=12)
        await self.as_player("ana", "TRAVEL_CHECK", label="Teste", total=20, rolls=[20])
        travel = (await self.state()).travel
        self.assertEqual((travel.checks["ana"].total, travel.checks["ana"].passed), (12, None))
        with self.assertRaises(ValueError):
            await self.as_player("ana", "GM_TRAVEL_VERDICT", passed=True)
        await self.send("GM_TRAVEL_VERDICT", {"combatantId": "ana", "passed": True}, self.gm)
        self.assertTrue((await self.state()).travel.checks["ana"].passed)

    async def test_history_shows_the_roll_attribute_and_skill(self):
        await self.as_player("ana", "SET_TRAVEL_POSITION", position="scout")
        await self.as_player("ana", "TRAVEL_CHECK", label="Percepção", total=8, rolls=[5], bonus=3,
                             attribute="Sabedoria", attributeBonus=1, skillBonus=2)
        await self.as_player("bia", "SET_TRAVEL_POSITION", position="hunter")
        await self.as_player("bia", "TRAVEL_CHECK", label="Sobrevivência", total=6, rolls=[14, 4], bonus=2,
                             attribute="Sabedoria", attributeBonus=-2, skillBonus=4, disadvantage=True)
        logs = (await self.state()).logs
        self.assertIn("🎲 ana (Batedor): Percepção: d20 5 + 1 (Sabedoria) + 2 (Percepção) = 8", logs)
        self.assertIn(
            "🎲 bia (Caçador): Sobrevivência: d20 [14, 4] → 4 − 2 (Sabedoria) + 4 (Sobrevivência) = 6 · Desvantagem", logs)

    async def test_history_for_table_rolls_attribute_checks_and_old_apps(self):
        await self.as_player("ana", "SET_TRAVEL_POSITION", position="quartermaster")
        await self.as_player("ana", "TRAVEL_CHECK", label="Sabedoria", total=13, rolls=[12], bonus=1,
                             attribute="Sabedoria", attributeBonus=1, tableRoll=True)
        await self.as_player("bia", "SET_TRAVEL_POSITION", position="scout")
        await self.as_player("bia", "TRAVEL_CHECK", label="Percepção", total=9, rolls=[6], bonus=3)
        logs = (await self.state()).logs
        self.assertIn("🎲 ana (Mestre-de-Quartéis): Sabedoria: d20 12 + 1 (Sabedoria) = 13 · d20 da mesa", logs)
        self.assertIn("🎲 bia (Batedor): Percepção: d20 6 + 3 = 9", logs)

    async def test_auto_fail_cannot_be_overturned_and_changing_position_drops_the_check(self):
        await self.check("ana", "hunter", autoFail=True)
        await self.send("GM_TRAVEL_VERDICT", {"combatantId": "ana", "passed": True}, self.gm)
        self.assertIs((await self.state()).travel.checks["ana"].passed, False)
        await self.as_player("ana", "SET_TRAVEL_POSITION", position="scout")
        self.assertNotIn("ana", (await self.state()).travel.checks)

    async def test_full_pool_pays_every_member_and_keeps_the_proportion(self):
        await self.as_player("ana", "TRAVEL_POOL_JOIN", rations=15, water=10)
        await self.as_player("bia", "TRAVEL_POOL_JOIN", rations=5, water=10)
        await self.end_week()
        for name in ("ana", "bia"):
            mail = await self.week_mail(name)
            self.assertEqual((mail.rations.need, mail.rations.fromPool), (5, 5))
            self.assertEqual((mail.water.need, mail.water.fromPool), (5, 5))
        pool = (await self.state()).travel.pool
        # 20 rações, 10 consumidas: cada um mantém metade do que pôs.
        self.assertAlmostEqual(pool["ana"].rations, 7.5)
        self.assertAlmostEqual(pool["bia"].rations, 2.5)
        outside = await self.week_mail("caio")
        self.assertEqual((outside.member, outside.rations.fromPool, outside.water.need), (False, 0, 5))

    async def test_short_pool_is_split_and_each_completes_from_the_backpack(self):
        await self.as_player("ana", "TRAVEL_POOL_JOIN", rations=6, water=10)
        await self.as_player("bia", "TRAVEL_POOL_JOIN", rations=0, water=0)
        await self.end_week()
        ana, bia = await self.week_mail("ana"), await self.week_mail("bia")
        self.assertEqual((ana.rations.fromPool, bia.rations.fromPool), (3, 3))
        self.assertEqual((ana.water.fromPool, bia.water.fromPool), (5, 5))
        self.assertAlmostEqual((await self.state()).travel.pool["ana"].rations, 0)

    async def test_pets_eat_from_the_pool(self):
        await self.as_player("ana", "TRAVEL_POOL_JOIN", rations=20, water=20, petRations=5, petWater=10)
        await self.end_week()
        mail = await self.week_mail("ana")
        self.assertEqual((mail.petRations.need, mail.petRations.fromPool), (5, 5))
        self.assertEqual((mail.petWater.need, mail.petWater.fromPool), (10, 10))
        self.assertAlmostEqual((await self.state()).travel.pool["ana"].water, 5)

    async def test_hunter_feeds_the_pool_or_their_own_backpack(self):
        await self.as_player("ana", "TRAVEL_POOL_JOIN", rations=0, water=10)
        await self.set_dexterity("ana", 2)
        await self.set_dexterity("caio", 2)
        await self.check("ana", "hunter")
        await self.send("GM_TRAVEL_VERDICT", {"combatantId": "ana", "passed": True}, self.gm)
        await self.check("caio", "hunter")
        await self.send("GM_TRAVEL_VERDICT", {"combatantId": "caio", "passed": False}, self.gm)
        await self.end_week(4, 3, 4, 3)
        ana, caio = await self.week_mail("ana"), await self.week_mail("caio")
        self.assertEqual((ana.rationsHuntedToPool, ana.rations.fromPool), (9, 5))
        self.assertAlmostEqual((await self.state()).travel.pool["ana"].rations, 4)
        self.assertEqual((caio.rationsGained, caio.dice["hunt"]), (4, [4, 3]), "falhou: metade de 9")

    async def test_table_dice_replace_the_server_roll(self):
        # Caça: 2d6 da mesa; economia do Mestre-de-Quartéis: 1d6 da mesa.
        await self.set_dexterity("ana", 1)
        await self.check("ana", "hunter", tableDice=[6, 5])
        await self.send("GM_TRAVEL_VERDICT", {"combatantId": "ana", "passed": True}, self.gm)
        await self.check("bia", "quartermaster", tableDice=[4])
        await self.send("GM_TRAVEL_VERDICT", {"combatantId": "bia", "passed": True}, self.gm)
        # Dados errados (7 num d6) são recusados; sem dados, o servidor rola.
        await self.as_player("caio", "SET_TRAVEL_POSITION", position="hunter")
        with self.assertRaises(ValueError):
            await self.as_player("caio", "TRAVEL_CHECK", label="Teste", total=15, rolls=[15], tableDice=[7, 1])
        await self.check("caio", "hunter")
        await self.send("GM_TRAVEL_VERDICT", {"combatantId": "caio", "passed": True}, self.gm)
        await self.end_week(2, 2)
        ana, bia, caio = [await self.week_mail(n) for n in ("ana", "bia", "caio")]
        self.assertEqual((ana.dice["hunt"], ana.rationsGained), ([6, 5], 12))
        self.assertEqual((bia.dice["saved"], bia.rationsSaved, bia.rations.need), ([4], 4, 1))
        self.assertEqual((caio.dice["hunt"], caio.rationsGained), ([2, 2], 4))

    async def test_cook_focus_table_die(self):
        await self.check("ana", "cook", cookChoice="focus", tableDice=[3])
        await self.send("GM_TRAVEL_VERDICT", {"combatantId": "ana", "passed": True}, self.gm)
        await self.end_week()
        self.assertEqual((await self.week_mail("ana")).temporaryFocus, 3)

    async def test_aquam_member_drinks_nothing_from_the_pool(self):
        # Quem tem um Aquam produz a própria água: o pool não paga água para ele.
        await self.as_player("ana", "TRAVEL_POOL_JOIN", rations=5, water=5, waterNeed=0)
        await self.as_player("bia", "TRAVEL_POOL_JOIN", rations=5, water=5)
        await self.end_week()
        ana, bia = await self.week_mail("ana"), await self.week_mail("bia")
        self.assertEqual((ana.water.need, ana.water.fromPool), (0, 0))
        self.assertEqual((bia.water.need, bia.water.fromPool), (5, 5))
        pool = (await self.state()).travel.pool
        self.assertAlmostEqual(pool["ana"].water + pool["bia"].water, 5)
        # Um depósito sem waterNeed mantém o valor anterior.
        await self.as_player("ana", "TRAVEL_POOL_JOIN", rations=1)
        self.assertEqual((await self.state()).travel.pool["ana"].waterNeed, 0)

    async def test_deposit_from_another_travel_is_given_back(self):
        old_travel = (await self.state()).travel.id
        await self.send("GM_END_TRAVEL", None, self.gm)
        await self.send("GM_START_TRAVEL", None, self.gm)
        # O depósito pendente da viagem antiga chega depois: volta para a mochila.
        await self.as_player("ana", "TRAVEL_POOL_JOIN", rations=4, water=2, requestId="dep-old", travelId=old_travel)
        state = await self.state()
        self.assertNotIn("ana", state.travel.pool)
        payout = [m for m in state.travelMail["ana"] if m.kind == "payout"][-1]
        self.assertEqual((payout.requestId, payout.payoutRations, payout.payoutWater), ("dep-old", 4, 2))
        # Na viagem certa, entra no pool.
        await self.as_player("ana", "TRAVEL_POOL_JOIN", rations=3, water=1, requestId="dep-new", travelId=state.travel.id)
        self.assertAlmostEqual((await self.state()).travel.pool["ana"].rations, 3)

    async def test_needs_only_update_is_quiet(self):
        await self.as_player("ana", "TRAVEL_POOL_JOIN", rations=5, water=5)
        logs_before = len((await self.state()).logs)
        await self.as_player("ana", "TRAVEL_POOL_JOIN", rations=0, water=0, petRations=5, petWater=5, waterNeed=0)
        state = await self.state()
        member = state.travel.pool["ana"]
        self.assertEqual((member.petRations, member.petWater, member.waterNeed, member.rations), (5, 5, 0, 5))
        self.assertEqual(len(state.logs), logs_before, "só o consumo mudou: nada no histórico")

    async def test_removed_player_can_still_ack_their_payout(self):
        await self.as_player("ana", "TRAVEL_POOL_JOIN", rations=4, water=2)
        await self.send("GM_REMOVE_COMBATANT", {"clientId": "gm-1", "combatantId": "ana"}, self.gm)
        state = await self.state()
        self.assertNotIn("ana", state.combatants)
        payout = [m for m in state.travelMail["ana"] if m.kind == "payout"][-1]
        # Outro jogador não confirma pelos resultados da Ana.
        with self.assertRaises(AuthorizationError):
            await self.send("TRAVEL_MAIL_ACK", {"clientId": "c-bia", "combatantId": "ana", "ids": [payout.id]}, self.ids["bia"])
        # A Ana, mesmo fora da sessão, confirma e a caixa some (sem loop de erro).
        await self.as_player("ana", "TRAVEL_MAIL_ACK", ids=[m.id for m in state.travelMail["ana"]])
        state = await self.state()
        self.assertNotIn("ana", state.travelMail)
        self.assertNotIn("ana", state.travelMailOwners)

    async def test_check_payload_is_validated_and_dexterity_comes_from_the_sheet(self):
        await self.as_player("ana", "SET_TRAVEL_POSITION", position="hunter")
        with self.assertRaises(ValueError):
            await self.as_player("ana", "TRAVEL_CHECK", label="Caça", total=30, rolls=[25])
        with self.assertRaises(ValueError):
            await self.as_player("ana", "TRAVEL_CHECK", label="Caça", total=10, rolls=[9], tableDice=[7, 1])
        await self.as_player("ana", "TRAVEL_CHECK", label="Sobre\nvivência\x07", total=10, rolls=[9], dexterity=15)
        state = await self.state()
        check = state.travel.checks["ana"]
        self.assertEqual(check.label, "Sobre vivência")
        self.assertEqual(check.dexterity, state.combatants["ana"].attributes["Destreza"].modifier
                         if "Destreza" in state.combatants["ana"].attributes else 0)
        self.assertFalse(any("\n" in line for line in state.logs))

    async def test_requests_are_scoped_per_player_and_lost_answers_are_resent(self):
        await self.as_player("ana", "TRAVEL_POOL_JOIN", rations=3, water=0, requestId="dep-1")
        await self.as_player("bia", "TRAVEL_POOL_JOIN", rations=2, water=0, requestId="dep-1")
        pool = (await self.state()).travel.pool
        self.assertEqual((pool["ana"].rations, pool["bia"].rations), (3, 2), "mesmo id, jogadores diferentes")
        # O recibo some da caixa (limite) sem o app ver: o reenvio traz o recibo de novo, sem contar duas vezes.
        state = await self.state()
        state.travelMail.pop("ana")
        self.manager.raw = state.model_dump_json()
        await self.as_player("ana", "TRAVEL_POOL_JOIN", rations=3, water=0, requestId="dep-1")
        state = await self.state()
        self.assertEqual(state.travel.pool["ana"].rations, 3)
        receipts = [m for m in state.travelMail["ana"] if m.kind == "receipt"]
        self.assertEqual([m.requestId for m in receipts], ["dep-1"])
        # Com o recibo ainda na caixa, um reenvio não duplica nada.
        await self.as_player("ana", "TRAVEL_POOL_JOIN", rations=3, water=0, requestId="dep-1")
        self.assertEqual(len([m for m in (await self.state()).travelMail["ana"] if m.kind == "receipt"]), 1)

    async def test_unjudged_checks_have_no_effect(self):
        await self.check("caio", "hunter")
        await self.end_week()
        mail = await self.week_mail("caio")
        self.assertEqual((mail.rationsGained, mail.passed), (0, None))

    async def test_savings_lower_the_pool_or_the_saver_own_need(self):
        await self.as_player("ana", "TRAVEL_POOL_JOIN", rations=20, water=20)
        await self.as_player("bia", "TRAVEL_POOL_JOIN", rations=0, water=0)
        await self.check("ana", "quartermaster")
        await self.send("GM_TRAVEL_VERDICT", {"combatantId": "ana", "passed": True}, self.gm)
        await self.check("caio", "cook", cookChoice="rations")
        await self.send("GM_TRAVEL_VERDICT", {"combatantId": "caio", "passed": True}, self.gm)
        await self.end_week(3, 2)
        ana, bia, caio = [await self.week_mail(n) for n in ("ana", "bia", "caio")]
        self.assertEqual(ana.rationsSaved, 3)
        self.assertEqual(ana.rations.need + bia.rations.need, 7, "10 − 3 poupadas")
        self.assertAlmostEqual((await self.state()).travel.pool["ana"].rations, 13)
        self.assertEqual((caio.rations.need, caio.rationsSaved), (3, 2), "fora do pool poupa só para si")

    async def test_cook_temporary_focus(self):
        await self.check("caio", "cook", cookChoice="focus")
        await self.send("GM_TRAVEL_VERDICT", {"combatantId": "caio", "passed": True}, self.gm)
        await self.end_week(3)
        mail = await self.week_mail("caio")
        self.assertEqual((mail.temporaryFocus, mail.rations.need), (3, 5))

    async def test_leaving_pays_back_the_whole_part_and_shares_the_fraction(self):
        await self.as_player("ana", "TRAVEL_POOL_JOIN", rations=15, water=10)
        await self.as_player("bia", "TRAVEL_POOL_JOIN", rations=5, water=10)
        await self.end_week()
        await self.as_player("ana", "TRAVEL_POOL_LEAVE")
        state = await self.state()
        payout = [m for m in state.travelMail["ana"] if m.kind == "payout"][-1]
        self.assertEqual((payout.payoutRations, payout.payoutWater), (7, 5))
        self.assertAlmostEqual(state.travel.pool["bia"].rations, 3.0, msg="2,5 + a fração 0,5")

    async def test_ending_the_travel_pays_everyone_and_keeps_the_results(self):
        await self.as_player("ana", "TRAVEL_POOL_JOIN", rations=12, water=7)
        await self.end_week()
        await self.send("GM_END_TRAVEL", None, self.gm)
        state = await self.state()
        self.assertIsNone(state.travel)
        kinds = [m.kind for m in state.travelMail["ana"]]
        self.assertEqual(kinds, ["week", "payout"])
        self.assertEqual(state.travelMail["ana"][-1].payoutRations, 7)

    async def test_mail_ack_removes_only_own_results(self):
        await self.end_week()
        ana_mail = (await self.state()).travelMail["ana"][0].id
        with self.assertRaisesRegex(ValueError, "seu personagem"):
            await self.send("TRAVEL_MAIL_ACK", {"clientId": "c-bia", "combatantId": "ana", "ids": [ana_mail]}, self.ids["bia"])
        await self.as_player("ana", "TRAVEL_MAIL_ACK", ids=[ana_mail])
        state = await self.state()
        self.assertNotIn("ana", state.travelMail)
        self.assertIn("bia", state.travelMail)

    async def test_players_only_manage_their_own_pool_part(self):
        with self.assertRaisesRegex(ValueError, "seu personagem"):
            await self.send("TRAVEL_POOL_JOIN", {"clientId": "c-ana", "combatantId": "bia", "rations": 5}, self.ids["ana"])
        with self.assertRaises(ValueError):
            await self.as_player("ana", "TRAVEL_POOL_JOIN", rations=-1)
        self.assertEqual((await self.state()).travel.pool, {})

    async def test_refused_deposit_is_given_back(self):
        await self.send("GM_END_TRAVEL", None, self.gm)
        await self.as_player("ana", "TRAVEL_POOL_JOIN", rations=4, water=2)
        payout = (await self.state()).travelMail["ana"][-1]
        self.assertEqual((payout.kind, payout.payoutRations, payout.payoutWater), ("payout", 4, 2))

    async def test_removed_player_takes_their_pool_part_back(self):
        await self.as_player("ana", "TRAVEL_POOL_JOIN", rations=6, water=3)
        await self.as_player("ana", "SET_TRAVEL_POSITION", position="scout")
        await self.send("GM_REMOVE_COMBATANT", {"combatantId": "ana"}, self.gm)
        state = await self.state()
        self.assertNotIn("ana", state.travel.pool)
        self.assertNotIn("ana", state.travel.positions)
        payout = state.travelMail["ana"][-1]
        self.assertEqual((payout.kind, payout.payoutRations, payout.payoutWater), ("payout", 6, 3))

    async def test_resent_deposit_counts_once_and_gets_a_receipt(self):
        for _ in range(2):
            await self.as_player("ana", "TRAVEL_POOL_JOIN", rations=4, water=2, requestId="dep-1")
        state = await self.state()
        self.assertAlmostEqual(state.travel.pool["ana"].rations, 4)
        receipts = [m for m in state.travelMail["ana"] if m.kind == "receipt"]
        self.assertEqual([m.requestId for m in receipts], ["dep-1"])

    async def test_resent_deposit_after_the_travel_ended_is_not_refunded_twice(self):
        await self.as_player("ana", "TRAVEL_POOL_JOIN", rations=4, water=2, requestId="dep-1")
        await self.send("GM_END_TRAVEL", None, self.gm)
        await self.as_player("ana", "TRAVEL_POOL_JOIN", rations=4, water=2, requestId="dep-1")
        payouts = [m for m in (await self.state()).travelMail["ana"] if m.kind == "payout"]
        self.assertEqual(len(payouts), 1, "só a devolução do fim da viagem")
        self.assertEqual(payouts[0].payoutRations, 4)


class TravelNpcsAndEmptyPositions(unittest.IsolatedAsyncioTestCase):
    """NPCs nas posições (o Mestre registra o teste) e posições vazias só com permissão."""

    async def asyncSetUp(self):
        state = session(player("ana"), player("bia"), actor("guia"), actor("cacador"))
        state.combatants["cacador"].attributes["Destreza"] = state.combatants["cacador"].attributes["Constituição"].model_copy(
            update={"name": "Destreza", "modifier": 1})
        self.manager = MemoryManager(state)
        self.engine = GameLogic(self.manager)
        self.gm = {"client_id": None, "role": None, "player_id": None}
        await self.send("GM_CONNECT", {"clientId": "gm-1"}, self.gm)
        self.ids = {}
        for name in ("ana", "bia"):
            identity = {"client_id": None, "role": None, "player_id": None}
            await self.send("JOIN_SESSION", {"clientId": f"c-{name}", "combatant": player(name).model_dump()}, identity)
            self.ids[name] = identity
        await self.send("GM_START_TRAVEL", None, self.gm)

    async def send(self, kind, payload=None, identity=None):
        await self.engine.handle_message("room", {"type": kind, "payload": payload}, identity)

    async def as_gm(self, kind, **payload):
        await self.send(kind, {"clientId": "gm-1", **payload}, self.gm)

    async def state(self):
        return await self.manager.get_state("room")

    async def as_player(self, name, kind, **payload):
        await self.send(kind, {"clientId": f"c-{name}", "combatantId": name, **payload}, self.ids[name])

    async def week_mail(self, name):
        return [m for m in (await self.state()).travelMail.get(name, []) if m.kind == "week"][-1]

    async def fill_with_npcs(self):
        await self.as_gm("GM_SET_TRAVEL_POSITION", combatantId="guia", position="navigator")
        await self.as_gm("GM_SET_TRAVEL_POSITION", combatantId="cacador", position="hunter")
        await self.as_player("ana", "SET_TRAVEL_POSITION", position="scout")
        await self.as_player("bia", "SET_TRAVEL_POSITION", position="quartermaster")

    async def test_gm_puts_npcs_in_positions_and_players_cannot(self):
        with self.assertRaises(AuthorizationError):
            await self.as_player("ana", "SET_TRAVEL_POSITION", combatantId="guia", position="scout")
        self.assertNotIn("guia", (await self.state()).travel.positions)
        await self.fill_with_npcs()
        positions = (await self.state()).travel.positions
        self.assertEqual((positions["guia"], positions["cacador"]), ("navigator", "hunter"))
        # O comando do Mestre não mexe na posição de jogadores.
        await self.as_gm("GM_SET_TRAVEL_POSITION", combatantId="ana", position="cook")
        self.assertEqual((await self.state()).travel.positions["ana"], "scout")
        with self.assertRaises(AuthorizationError):
            await self.as_player("ana", "GM_SET_TRAVEL_POSITION", position="cook")

    async def test_empty_required_position_needs_explicit_permission(self):
        await self.as_player("ana", "SET_TRAVEL_POSITION", position="scout")
        with self.assertRaisesRegex(ValueError, "Posições vazias: Navegador, Caçador, Mestre-de-Quartéis"):
            await self.as_gm("GM_ADVANCE_TRAVEL_WEEK", expectedWeek=1)
        self.assertEqual((await self.state()).travel.week, 1)
        await self.as_gm("GM_ADVANCE_TRAVEL_WEEK", expectedWeek=1, allowEmpty=True)
        state = await self.state()
        self.assertEqual(state.travel.week, 2)
        self.assertTrue(any("sem Navegador, Caçador, Mestre-de-Quartéis" in line for line in state.logs))
        # Com todas as obrigatórias preenchidas (o Cozinheiro é opcional), não pede nada.
        await self.fill_with_npcs()
        await self.as_gm("GM_ADVANCE_TRAVEL_WEEK", expectedWeek=2)
        self.assertEqual((await self.state()).travel.week, 3)

    async def test_npc_hunt_and_savings_go_to_the_pool(self):
        await self.fill_with_npcs()
        await self.as_player("ana", "TRAVEL_POOL_JOIN", rations=0, water=10)
        await self.as_gm("GM_TRAVEL_CHECK", combatantId="cacador", label="Sobrevivência", total=14, tableDice=[5, 4])
        await self.as_gm("GM_TRAVEL_VERDICT", combatantId="cacador", passed=True)
        await self.as_gm("GM_ADVANCE_TRAVEL_WEEK", expectedWeek=1)
        state = await self.state()
        ana = await self.week_mail("ana")
        # 5 + 4 + Destreza 1 = 10 rações para o pool; a Ana come 5 delas.
        self.assertEqual(ana.rations.fromPool, 5)
        self.assertAlmostEqual(state.travel.pool["ana"].rations, 5)
        self.assertTrue(any("cacador caçou 10 ração(ões) para o grupo (5 + 4)" in line for line in state.logs))
        self.assertTrue(any("(pelo Mestre)" in line for line in state.logs))

    async def test_without_pool_npc_hunt_and_savings_are_split_between_players(self):
        await self.fill_with_npcs()
        await self.as_gm("GM_SET_TRAVEL_POSITION", combatantId="guia", position="quartermaster")
        await self.as_player("bia", "SET_TRAVEL_POSITION", position="navigator")
        await self.as_gm("GM_TRAVEL_CHECK", combatantId="cacador", label="Sobrevivência", total=5, tableDice=[3, 3])
        await self.as_gm("GM_TRAVEL_VERDICT", combatantId="cacador", passed=False)
        await self.as_gm("GM_TRAVEL_CHECK", combatantId="guia", label="Ofício", total=15, tableDice=[3])
        await self.as_gm("GM_TRAVEL_VERDICT", combatantId="guia", passed=True)
        await self.as_gm("GM_ADVANCE_TRAVEL_WEEK", expectedWeek=1)
        ana, bia = await self.week_mail("ana"), await self.week_mail("bia")
        # Falhou: metade de 3 + 3 + 1 = 3 rações, divididas (2 e 1); 3 poupadas, divididas (2 e 1).
        self.assertEqual((ana.rationsGained, bia.rationsGained), (2, 1))
        self.assertEqual((ana.rations.need, bia.rations.need), (3, 4))

    async def test_end_combat_keeps_travel_companions_and_removes_enemies(self):
        await self.fill_with_npcs()
        state = await self.state()
        state.combatants["lobo"] = actor("lobo", initiative=30)
        state.turn_order.append("lobo")
        self.manager.raw = state.model_dump_json()
        await self.as_gm("END_COMBAT")
        state = await self.state()
        self.assertNotIn("lobo", state.combatants, "inimigo sai")
        self.assertIn("guia", state.combatants, "companheiro com posição fica")
        self.assertIn("cacador", state.combatants)
        self.assertEqual(state.travel.positions["guia"], "navigator")
        self.assertIn("guia", state.turn_order)
        # Ninguém ficou sem posição: encerrar a semana não pede permissão.
        await self.as_gm("GM_ADVANCE_TRAVEL_WEEK", expectedWeek=1)
        self.assertEqual((await self.state()).travel.week, 2)

    async def test_companions_do_not_start_the_combat(self):
        from app.services.turn_order import mark_started_by
        await self.fill_with_npcs()
        state = await self.state()
        state.combatStarted = False
        state.turn_index = state.turn_order.index("ana")
        mark_started_by(state, "ana")
        self.assertFalse(state.combatStarted, "só companheiros: ainda é a viagem")
        state.combatants["lobo"] = actor("lobo")
        state.turn_order.append("lobo")
        mark_started_by(state, "ana")
        self.assertTrue(state.combatStarted, "com um inimigo, o combate começou")

