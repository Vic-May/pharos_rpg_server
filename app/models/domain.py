from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, Field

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

    usesWeaponDamage: Optional[bool] = False
    weaponType: Optional[str] = None
    bonusDamage: Optional[str] = None
    damageType: Optional[str] = None

    isHealing: Optional[bool] = False
    healFormula: Optional[str] = None
    isBuff: Optional[bool] = False
    buffEffect: Optional[str] = None
    legendaryCost: Optional[int] = 1

    # Se quiser tipar o dicionário do saveRequest:
    saveRequest: Optional[Dict[str, Any]] = None


class Stance(BaseModel):
    id: str
    name: str
    benefit: str
    restriction: str
    maneuver: str
    recovery: Optional[str] = None
    acBonus: Optional[int] = 0
    acAttribute: Optional[AttributeName] = None


# --- SISTEMA DE CONDIÇÕES ---
ConditionName = Literal[
    "Cego", "Surdo", "Prostrado", "Confuso", "Amedrontado",
    "Intimidado", "Incapacitado", "Paralisado", "Envenenado",
    "Agarrado", "Lento", "Atordoado"
]


class ActiveCondition(BaseModel):
    id: str  # ID único da aplicação da condição
    name: ConditionName
    appliedAtTurn: int  # Turno em que foi aplicada
    durationTurns: Optional[int] = None  # None = permanente até remoção manual
    sourceId: str  # Quem aplicou
    description: str  # Efeito mecânico


class Spell(BaseModel):
    id: str
    name: str
    school: str = "Universal"
    circle: int = 1
    description: str = ""
    effect: str = ""
    cost: int = 0

    isAttack: bool = False
    damageFormula: Optional[str] = None  # Ex: "1d10"
    actionType: str = "standard"

    isHealing: bool = False
    healFormula: Optional[str] = None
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
    damageIncludesAttribute: Optional[bool] = None


class NpcPhase(BaseModel):
    name: Optional[str] = None
    image: Optional[str] = None
    maxHp: Optional[int] = Field(default=None, gt=0)
    armorClass: Optional[int] = Field(default=None, ge=0)
    stances: Optional[List[Stance]] = None
    skills: Optional[List[Skill]] = None
    weapons: Optional[Dict[str, CombatWeaponData]] = None


class CombatFeat(BaseModel):
    id: str
    name: str
    category: str
    benefit: str
    objective: Optional[str] = None
    prerequisite: Optional[str] = None
    slotLevel: Optional[int] = None
    attributeChoices: Optional[List[AttributeName]] = None
    manualBenefits: Optional[bool] = None


class Combatant(BaseModel):
    model_config = {"extra": "ignore"}

    id: str
    sheetId: Optional[str] = None
    name: str
    baseName: Optional[str] = None
    image: Optional[str] = None
    compendiumSlug: Optional[str] = None
    feats: List[CombatFeat] = Field(default_factory=list)
    factionFeat: Optional[CombatFeat] = None
    specialFeat: Optional[CombatFeat] = None
    specialization: dict[str, Any] | None = None

    initiative: int
    hp: StatsPair
    focus: StatsPair
    type: Literal["player", "npc", "pet"]
    ownerId: Optional[str] = None  # ID do player dono (para pets)

    armorClass: int
    baseArmorClass: Optional[int] = None
    speed: Optional[str] = None

    attributes: Dict[str, Attribute] = {}

    equipment: Optional[str] = None
    actions: Optional[str] = None

    weapons: Optional[dict[str, CombatWeaponData]] = None

    stances: List[Stance] = []
    skills: List[Skill] = []
    spells: List[Spell] = []

    activeStanceId: Optional[str] = None
    phases: List[NpcPhase] = Field(default_factory=list)
    currentPhaseIndex: int = Field(default=0, ge=0)

    # Condições ativas (ex: Cego, Prostrado, Confuso)
    conditions: List[ActiveCondition] = []

    turnActions: TurnActions
    deathSaves: DeathSaves = DeathSaves()

    # Livro de Regras: Exaustão (0 a 6) e categoria de carga, enviadas pela ficha.
    exhaustionLevel: int = Field(default=0, ge=0, le=6)
    encumbrance: Literal["light", "heavy", "overloaded"] = "light"
    legendaryActionsMax: int = Field(default=0, ge=0)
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
    passed: bool | None = None


class PoolMember(BaseModel):
    """Parte de um jogador no pool de mantimentos do grupo."""

    rations: float = Field(default=0, ge=0)
    water: float = Field(default=0, ge=0)
    # Consumo semanal do pet do jogador, pago pelo pool.
    petRations: int = Field(default=0, ge=0)
    petWater: int = Field(default=0, ge=0)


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
    # A ordem dos IDs define a iniciativa
    turn_order: List[str]
    # Mapa de ID -> Combatant
    combatants: Dict[str, Combatant]
    logs: List[str] = []
    last_event: Optional[dict] = None
    gmClientId: Optional[str] = None
    combatantOwners: Dict[str, str] = Field(default_factory=dict)
    travel: TravelState | None = None
    # combatantId -> resultados ainda não guardados na ficha.
    travelMail: dict[str, list[TravelMail]] = Field(default_factory=dict)
    # Pedidos de depósito já tratados: o app reenvia ao reconectar e o
    # servidor não pode contar duas vezes. Na sessão, não na viagem, para
    # valer também depois do fim da viagem.
    travelRequests: list[str] = Field(default_factory=list)
