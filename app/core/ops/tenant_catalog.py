from sqlalchemy import select
from sqlalchemy.orm import Session

from ...config import Settings
from ...models.ops_auth import OpsUserTenant
from ...models.tenant import TenantRecord


def list_tenant_options(
    session: Session, settings: Settings, *, membership_ids: tuple[str, ...] | None,
) -> list[dict[str, str]]:
    """A None membership scope is reserved for the platform administrator."""
    stmt = select(TenantRecord.id, TenantRecord.display_name)
    if membership_ids is None:
        legacy_ids = (
            set(settings.tenant_map.values())
            | set(settings.tenant_assistant_map.values())
            | set(settings.tenant_phone_number_map.values())
            | set(settings.tenant_implementation_map)
            | set(session.scalars(select(OpsUserTenant.tenant_id).distinct()))
        )
    else:
        legacy_ids = set(membership_ids)
        stmt = stmt.where(TenantRecord.id.in_(membership_ids))

    names = {tenant_id: tenant_id for tenant_id in legacy_ids if tenant_id}
    registered = {tenant_id: name.strip() or tenant_id for tenant_id, name in session.execute(stmt)}
    names.update(registered)
    # This is a display rule: the legacy ID stays valid for existing scopes.
    if "pbsaude" in registered:
        names.pop("pbasude", None)
    return [
        {"id": tenant_id, "name": name}
        for tenant_id, name in sorted(names.items(), key=lambda item: (item[1].casefold(), item[0]))
    ]
