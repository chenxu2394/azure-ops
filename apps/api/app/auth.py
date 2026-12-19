import base64
import binascii
import json
from dataclasses import dataclass
from uuid import UUID

from fastapi import Header, HTTPException, status

from app.settings import get_settings

_OBJECT_ID_CLAIMS = ("oid", "http://schemas.microsoft.com/identity/claims/objectidentifier")
_TENANT_ID_CLAIMS = ("tid", "http://schemas.microsoft.com/identity/claims/tenantid")


@dataclass(frozen=True)
class AccessScope:
    resource_groups: frozenset[str] | None = None

    def allows(self, resource_group: str) -> bool:
        return self.resource_groups is None or resource_group.casefold() in self.resource_groups

    def require(self, resource_group: str) -> None:
        if not self.allows(resource_group):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Resource group access denied")


def _claim(encoded_principal: str, names: tuple[str, ...]) -> str | None:
    try:
        decoded = base64.b64decode(encoded_principal + "=" * (-len(encoded_principal) % 4), validate=True)
        payload = json.loads(decoded)
        claims = payload["claims"]
        if not isinstance(claims, list):
            return None
        for item in claims:
            if isinstance(item, dict) and item.get("typ") in names and isinstance(item.get("val"), str):
                return item["val"]
    except (ValueError, KeyError, TypeError, binascii.Error):
        pass
    return None


def authorize_principal(client_principal: str | None, identity_provider: str | None) -> AccessScope:
    settings = get_settings()
    if settings.environment not in {"prod", "production"}:
        return AccessScope()
    if not client_principal or identity_provider != "aad":
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Microsoft sign-in required")

    object_id = _claim(client_principal, _OBJECT_ID_CLAIMS)
    tenant_id = _claim(client_principal, _TENANT_ID_CLAIMS)
    try:
        object_id = str(UUID(object_id)) if object_id else None
        tenant_id = str(UUID(tenant_id)) if tenant_id else None
    except ValueError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid sign-in identity"
        ) from None

    if tenant_id != str(UUID(settings.auth_tenant_id)):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Tenant access denied")
    if object_id == str(UUID(settings.owner_object_id)):
        return AccessScope()
    for partner in settings.partners:
        if object_id == str(partner.object_id):
            return AccessScope(frozenset(group.casefold() for group in partner.resource_groups))
    raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="User access denied")


def require_access(
    client_principal: str | None = Header(default=None, alias="X-MS-CLIENT-PRINCIPAL"),
    identity_provider: str | None = Header(default=None, alias="X-MS-CLIENT-PRINCIPAL-IDP"),
) -> AccessScope:
    return authorize_principal(client_principal, identity_provider)
