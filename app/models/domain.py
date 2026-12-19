import json
from typing import Any, Literal

from pydantic import BaseModel, Field

SaveTiming = Literal["start", "end"]

AttributeName = Literal[
    "Constituição", "Força", "Carisma", "Sabedoria", "Inteligência", "Destreza"
]

CharacterClass = Literal[
    "Guerreiro", "Corsário", "Vanguarda", "Mago", "Apóstata", "Atirador", "Orador"
]

ActionType = Literal[
    "Padrão", "Movimento", "Reação", "Completa", "Livre", "Ação Bônus", "Ação Lendária"
]


class Attribute(BaseModel):
    name: AttributeName
    value: int
    modifier: int


class StatsPair(BaseModel):
    current: int
    max: int


class TurnActions(BaseModel):
    standard: bool = True
    bonus: bool = True
    reaction: bool = True


class Skill(BaseModel):
    id: str
    name: str
    cost: int
    actionType: ActionType
    description: str
    level: int

    usesWeaponDamage: bool | None = False
    weaponType: str | None = None
    bonusDamage: str | None = None
    damageType: str | None = None

    isHealing: bool | None = False
    healFormula: str | None = None
    isBuff: bool | None = False
    buffEffect: str | None = None
    legendaryCost: int | None = 1

    # Se quiser tipar o dicionário do saveRequest:
    saveRequest: dict[str, Any] | None = None


class Stance(BaseModel):
    id: str
    name: str
    benefit: str
    restriction: str
    maneuver: str
    recovery: str | None = None
    acBonus: int | None = 0
    acAttribute: AttributeName | None = None


# --- SISTEMA DE CONDIÇÕES ---
ConditionName = Literal[
    "Cego", "Surdo", "Prostrado", "Confuso", "Amedrontado",
    "Intimidado", "Incapacitado", "Paralisado", "Envenenado",
    "Agarrado", "Lento", "Atordoado",
    # Livro de Regras: Condições e Especializações (Vanguarda).
    "Imobilizado", "Distraído", "Brecha",
    # Livro de Regras (15/12): condições novas.
    "Desequilibrado", "Silenciado",
]


class ActiveCondition(BaseModel):
    id: str  # ID único da aplicação da condição
    name: ConditionName
    appliedAtTurn: int  # Turno em que foi aplicada
    durationTurns: int | None = None  # None = permanente até remoção manual
    sourceId: str  # Quem aplicou
    description: str  # Efeito mecânico
    # Salvaguarda para sair da condição no fim do próprio turno (definida pelo
    # Mestre ao aplicar); sem ela, a condição sai pela duração ou pelo Mestre.
    saveAttribute: AttributeName | None = None
    saveDC: int | None = Field(default=None, ge=1, le=40)
    # Quando a salvaguarda acontece (livro: repetidas no início do turno do afetado).
    saveTiming: SaveTiming = "start"
    saveAttempted: bool = False


class Spell(BaseModel):
    id: str
    name: str
    school: str = "Universal"
    circle: int = 1
    description: str = ""
    effect: str = ""
    cost: int = 0

    isAttack: bool = False
    isAreaAttack: bool = False
    saveAttribute: AttributeName | None = None
    saveEffect: str | None = None
    conditionOnFail: ConditionName | None = None
    durationTurns: int | None = None
    halfOnSave: bool | None = None
    damageFormula: str | None = None  # Ex: "1d10"
    actionType: str = "standard"

    isHealing: bool = False
    healFormula: str | None = None
    requiredRace: str | None = None


class DeathSaves(BaseModel):
    successes: int = 0
    failures: int = 0


class CombatWeaponData(BaseModel):
    name: str
    damage: str
    attribute: AttributeName
    attackBonus: int
    range: str
    damageBonus: int = 0
    damageIncludesAttribute: bool | None = None
    # Propriedade Recarga marcada à mão pelo Mestre; None = o app deduz pelo nome.
    reload: bool | None = None
    # False: a classe não tem proficiência na arma (o app não soma a Proficiência).
    proficient: bool | None = None
    # True: attackBonus já é o acerto total da ficha (criaturas do compêndio).
    attackBonusIsTotal: bool | None = None


class NpcPhase(BaseModel):
    name: str | None = None
    image: str | None = None
    maxHp: int | None = Field(default=None, gt=0)
    armorClass: int | None = Field(default=None, ge=0)
    stances: list[Stance] | None = None
    skills: list[Skill] | None = None
    weapons: dict[str, CombatWeaponData] | None = None


