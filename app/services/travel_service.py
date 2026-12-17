"""Viagem Longa (Livro de Regras, Exploração).

O Mestre abre a viagem e encerra cada semana; cada jogador escolhe a sua
Posição de Viagem e rola o teste dela no app, e o Mestre diz se passou.

Os jogadores podem juntar rações e água num pool do grupo. Ao fim da semana
o servidor:
1. soma a caça (2d6 + Destreza; metade se o Caçador falhar) ao pool, ou à
   mochila de quem caçou fora do pool;
2. desconta a economia (1d6 do Mestre-de-Quartéis ou do Cozinheiro que
   passou) do consumo do pool, ou do próprio consumo de quem não está nele;
3. paga 5 rações e 5 águas por membro, mais o consumo semanal do pet. Se não
   houver para todos, divide o que há proporcionalmente e cada um completa
   com a própria mochila;
4. entrega a cada jogador o resultado da semana (`travelMail`). O Descanso
   Longo e a Exaustão são aplicados na ficha, no app.
"""

import math
import random
from uuid import uuid4

from app.core.utils import static_method_log
from app.models.domain import (
    CombatSession,
    PoolMember,
    SupplyShare,
    TravelCheck,
    TravelMail,
    TravelState,
)
from app.models.events import (
    AdvanceTravelWeekPayload,
    GmTravelCheckPayload,
    SetTravelPositionPayload,
    TravelCheckPayload,
    TravelMailAckPayload,
    TravelPoolJoinPayload,
    TravelPoolLeavePayload,
    TravelVerdictPayload,
)

POSITION_LABELS = {
    "navigator": "Navegador",
    "hunter": "Caçador",
    "scout": "Batedor",
    "quartermaster": "Mestre-de-Quartéis",
    "cook": "Cozinheiro",
}

# Posições sem as quais a semana anda às cegas; a do Cozinheiro é opcional.
REQUIRED_POSITIONS = ("navigator", "hunter", "scout", "quartermaster")

RATIONS_PER_WEEK = 5
WATER_PER_WEEK = 5
# Resultados guardados por jogador até o app buscá-los.
MAIL_LIMIT = 20
# Pedidos de depósito lembrados para ignorar reenvios.
REQUEST_LIMIT = 200
PET_SHARE_FIELD = {"rations": "petRations", "water": "petWater"}


def roll(sides: int) -> int:
    """Dado do servidor; os testes trocam por valores fixos."""
    return random.randint(1, sides)


def _post(state: CombatSession, combatant_id: str, mail: TravelMail) -> None:
    box = state.travelMail.setdefault(combatant_id, [])
    box.append(mail)
    del box[:-MAIL_LIMIT]


def _dexterity(combatant) -> int:
    """Modificador de Destreza do combatente na sessão (0 sem o atributo)."""
    attribute = (combatant.attributes or {}).get("Destreza")
    return attribute.modifier if attribute else 0


def _remember(state: CombatSession, key: str | None, answer: TravelMail) -> None:
    """Guarda a resposta de um depósito; os mais antigos saem depois de REQUEST_LIMIT."""
    if key is None:
        return
    state.travelRequestLog[key] = answer
    while len(state.travelRequestLog) > REQUEST_LIMIT:
        del state.travelRequestLog[next(iter(state.travelRequestLog))]


def _pool_total(pool: dict[str, PoolMember], field: str) -> float:
    return sum(getattr(member, field) for member in pool.values())


def _split(available: int, needs: dict[str, int]) -> dict[str, int]:
    """Quanto o pool paga a cada um: tudo se der, senão a parte proporcional."""
    total = sum(needs.values())
    if total <= available:
        return dict(needs)
    if total == 0:
        return {key: 0 for key in needs}
    exact = {key: available * need / total for key, need in needs.items()}
    shares = {key: math.floor(value) for key, value in exact.items()}
    # O que sobra do arredondamento vai para quem perdeu mais fração.
    leftover = available - sum(shares.values())
    for key in sorted(exact, key=lambda k: exact[k] - shares[k], reverse=True)[:leftover]:
        shares[key] += 1
    return shares


