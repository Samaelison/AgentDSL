from typing import Protocol

from agentdsl.contracts import ExecutionIR, PlanProposal, TrustedCompilationContext


class CompilerApplication(Protocol):
    def compile(
        self, proposal: PlanProposal, context: TrustedCompilationContext
    ) -> ExecutionIR: ...

    def revise(
        self,
        parent_ir_id: str,
        proposal: PlanProposal,
        context: TrustedCompilationContext,
    ) -> ExecutionIR: ...
