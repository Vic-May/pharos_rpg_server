"""A arma do NPC guarda a Recarga marcada no app."""

import json
import unittest

from app.models.domain import CombatSession, CombatWeaponData
from tests.test_combat_regressions import actor, session


class NpcWeaponFields(unittest.TestCase):
    def test_reload_survives_the_session_round_trip(self):
        npc = actor("besteiro", weapons={
            "ranged": {"name": "Trovão de Ferro", "damage": "1d10", "attribute": "Destreza",
                       "attackBonus": 0, "range": "24m", "reload": True},
        })
        state = CombatSession.model_validate_json(session(npc).model_dump_json())
        self.assertIs(state.combatants["besteiro"].weapons["ranged"].reload, True)

    def test_old_weapons_still_load(self):
        weapon = CombatWeaponData(name="Adaga", damage="1d4", attribute="Destreza", attackBonus=0, range="1,5m")
        self.assertIsNone(weapon.reload)
        self.assertIn('"reload":null', weapon.model_dump_json())
        self.assertNotIn("error", json.loads(weapon.model_dump_json()))
