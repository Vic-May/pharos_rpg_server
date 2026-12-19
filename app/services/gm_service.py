from app.core.utils import static_method_log
from app.models.domain import Combatant, CombatSession, DeathSaves, TravelMailOwner
from app.models.events import RemoveCombatantPayload
from app.services.turn_order import (
    add_to_turn_order,
    remove_from_turn_order,
    resolve_pending_initiative,
    sort_turn_order,
)


class GMService:
    @staticmethod
    @static_method_log
    async def advance_phase(state: CombatSession, payload: dict):
        actor = state.combatants.get(payload.get("combatantId"))
        if not actor or actor.type != "npc":
            return
        index = actor.currentPhaseIndex
        # O índice esperado torna cliques repetidos idempotentes.
        if payload.get("expectedPhaseIndex", index) != index or index >= len(actor.phases):
            return
        phase = actor.phases[index]
        stance = next((s for s in actor.stances if s.id == actor.activeStanceId), None)
        bonus = (stance.acBonus or 0) if stance else 0
        if stance and stance.acAttribute:
            attribute = actor.attributes.get(stance.acAttribute)
            bonus += attribute.modifier if attribute else 0
        actor.armorClass = phase.armorClass if phase.armorClass is not None else actor.armorClass - bonus
        actor.activeStanceId = None
        actor.baseArmorClass = actor.armorClass
        for field in ("name", "image", "stances", "skills", "weapons"):
            value = getattr(phase, field)
            if value is not None:
                setattr(actor, field, value)
        if phase.maxHp is not None:
            actor.hp.max = phase.maxHp
        actor.hp.current = actor.hp.max
        actor.deathSaves = DeathSaves()
        # Condições, foco e ações permanecem: mudar de fase não concede outro turno.
        actor.currentPhaseIndex += 1
        state.logs.append(f"{actor.name} avançou para a fase {actor.currentPhaseIndex + 1}.")

    @staticmethod
    @static_method_log
    async def add_npc(state: CombatSession, payload: dict):
        new_npc = Combatant(**payload)
        if new_npc.type == "npc":
            # Inimigos entraram: quem não rolou a iniciativa recebe a do servidor.
            resolve_pending_initiative(state)
        state.combatants[new_npc.id] = new_npc
        add_to_turn_order(state, new_npc)
        state.logs.append(f"(GM) Adicionou: {new_npc.name}")

    @staticmethod
    def sort_turn_order(state: CombatSession):
        """Ordena por iniciativa (maior primeiro) sem mudar de quem é o turno."""
        sort_turn_order(state)

    @staticmethod
    @static_method_log
    async def gm_connect(state: CombatSession):
        if not state.logs or "Mestre (GM) conectou" not in state.logs[-1]:
            state.logs.append("O Mestre (GM) conectou na sala.")

    @staticmethod
    @static_method_log
    async def update_combatant(state: CombatSession, payload: dict):
        target_id = payload["combatantId"]
        value = payload["value"]
        field = payload["field"]

        combatant = state.combatants.get(target_id)

        if combatant and field == "initiative":
            # Nova iniciativa: reordena a fila; o engine envia o estado a todos.
            combatant.initiative = int(value)
            combatant.initiativePending = False
            GMService.sort_turn_order(state)
            state.logs.append(
                f"Mestre mudou a iniciativa de {combatant.name} para {combatant.initiative}."
            )
            return

        if combatant:
            from app.managers.connection import manager

            # 1. Calcula a diferença e gera o texto do log conforme o campo alterado
            if field == "hp_current":
                old_hp = combatant.hp.current
                diff = old_hp - value
                action_text = "curou" if diff < 0 else "deu dano em"
                log_msg = f"Mestre {action_text} {combatant.name}: {abs(diff)} PV."
                if old_hp <= 0 and value > 0:
                    combatant.deathSaves.successes = 0
                    combatant.deathSaves.failures = 0
                combatant.hp.current = value
            else:  # field == "current_focus" (o engine já recusou outros campos)
                diff = combatant.focus.current - value
                action_text = "recuperou" if diff < 0 else "gastou"
                log_msg = f"Mestre {action_text} foco de {combatant.name}: {abs(diff)}."
                combatant.focus.current = value

            # 2. IMPORTANTE: Adiciona o log ao estado da sessão para ser persistido
            state.logs.append(log_msg)

            # 3. Determina as chaves do evento para o broadcast
            event = "HP_UPDATE" if field == "hp_current" else "FOCUS_UPDATE"
            payload_key = "newHp" if field == "hp_current" else "newFocus"

            # 4. Envia o evento com o log recém-criado
            await manager.broadcast_event(
                state.session_id,
                event,
                {
                    "combatantId": target_id,
                    payload_key: value,
                    "log": state.logs[-1],  # Agora state.logs[-1] é o log_msg acima
                },
            )

    @staticmethod
    @static_method_log
    async def remove_combatant(state: CombatSession, payload: dict):
        """
        Remove um combatente (morto ou deletado) e ajusta o índice de turno
        para a fila não pular ninguém incorretamente.
        """
        # Converte payload
        data = RemoveCombatantPayload(**payload)
        c_id = data.combatantId

        if c_id not in state.combatants:
            return

        # 1. Recupera nome para o log antes de deletar
        name = state.combatants[c_id].name
        # Na Viagem Longa, quem sai leva a parte do pool (antes de sumir da sessão).
        from app.services.travel_service import TravelService

        TravelService.remove_member(state, c_id)
        # Resultados pendentes (devolução do pool, semanas): o dono ainda
        # precisa confirmá-los depois de sair da sessão.
        if state.travelMail.get(c_id):
            state.travelMailOwners[c_id] = TravelMailOwner(
                clientId=state.combatantOwners.get(c_id),
                sheetId=state.combatants[c_id].sheetId,
            )

        # 2. Remove dos dados e da ordem (todas as entradas, se tiver dois turnos)
        del state.combatants[c_id]
        state.combatantOwners.pop(c_id, None)
        remove_from_turn_order(state, c_id)

        state.logs.append(f"{name} foi removido do combate.")

    @staticmethod
    @static_method_log
    async def end_combat(state: CombatSession):
        # 1. Identificar quem são os jogadores (para mantê-los). Numa Viagem
        # Longa, os NPCs com Posição de Viagem são companheiros e também ficam.
        companions = set(state.travel.positions) if state.travel else set()
        player_ids = [
            c_id
            for c_id, char in state.combatants.items()
            if char.type == "player" or (char.type == "npc" and c_id in companions)
        ]

        # 2. Resetar Ações dos Jogadores (Restaurar economia de ação)
        for p_id in player_ids:
            player = state.combatants[p_id]
            if player.type != "player":
                continue
            player.turnActions.standard = True
            player.turnActions.bonus = True
            player.turnActions.reaction = True
            # O próximo combate pede uma iniciativa nova ao jogador.
            player.initiativePending = True
            # Opcional: Remover posturas de combate?
            # player.activeStanceId = None

        # 3. Limpar NPCs da memória (Combatants)
        # Cria um novo dict apenas com os players
        state.combatants = {p_id: state.combatants[p_id] for p_id in player_ids}
        state.combatantOwners = {
            p_id: owner for p_id, owner in state.combatantOwners.items() if p_id in player_ids
        }

        # 4. Limpar a Ordem de Turno
        # Opção A: Zera tudo (Ninguém tem turno)
        state.turn_order = []
        state.turn_index = 0

        # Opção B (Recomendada): Mantém players na lista para eles verem seus HPs,
        # mas sem ordem de iniciativa específica.
        state.turn_order = player_ids
        # O próximo combate começa do zero: pela maior iniciativa.
        state.combatStarted = False
        sort_turn_order(state)

        # Log Final
        state.logs.append("🏆 O Mestre encerrou o combate! (Modo Narrativo)")