class CombatFeat(BaseModel):
    id: str
    name: str
    category: str
    benefit: str
    objective: str | None = None
    prerequisite: str | None = None
    slotLevel: int | None = None
    attributeChoices: list[AttributeName] | None = None
    manualBenefits: bool | None = None


# Multiataque: no máximo 5 ataques na ação de Ataque.
MAX_ATTACKS_PER_ACTION = 5


class Combatant(BaseModel):
    model_config = {"extra": "ignore"}

    id: str
    sheetId: str | None = None
    name: str
    baseName: str | None = None
    level: int = Field(default=1, ge=1)
    medicineBonus: int | None = None
    image: str | None = None
    compendiumSlug: str | None = None
    feats: list[CombatFeat] = Field(default_factory=list)
    factionFeat: CombatFeat | None = None
    specialFeat: CombatFeat | None = None
    specialization: dict[str, Any] | None = None

    initiative: int
    # Combate encerrado: a iniciativa do próximo ainda não foi rolada.
    initiativePending: bool = False
    # d20 + este bônus quando o servidor rola por quem não respondeu. Fichas
    # antigas não mandam: vale o modificador de Destreza.
    initiativeBonus: int | None = Field(default=None, ge=-20, le=40)
    hp: StatsPair
    focus: StatsPair
    type: Literal["player", "npc", "pet"]
    ownerId: str | None = None  # ID do player dono (para pets)

    armorClass: int
    baseArmorClass: int | None = None
    speed: str | None = None

    attributes: dict[str, Attribute] = {}

    equipment: str | None = None
    actions: str | None = None

    weapons: dict[str, CombatWeaponData] | None = None

    stances: list[Stance] = []
    skills: list[Skill] = []
    spells: list[Spell] = []

    activeStanceId: str | None = None
    phases: list[NpcPhase] = Field(default_factory=list)
    currentPhaseIndex: int = Field(default=0, ge=0)

    # Condições ativas (ex: Cego, Prostrado, Confuso)
    conditions: list[ActiveCondition] = []

    turnActions: TurnActions
    deathSaves: DeathSaves = DeathSaves()

    # Livro de Regras: Exaustão (0 a 6) e categoria de carga, enviadas pela ficha.
    exhaustionLevel: int = Field(default=0, ge=0, le=6)
    encumbrance: Literal["light", "heavy", "overloaded"] = "light"
    legendaryActionsMax: int = Field(default=0, ge=0)
    # Criaturas com dois turnos por rodada (o segundo na iniciativa - 10).
    turnsPerRound: int = Field(default=1, ge=1, le=2)
    # Multiataque: quantos ataques a criatura faz na ação de Ataque.
    attacksPerAction: int = Field(default=1, ge=1, le=MAX_ATTACKS_PER_ACTION)
    legendaryActionsRemaining: int = Field(default=0, ge=0)


TravelPosition = Literal["navigator", "hunter", "scout", "quartermaster", "cook"]


class TravelCheck(BaseModel):
    """Teste da Posição de Viagem rolado no app; o Mestre diz se passou."""

    position: TravelPosition
    label: str
    total: int
    rolls: list[int] = Field(default_factory=list)
    bonus: int = 0
    # Sobrecarga: falha automática em testes físicos de Destreza.
    autoFail: bool = False
    # Modificador de Destreza do Caçador (2d6 + Destreza rações).
    dexterity: int = 0
    # Cozinheiro: Foco Temporário ou poupar rações, se passar.
    cookChoice: Literal["focus", "rations"] | None = None
    # Dados tirados na mesa para o efeito da posição (2d6 da caça, d6 da
    # economia ou d4 do Foco do Cozinheiro); vazio: o servidor rola.
    tableDice: list[int] = Field(default_factory=list, max_length=2)
    passed: bool | None = None


class PoolMember(BaseModel):
    """Parte de um jogador no pool de mantimentos do grupo."""

    rations: float = Field(default=0, ge=0)
    water: float = Field(default=0, ge=0)
    # Consumo semanal do pet do jogador, pago pelo pool.
    petRations: int = Field(default=0, ge=0)
    petWater: int = Field(default=0, ge=0)
    # Água da semana do próprio jogador; 0 com um Aquam, que produz a água.
    waterNeed: int = Field(default=5, ge=0)


