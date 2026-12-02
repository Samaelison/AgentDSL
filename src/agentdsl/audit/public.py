from datetime import datetime
from typing import Protocol

from pydantic import BaseModel, ConfigDict, Field, JsonValue


class AuditEvent(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    event_id: str
    event_type: str
    tenant_id: str
    actor_subject_id: str | None
    occurred_at: datetime
    correlation_id: str
    component: str
    transition: str | None = None
    metadata: dict[str, JsonValue] = Field(default_factory=dict)


class AuditSink(Protocol):
    def append(self, event: AuditEvent) -> None: ...
