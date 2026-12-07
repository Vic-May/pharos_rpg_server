"""A arma do NPC guarda o tipo e a Recarga escolhidos no app."""

import json
import unittest

from app.models.domain import CombatSession, CombatWeaponData
from tests.test_combat_regressions import actor, session


class NpcWeaponFields(unittest.TestCase):
    def test_kind_and_reload_survive_the_session_round_trip(self):
        npc = actor("besteiro", weapons={
            "ranged": {"name": "Arma do Capitão", "damage": "1d10", "attribute": "Destreza",
                       "attackBonus": 0, "range": "24m", "kind": "musket", "reload": True},
        })
        state = CombatSession.model_validate_json(session(npc).model_dump_json())
        ranged = state.combatants["besteiro"].weapons["ranged"]
        self.assertEqual((ranged.kind, ranged.reload), ("musket", True))

    def test_old_weapons_still_load(self):
        weapon = CombatWeaponData(name="Adaga", damage="1d4", attribute="Destreza", attackBonus=0, range="1,5m")
        self.assertEqual((weapon.kind, weapon.reload), (None, None))
        self.assertNotIn("error", json.loads(weapon.model_dump_json()))

    def test_kind_is_bounded(self):
        with self.assertRaises(ValueError):
            CombatWeaponData(name="x", damage="1d4", attribute="Força", attackBonus=0, range="1m", kind="k" * 40)
