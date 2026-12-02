from typing import Protocol

from pydantic import BaseModel, ConfigDict


class CatalogView(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    snapshot_id: str
    allowed_capabilities: tuple[str, ...]
    allowed_operations: tuple[str, ...]


class RegistryReader(Protocol):
    def catalog_for(self, tenant_id: str, subject_id: str, purpose: str) -> CatalogView: ...