def _reduce(needs: dict[str, int], amount: int) -> dict[str, int]:
    """Distribui a economia de rações entre os membros, uma por vez."""
    needs = dict(needs)
    while amount > 0 and any(needs.values()):
        for key in sorted(needs):
            if amount > 0 and needs[key] > 0:
                needs[key] -= 1
                amount -= 1
    return needs


def _consume(pool: dict[str, PoolMember], field: str, amount: int) -> None:
    """Tira do pool mantendo a proporção da parte de cada membro."""
    total = _pool_total(pool, field)
    if amount <= 0 or total <= 0:
        return
    factor = max(0.0, (total - amount) / total)
    for member in pool.values():
        setattr(member, field, getattr(member, field) * factor)


def _leave(state: CombatSession, travel: TravelState, combatant_id: str) -> None:
    """Sai do pool levando a parte inteira; a fração fica com os outros."""
    member = travel.pool.pop(combatant_id, None)
    if member is None:
        return
    payout = {}
    for field in ("rations", "water"):
        balance = getattr(member, field)
        payout[field] = math.floor(balance + 1e-9)
        remainder = balance - payout[field]
        total = _pool_total(travel.pool, field)
        if remainder > 0 and travel.pool:
            for other in travel.pool.values():
                share = getattr(other, field) / total if total > 0 else 1 / len(travel.pool)
                setattr(other, field, getattr(other, field) + remainder * share)
    _post(state, combatant_id, TravelMail(
        id=uuid4().hex, kind="payout", travelId=travel.id,
        payoutRations=payout["rations"], payoutWater=payout["water"],
    ))
    name = state.combatants[combatant_id].name if combatant_id in state.combatants else combatant_id
    state.logs.append(
        f"🎒 {name} saiu do pool levando {payout['rations']} ração(ões) e {payout['water']} água(s)."
    )


def _assign(
    state: CombatSession, travel: TravelState, cid: str, name: str, position: str | None,
) -> None:
    """Põe ou tira alguém de uma posição; trocar descarta o teste da semana."""
    if travel.positions.get(cid) == position:
        return
    travel.checks.pop(cid, None)
    if position is None:
        travel.positions.pop(cid, None)
        state.logs.append(f"{name} deixou a Posição de Viagem.")
        return
    travel.positions[cid] = position
    state.logs.append(f"🧭 {name} assumiu a posição de {POSITION_LABELS[position]}.")


def empty_positions(travel: TravelState) -> list[str]:
    """Posições obrigatórias sem ninguém (jogador ou NPC)."""
    taken = set(travel.positions.values())
    return [p for p in REQUIRED_POSITIONS if p not in taken]


def _table_dice(check: TravelCheck, count: int, sides: int) -> list[int] | None:
    """Os dados que o jogador tirou na mesa, se vieram certos; senão, None."""
    dice = check.tableDice
    if len(dice) == count and all(1 <= d <= sides for d in dice):
        return list(dice)
    return None


def _share_equally(amount: int, keys: list[str]) -> dict[str, int]:
    """Divide um total inteiro igualmente; o resto vai para os primeiros."""
    if not keys:
        return {}
    base, extra = divmod(amount, len(keys))
    return {key: base + (1 if index < extra else 0) for index, key in enumerate(sorted(keys))}


