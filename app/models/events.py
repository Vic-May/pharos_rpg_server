from typing import Annotated, Any, Literal

from pydantic import BaseModel, Field, field_validator, model_validator

# Uma lista só de condições: a do modelo da sessão.
from app.models.domain import AttributeName, ConditionName, SaveTiming

ActionCostType = Literal["standard", "bonus", "reaction", "legendary", "free", "none"]


class RemoveCombatantPayload(BaseModel):
    combatantId: str


class ActionTarget(BaseModel):
    """Dano/cura individual por alvo em ataques multi-target."""

    targetId: str
    damageAmount: int = 0
    healingAmount: int = 0


# --- SISTEMA DE CONDIÇÕES ---


class ConditionPayload(BaseModel):
    """Condição a ser aplicada em um alvo durante uma ação."""

    targetId: str
    conditionName: ConditionName
    durationTurns: int | None = None  # None = permanente
    description: str
    # Salvaguarda para sair (ex.: Raízes Constritoras repete no início do turno).
    saveAttribute: AttributeName | None = None
    saveDC: int | None = Field(default=None, ge=1, le=40)
    saveTiming: SaveTiming = "start"


class ApplyConditionPayload(BaseModel):
    """GM aplica manualmente uma condição."""

    combatantId: str
    conditionName: ConditionName
    durationTurns: int | None = None
    description: str
    # Quem causou a condição (ex.: a Brecha vale para os aliados dele).
    sourceId: str | None = Field(default=None, max_length=128)
    # Salvaguarda para sair da condição no início ou no fim do próprio turno.
    saveAttribute: AttributeName | None = None
    saveDC: int | None = Field(default=None, ge=1, le=40)
    saveTiming: SaveTiming = "start"


class ConditionSavePayload(BaseModel):
    """Salvaguarda no fim do turno para sair de uma condição."""

    combatantId: str
    conditionId: str
    # Sem d20 só quando as condições da sessão determinam falha automática.
    roll: int | None = Field(default=None, ge=1, le=20)


class RemoveConditionPayload(BaseModel):
    """GM ou sistema remove uma condição pelo ID."""

    combatantId: str
    conditionId: str


class ResolveActionPayload(BaseModel):
    attackerId: str
    targetId: str | None = None

    # Multi-target: lista opcional de alvos individuais
    targets: list[ActionTarget] | None = None

    actionName: str

    # CUSTOS
    costType: ActionCostType = "standard"
    focusCost: int = 0  # 0 para ataques básicos, >0 para skills
    legendaryCost: int = 1

    # EFEITOS single-target (Calculados no frontend)
    damageAmount: int = 0
    healingAmount: int = 0

    # CONDIÇÕES a aplicar nos alvos
    appliedConditions: list[ConditionPayload] | None = None

    # Jogada de ataque (o Desequilibrado do atacante sai depois dela).
    isAttack: bool = False


# --- SISTEMA DE SALVAGUARDA (SAVING THROWS) ---


class RequestSavingThrowPayload(BaseModel):
    attackerId: str
    attackerName: str | None = None
    actionName: str = "Ataque em Área"
    attribute: str | None = None
    saveAttribute: str | None = None
    saveDC: int
    baseDamage: int = 0
    halfOnSave: bool = True
    effectDescription: str | None = None
    conditionOnFail: ConditionName | None = None
    targetIds: list[str]
    costType: ActionCostType = "none"
    focusCost: int = 0
    legendaryCost: int = 1
    requestId: str | None = None
    attackId: str | None = None

    @model_validator(mode="before")
    @classmethod
    def normalize_aliases(cls, data: Any) -> Any:
        if isinstance(data, dict):
            data = dict(data)
            attr = data.get("attribute") or data.get("saveAttribute") or "Destreza"
            data["attribute"] = attr
            data["saveAttribute"] = attr

            req_id = data.get("requestId") or data.get("attackId")
            if req_id:
                data["requestId"] = req_id
                data["attackId"] = req_id
        return data


class SubmitSavingThrowPayload(BaseModel):
    combatantId: str | None = None
    targetId: str | None = None
    combatantName: str | None = None
    targetName: str | None = None
    rollValue: int | None = None
    roll: int | None = None
    requestId: str | None = None
    attackId: str | None = None
    attribute: str | None = None
    saveAttribute: str | None = None
    saveDC: int | None = None
    baseDamage: int | None = 0
    halfOnSave: bool | None = True
    applyDamage: bool | None = False
    passed: bool | None = None
    damageAmount: int | None = None
    total: int | None = None

    @model_validator(mode="before")
    @classmethod
    def normalize_aliases(cls, data: Any) -> Any:
        if isinstance(data, dict):
            data = dict(data)
            cid = data.get("combatantId") or data.get("targetId")
            if cid:
                data["combatantId"] = cid
                data["targetId"] = cid

            r_val = (
                data.get("rollValue")
                if data.get("rollValue") is not None
                else data.get("roll")
            )
            if r_val is not None:
                data["rollValue"] = r_val
                data["roll"] = r_val

            req_id = data.get("requestId") or data.get("attackId")
            if req_id:
                data["requestId"] = req_id
                data["attackId"] = req_id

            attr = data.get("attribute") or data.get("saveAttribute")
            if attr:
                data["attribute"] = attr
                data["saveAttribute"] = attr

            name = data.get("combatantName") or data.get("targetName")
            if name:
                data["combatantName"] = name
                data["targetName"] = name
        return data


