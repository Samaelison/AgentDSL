from typing import Protocol

from pydantic import BaseModel, ConfigDict, JsonValue

from agentdsl.contracts import UntrustedModelResult


class StructuredGenerationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    system_instructions: str
    user_content: str
    response_schema: dict[str, JsonValue]
    model_profile: str


class ModelGateway(Protocol):
    def generate_structured(self, request: StructuredGenerationRequest) -> UntrustedModelResult: ...