def _resolve_checks(
    travel: TravelState, mails: dict[str, TravelMail], notes: list[str] | None = None,
    names: dict[str, str] | None = None,
) -> int:
    """Caça e economia dos testes julgados. Devolve a economia que vale para o pool."""
    hunted_to_pool = 0
    pool_savings = 0
    npc_hunted = 0
    npc_saved = 0
    for cid, check in travel.checks.items():
        mail = mails.get(cid)
        if mail is None:
            # NPC numa posição: o efeito vale para o grupo (pool ou jogadores).
            if check.passed is None:
                continue
            name = (names or {}).get(cid, cid)
            if check.position == "hunter":
                dice = _table_dice(check, 2, 6) or [roll(6), roll(6)]
                total = max(0, sum(dice) + check.dexterity)
                gained = total if check.passed else total // 2
                npc_hunted += gained
                if notes is not None:
                    notes.append(f"🏹 {name} caçou {gained} ração(ões) para o grupo ({' + '.join(map(str, dice))}).")
            elif check.passed and check.position in ("quartermaster", "cook") and check.cookChoice != "focus":
                saved = (_table_dice(check, 1, 6) or [roll(6)])[0]
                npc_saved += saved
                if notes is not None:
                    notes.append(f"🥫 {name} poupou {saved} ração(ões) do grupo.")
            continue
        mail.passed = check.passed
        if check.passed is None:
            continue
        if check.position == "hunter":
            dice = _table_dice(check, 2, 6) or [roll(6), roll(6)]
            mail.dice["hunt"] = dice
            total = max(0, sum(dice) + check.dexterity)
            gained = total if check.passed else total // 2
            if mail.member:
                mail.rationsHuntedToPool = gained
                hunted_to_pool += gained
            else:
                mail.rationsGained = gained
        elif check.passed and check.position == "cook" and check.cookChoice == "focus":
            mail.temporaryFocus = (_table_dice(check, 1, 4) or [roll(4)])[0]
            mail.dice["cookFocus"] = [mail.temporaryFocus]
        elif check.passed and check.position in ("quartermaster", "cook"):
            saved = (_table_dice(check, 1, 6) or [roll(6)])[0]
            mail.dice["saved"] = [saved]
            mail.rationsSaved = saved
            if mail.member:
                pool_savings += saved
            else:
                mail.rations.need = max(0, mail.rations.need - saved)

    members = [cid for cid, mail in mails.items() if mail.member]
    if members:
        # Caça e economia dos NPCs vão para o pool do grupo.
        hunted_to_pool += npc_hunted
        pool_savings += npc_saved
    else:
        # Sem pool: divididas igualmente entre os jogadores.
        players = list(mails)
        for cid, share in _share_equally(npc_hunted, players).items():
            mails[cid].rationsGained = (mails[cid].rationsGained or 0) + share
        for cid, share in _share_equally(npc_saved, players).items():
            mails[cid].rations.need = max(0, mails[cid].rations.need - share)

    # A caça entra no pool dividida igualmente entre os membros presentes.
    for cid in members:
        travel.pool[cid].rations += hunted_to_pool / len(members)
    return pool_savings


def _pay_week(
    travel: TravelState, mails: dict[str, TravelMail], members: list[str], pool_savings: int,
) -> None:
    """O pool paga a semana dos membros e dos pets, dividindo se faltar."""
    for field, own_need, pet_field in (
        ("rations", RATIONS_PER_WEEK, "petRations"),
        ("water", WATER_PER_WEEK, "petWater"),
    ):
        own = {
            cid: travel.pool[cid].waterNeed if field == "water" else own_need
            for cid in members
        }
        pets = {cid: getattr(travel.pool[cid], pet_field) for cid in members}
        if field == "rations":
            # A economia vale para o grupo: primeiro o consumo dos jogadores.
            reduced = _reduce(own, pool_savings)
            leftover = pool_savings - (sum(own.values()) - sum(reduced.values()))
            own, pets = reduced, _reduce(pets, leftover)
        needs = {cid: own[cid] + pets[cid] for cid in members}
        available = math.floor(_pool_total(travel.pool, field) + 1e-9)
        paid = _split(available, needs)
        _consume(travel.pool, field, sum(paid.values()))
        for cid in members:
            own_paid = min(own[cid], paid[cid])
            setattr(mails[cid], field, SupplyShare(need=own[cid], fromPool=own_paid))
            setattr(mails[cid], PET_SHARE_FIELD[field], SupplyShare(need=pets[cid], fromPool=paid[cid] - own_paid))


def _term(value: int, name: str | None = None) -> str:
    sign = "+" if value >= 0 else "−"
    return f"{sign} {abs(value)}" + (f" ({name})" if name else "")


