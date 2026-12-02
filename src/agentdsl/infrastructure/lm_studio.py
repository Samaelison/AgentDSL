"""LM Studio ModelGateway adapter placeholder.

HTTP behavior is intentionally deferred until the Model Gateway contract tests
and model profile configuration are specified.
"""

from agentdsl.model_gateway import ModelGateway, StructuredGenerationRequest
from agentdsl.contracts import UntrustedModelResult


class LMStudioModelGateway(ModelGateway):
    def generate_structured(self, request: StructuredGenerationRequest) -> UntrustedModelResult:
        raise NotImplementedError("LM Studio adapter is not implemented yet")
