from contextvars import ContextVar
from uuid import UUID
_current_tenant_id: ContextVar[UUID | None] = ContextVar("supa_tenant_id", default=None)
def get_current_tenant_id() -> UUID | None: return _current_tenant_id.get()
def set_current_tenant_id(tenant_id: UUID | None): return _current_tenant_id.set(tenant_id)
def reset_current_tenant_id(token) -> None: _current_tenant_id.reset(token)