def _check_text(data: TravelCheckPayload) -> str:
    """
    Conta do teste no mesmo formato das perícias do app (describeTravelCheck):
    "Sobrevivência: d20 14 + 1 (Sabedoria) + 0 (Sobrevivência) = 15", com
    "d20 [14, 6] → 6" e " · Desvantagem" quando houver, e " · d20 da mesa".
    """
    if data.autoFail:
        return f"{data.label}: Falha automática."
    kept = min(data.rolls) if data.rolls else data.total - data.bonus
    dice = (
        f"d20 [{', '.join(str(r) for r in data.rolls)}] → {kept}"
        if len(data.rolls) > 1
        else f"d20 {kept}"
    )
    if data.attribute is not None and data.attributeBonus is not None:
        terms = [_term(data.attributeBonus, data.attribute)]
        if data.skillBonus is not None:
            terms.append(_term(data.skillBonus, data.label))
    else:
        # App antigo, sem as partes do bônus.
        terms = [_term(data.bonus)]
    notes = "".join(
        f" · {note}"
        for note, on in (("Desvantagem", data.disadvantage or len(data.rolls) > 1), ("d20 da mesa", data.tableRoll))
        if on
    )
    return f"{data.label}: {dice} {' '.join(terms)} = {data.total}{notes}"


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
    async def end(state: CombatSession):
        travel = state.travel
        if travel is None:
            return
        for combatant_id in list(travel.pool):
            _leave(state, travel, combatant_id)
        weeks = travel.week - 1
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
        _assign(state, travel, data.combatantId, combatant.name, data.position)

    @staticmethod
    @static_method_log
    async def gm_set_position(state: CombatSession, payload: dict):
        """Mestre põe (ou tira) um NPC numa Posição de Viagem."""
        data = SetTravelPositionPayload(**payload)
        travel = state.travel
        combatant = state.combatants.get(data.combatantId)
        if travel is None or combatant is None or combatant.type != "npc":
            return
        _assign(state, travel, data.combatantId, combatant.name, data.position)

    @staticmethod
    @static_method_log
    async def gm_report_check(state: CombatSession, payload: dict):
        """Mestre registra o teste de um NPC; pode corrigir até decidir se passou."""
        data = GmTravelCheckPayload(**payload)
        travel = state.travel
        combatant = state.combatants.get(data.combatantId)
        position = travel.positions.get(data.combatantId) if travel else None
        if combatant is None or combatant.type != "npc" or position is None:
            return
        dexterity = _dexterity(combatant)
        travel.checks[data.combatantId] = TravelCheck(
            position=position,
            label=data.label,
            total=data.total,
            dexterity=dexterity,
            cookChoice=data.cookChoice if position == "cook" else None,
            tableDice=data.tableDice,
        )
        state.logs.append(
            f"🎲 {combatant.name} ({POSITION_LABELS[position]}): {data.label} = {data.total} (pelo Mestre)"
        )

    @staticmethod
    @static_method_log
    async def report_check(state: CombatSession, payload: dict):
        data = TravelCheckPayload(**payload)
        travel = state.travel
        combatant = state.combatants.get(data.combatantId)
        position = travel.positions.get(data.combatantId) if travel else None
        # Um teste por semana, da posição atual.
        if combatant is None or position is None or data.combatantId in travel.checks:
            return
        travel.checks[data.combatantId] = TravelCheck(
            position=position,
            label=data.label,
            total=data.total,
            rolls=data.rolls,
            bonus=data.bonus,
            autoFail=data.autoFail,
            # A Destreza da caça vem da ficha que o servidor tem, não do app.
            dexterity=_dexterity(combatant),
            cookChoice=data.cookChoice if position == "cook" else None,
            tableDice=data.tableDice,
            passed=False if data.autoFail else None,
        )
        state.logs.append(
            f"🎲 {combatant.name} ({POSITION_LABELS[position]}): {_check_text(data)}"
        )

    @staticmethod
    @static_method_log
    async def set_verdict(state: CombatSession, payload: dict):
        data = TravelVerdictPayload(**payload)
        check = state.travel.checks.get(data.combatantId) if state.travel else None
        if check is None or check.autoFail:
            return
        check.passed = data.passed

    @staticmethod
    @static_method_log
    async def join_pool(state: CombatSession, payload: dict):
        data = TravelPoolJoinPayload(**payload)
        travel = state.travel
        combatant = state.combatants.get(data.combatantId)
        # Cada pedido é lembrado por jogador, com a resposta dada.
        key = f"{data.combatantId}:{data.requestId}" if data.requestId else None
        if key is not None:
            answered = state.travelRequestLog.get(key)
            if answered is not None:
                # Reenvio: se a resposta saiu da caixa sem o app ver, manda de novo.
                box = state.travelMail.get(data.combatantId, [])
                if not any(mail.requestId == data.requestId for mail in box):
                    _post(state, data.combatantId, answered.model_copy(update={"id": uuid4().hex}))
                return
            if data.requestId in state.travelRequests:
                return  # Tratado antes desta versão (sem a resposta guardada).
        other_travel = data.travelId is not None and (travel is None or travel.id != data.travelId)
        if travel is None or combatant is None or combatant.type != "player" or other_travel:
            # O app já tirou da mochila: devolve, para nada se perder (também
            # um depósito antigo que chega depois de outra viagem começar).
            if data.rations or data.water or data.requestId:
                payout = TravelMail(
                    id=uuid4().hex, kind="payout", travelId=travel.id if travel else "",
                    requestId=data.requestId,
                    payoutRations=data.rations, payoutWater=data.water,
                )
                _post(state, data.combatantId, payout)
                _remember(state, key, payout)
            return
        member = travel.pool.setdefault(data.combatantId, PoolMember())
        member.rations += data.rations
        member.water += data.water
        member.petRations = data.petRations
        member.petWater = data.petWater
        if data.waterNeed is not None:
            member.waterNeed = data.waterNeed
        if data.requestId:
            receipt = TravelMail(
                id=uuid4().hex, kind="receipt", travelId=travel.id, requestId=data.requestId,
            )
            _post(state, data.combatantId, receipt)
            _remember(state, key, receipt)
        # Sem nada depositado é só a atualização do consumo (pet, Aquam).
        if data.rations or data.water:
            state.logs.append(
                f"🎒 {combatant.name} pôs no pool {data.rations} ração(ões) e {data.water} água(s)."
            )

    @staticmethod
    def remove_member(state: CombatSession, combatant_id: str) -> None:
        """Jogador removido da sessão: sai do pool levando a parte dele."""
        if state.travel is not None:
            _leave(state, state.travel, combatant_id)
            state.travel.positions.pop(combatant_id, None)
            state.travel.checks.pop(combatant_id, None)

    @staticmethod
    @static_method_log
    async def leave_pool(state: CombatSession, payload: dict):
        data = TravelPoolLeavePayload(**payload)
        if state.travel is not None:
            _leave(state, state.travel, data.combatantId)

    @staticmethod
    @static_method_log
    async def advance_week(state: CombatSession, payload: dict):
        data = AdvanceTravelWeekPayload(**payload)
        travel = state.travel
        if travel is None or travel.week != data.expectedWeek:
            return
        empty = empty_positions(travel)
        if empty and not data.allowEmpty:
            labels = ", ".join(POSITION_LABELS[p] for p in empty)
            raise ValueError(f"Posições vazias: {labels}. Confirme para encerrar a semana assim.")

        players = [cid for cid, c in state.combatants.items() if c.type == "player"]
        members = [cid for cid in players if cid in travel.pool]
        mails = {
            cid: TravelMail(
                id=uuid4().hex, kind="week", travelId=travel.id, week=travel.week,
                member=cid in travel.pool, position=travel.positions.get(cid),
                rations=SupplyShare(need=RATIONS_PER_WEEK),
                water=SupplyShare(need=WATER_PER_WEEK),
            )
            for cid in players
        }

        notes: list[str] = []
        names = {cid: c.name for cid, c in state.combatants.items()}
        pool_savings = _resolve_checks(travel, mails, notes, names)
        _pay_week(travel, mails, members, pool_savings)
        if empty:
            labels = ", ".join(POSITION_LABELS[p] for p in empty)
            state.logs.append(f"⚠️ Semana {travel.week} sem {labels}: o Mestre encerrou assim mesmo.")
        state.logs.extend(notes)

        for cid, mail in mails.items():
            _post(state, cid, mail)
        state.logs.append(
            f"🧭 Fim da Semana {travel.week} de viagem: cada jogador fecha a semana na ficha."
        )
        travel.week += 1
        travel.checks = {}

    @staticmethod
    @static_method_log
    async def ack_mail(state: CombatSession, payload: dict):
        data = TravelMailAckPayload(**payload)
        box = state.travelMail.get(data.combatantId)
        if not box:
            return
        done = set(data.ids)
        box[:] = [mail for mail in box if mail.id not in done]
        if not box:
            del state.travelMail[data.combatantId]
            # Jogador removido que já guardou tudo: não precisa mais confirmar nada.
            state.travelMailOwners.pop(data.combatantId, None)