class StatsPairPayload(BaseModel):
    current: int = Field(ge=0)
    max: int = Field(ge=0)


class GMUpdateCombatantPayload(BaseModel):
    """Mestre muda vida, foco ou iniciativa de um combatente.

    Qualquer outro campo é recusado: antes, tudo que não era vida virava foco.
    """

    combatantId: str
    field: Literal["hp_current", "current_focus", "initiative"]
    value: int


class SetInitiativePayload(BaseModel):
    """Jogador rolou (ou digitou) a iniciativa do próximo combate."""

    combatantId: str
    initiative: int = Field(ge=-10, le=99)


class UpdateBurdenPayload(BaseModel):
    """Exaustão e carga da ficha mudaram durante o combate."""

    combatantId: str
    exhaustionLevel: int = Field(ge=0, le=6)
    encumbrance: Literal["light", "heavy", "overloaded"]
    hp: StatsPairPayload
    focus: StatsPairPayload
    speed: str | None = None


class SetTravelPositionPayload(BaseModel):
    """Jogador escolhe (ou deixa) sua Posição de Viagem."""

    combatantId: str
    position: Literal["navigator", "hunter", "scout", "quartermaster", "cook"] | None = None


class AdvanceTravelWeekPayload(BaseModel):
    """Mestre encerra a semana atual; o número esperado evita cliques repetidos."""

    expectedWeek: int = Field(ge=1)
    # Encerrar com posição obrigatória vazia pede a permissão explícita do Mestre.
    allowEmpty: bool = False


# Um dado de d20 e um dado de efeito (d4 ou d6): só valores possíveis.
D20 = Annotated[int, Field(ge=1, le=20)]
EffectDie = Annotated[int, Field(ge=1, le=6)]


def _clean_label(value: str) -> str:
    """Nome do teste numa linha só: sem quebras nem caracteres de controle."""
    cleaned = " ".join("".join(ch if ch.isprintable() else " " for ch in value).split())
    return cleaned or "Teste"


class GmTravelCheckPayload(BaseModel):
    """Mestre registra o teste de um NPC numa posição: o total e, se quiser, os dados do efeito."""

    combatantId: str
    label: str = Field(default="Teste", max_length=40)
    total: int = Field(ge=-20, le=60)
    tableDice: list[EffectDie] = Field(default_factory=list, max_length=2)
    cookChoice: Literal["focus", "rations"] | None = None

    _label = field_validator("label")(classmethod(lambda cls, v: _clean_label(v)))


MAIL_ACK_LIMIT = 50


class TravelCheckPayload(BaseModel):
    """Resultado do teste da posição rolado no app."""

    combatantId: str
    label: str = Field(max_length=40)
    total: int = Field(ge=-20, le=60)
    rolls: list[D20] = Field(default_factory=list, max_length=2)
    bonus: int = Field(default=0, ge=-20, le=40)
    # Partes do bônus, para o histórico mostrar a conta (apps antigos não mandam).
    attribute: AttributeName | None = None
    attributeBonus: int | None = Field(default=None, ge=-10, le=20)
    skillBonus: int | None = Field(default=None, ge=0, le=20)
    # d20 tirado na mesa e digitado pelo jogador.
    tableRoll: bool = False
    disadvantage: bool = False
    autoFail: bool = False
    dexterity: int = Field(default=0, ge=-10, le=20)
    cookChoice: Literal["focus", "rations"] | None = None
    # Dados da mesa para o efeito da posição (ver TravelCheck.tableDice).
    tableDice: list[EffectDie] = Field(default_factory=list, max_length=2)

    _label = field_validator("label")(classmethod(lambda cls, v: _clean_label(v)))


class TravelVerdictPayload(BaseModel):
    """O Mestre diz se o teste da posição passou."""

    combatantId: str
    passed: bool


class TravelPoolJoinPayload(BaseModel):
    """Entrar no pool ou depositar mais; também atualiza o consumo do pet."""

    combatantId: str
    rations: int = Field(default=0, ge=0, le=999)
    water: int = Field(default=0, ge=0, le=999)
    petRations: int = Field(default=0, ge=0, le=99)
    petWater: int = Field(default=0, ge=0, le=99)
    # Água da semana do jogador (0 com Aquam); ausente: mantém a anterior.
    waterNeed: int | None = Field(default=None, ge=0, le=99)
    # Viagem em que o depósito foi feito: noutra viagem, ele volta para a mochila.
    travelId: str | None = Field(default=None, max_length=64)
    # Identifica o depósito para o app poder reenviar sem contar duas vezes.
    requestId: str | None = Field(default=None, max_length=64)


class TravelPoolLeavePayload(BaseModel):
    """Sair do pool levando a parte que ainda não foi consumida."""

    combatantId: str


class TravelMailAckPayload(BaseModel):
    """O app guardou estes resultados na ficha; o servidor pode apagá-los."""

    combatantId: str
    ids: list[str] = Field(max_length=MAIL_ACK_LIMIT)
