"""Viagem Longa (Livro de Regras, Exploração).

O Mestre abre a viagem e encerra cada semana; cada jogador escolhe a sua
Posição de Viagem. O fechamento da semana na ficha (rações, Descanso Longo,
Exaustão) acontece no app de cada jogador.
"""

from uuid import uuid4

from app.core.utils import static_method_log
from app.models.domain import CombatSession, TravelState
from app.models.events import AdvanceTravelWeekPayload, SetTravelPositionPayload

POSITION_LABELS = {
    "navigator": "Navegador",
    "hunter": "Caçador",
    "scout": "Batedor",
    "quartermaster": "Mestre-de-Quartéis",
    "cook": "Cozinheiro",
}


class TravelService:
    @staticmethod
    @static_method_log
    async def start(state: CombatSession):
        if state.travel is not None:
            return
        state.travel = TravelState(id=uuid4().hex)
        state.logs.append("🧭 O Mestre iniciou uma Viagem Longa. Semana 1: escolham suas Posições de Viagem.")

    @staticmethod
    @static_method_log
    async def advance_week(state: CombatSession, payload: dict):
        data = AdvanceTravelWeekPayload(**payload)
        travel = state.travel
        if travel is None or travel.week != data.expectedWeek:
            return
        state.logs.append(
            f"🧭 Fim da Semana {travel.week} de viagem: cada jogador fecha a semana na ficha."
        )
        travel.week += 1

    @staticmethod
    @static_method_log
    async def end(state: CombatSession):
        if state.travel is None:
            return
        weeks = state.travel.week - 1
        state.travel = None
        state.logs.append(f"🏁 O Mestre encerrou a Viagem Longa ({weeks} semana(s) concluída(s)).")

    @staticmethod
    @static_method_log
    async def set_position(state: CombatSession, payload: dict):
        data = SetTravelPositionPayload(**payload)
        travel = state.travel
        combatant = state.combatants.get(data.combatantId)
        if travel is None or combatant is None or combatant.type != "player":
            return
        if data.position is None:
            if travel.positions.pop(data.combatantId, None):
                state.logs.append(f"{combatant.name} deixou a Posição de Viagem.")
            return
        if travel.positions.get(data.combatantId) == data.position:
            return
        travel.positions[data.combatantId] = data.position
        state.logs.append(
            f"🧭 {combatant.name} assumiu a posição de {POSITION_LABELS[data.position]}."
        )
