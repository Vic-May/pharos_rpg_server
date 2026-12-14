"""Erros que o servidor devolve ao cliente que enviou o comando."""


class ActionRejected(ValueError):
    """Ação recusada pelas regras: vai ao cliente como ACTION_REJECTED, com o motivo."""

    def __init__(self, reason: str, *, attacker_id: str | None = None, action_name: str | None = None):
        super().__init__(reason)
        self.reason = reason
        self.attacker_id = attacker_id
        self.action_name = action_name

    def payload(self, event_type: str | None) -> dict:
        return {
            "eventType": event_type,
            "attackerId": self.attacker_id,
            "actionName": self.action_name,
            "reason": self.reason,
        }