class TravelState(BaseModel):
    """Viagem Longa (Livro de Regras): turnos de uma semana e Posições de Viagem."""

    id: str
    week: int = Field(default=1, ge=1)
    # combatantId -> posição. Uma posição por jogador; várias pessoas podem
    # dividir a mesma posição para auxiliar.
    positions: dict[str, TravelPosition] = Field(default_factory=dict)
    # Testes da semana atual, por combatantId.
    checks: dict[str, TravelCheck] = Field(default_factory=dict)
    # Pool de rações e água: combatantId -> parte de cada membro.
    pool: dict[str, PoolMember] = Field(default_factory=dict)


class SupplyShare(BaseModel):
    """Quanto era preciso na semana e quanto o pool pagou."""

    need: int = 0
    fromPool: int = 0


class TravelMailOwner(BaseModel):
    """Dono dos resultados da viagem de um jogador que saiu da sessão."""

    clientId: str | None = None
    sheetId: str | None = None


class TravelMail(BaseModel):
    """Resultado entregue a um jogador: fim de semana ou devolução do pool.

    Fica na sessão até o app guardar na ficha, mesmo depois do fim da viagem.
    """

    id: str
    # receipt: depósito no pool registrado (o app para de reenviar).
    kind: Literal["week", "payout", "receipt"]
    travelId: str
    week: int | None = None
    member: bool = False
    position: TravelPosition | None = None
    passed: bool | None = None
    rations: SupplyShare = Field(default_factory=SupplyShare)
    water: SupplyShare = Field(default_factory=SupplyShare)
    petRations: SupplyShare = Field(default_factory=SupplyShare)
    petWater: SupplyShare = Field(default_factory=SupplyShare)
    # Caça de quem não está no pool: vai para a própria mochila.
    rationsGained: int = 0
    # Caça de membro: entrou no pool.
    rationsHuntedToPool: int = 0
    # Rações poupadas por este jogador (Mestre-de-Quartéis ou Cozinheiro).
    rationsSaved: int = 0
    temporaryFocus: int = 0
    dice: dict[str, list[int]] = Field(default_factory=dict)
    # Pedido de depósito a que esta devolução ou recibo responde.
    requestId: str | None = None
    # Devolução ao sair do pool.
    payoutRations: int = 0
    payoutWater: int = 0


class CombatSession(BaseModel):
    session_id: str
    turn_index: int = 0
    # Alguém já agiu ou encerrou um turno neste combate. Antes disso, o turno
    # fica sempre com a maior iniciativa, mesmo que combatentes entrem depois.
    combatStarted: bool = False
    # A ordem dos IDs define a iniciativa
    turn_order: list[str]
    # Mapa de ID -> Combatant
    combatants: dict[str, Combatant]
    logs: list[str] = []
    last_event: dict | None = None
    gmClientId: str | None = None
    combatantOwners: dict[str, str] = Field(default_factory=dict)
    travel: TravelState | None = None
    # combatantId -> resultados ainda não guardados na ficha.
    travelMail: dict[str, list[TravelMail]] = Field(default_factory=dict)
    # Pedidos de depósito já tratados: o app reenvia ao reconectar e o
    # servidor não pode contar duas vezes. Na sessão, não na viagem, para
    # valer também depois do fim da viagem.
    travelRequests: list[str] = Field(default_factory=list)
    # "combatantId:requestId" -> resposta dada ao depósito (recibo ou devolução),
    # para reenviá-la se o app pedir de novo e ela não estiver mais na caixa.
    travelRequestLog: dict[str, TravelMail] = Field(default_factory=dict)
    # Jogador removido com resultados pendentes: quem ainda pode confirmá-los.
    travelMailOwners: dict[str, TravelMailOwner] = Field(default_factory=dict)

    @classmethod
    def load_json(cls, raw: str | bytes) -> "CombatSession":
        """
        Lê o estado salvo no Redis. Snapshots de antes do `combatStarted` não
        têm o campo; para não mover o turno de um combate em andamento, a
        sessão conta como iniciada se já houver um NPC na ordem. Só com
        jogadores (antes de o mestre pôr inimigos, ou depois de um END_COMBAT
        antigo), conta como não iniciada e começa pela maior iniciativa.
        """
        data = json.loads(raw)
        if isinstance(data, dict) and "combatStarted" not in data:
            combatants = data.get("combatants") or {}
            data["combatStarted"] = any(
                (combatants.get(entry.split("::")[0]) or {}).get("type") == "npc"
                for entry in data.get("turn_order") or []
            )
        return cls.model_validate(data)
