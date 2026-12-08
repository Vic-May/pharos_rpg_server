"""Imobilizado, Distraído e Brecha (Livro de Regras) são condições válidas."""

import unittest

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
