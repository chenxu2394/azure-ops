from fastapi import APIRouter, Depends

from app.auth import AccessScope, require_access
from app.schemas.plans import ResourceGroupSummary
from app.services.azure.base import ResourceProvider
from app.services.provider import get_resource_provider

router = APIRouter(prefix="/resource-groups", tags=["resource-groups"])


@router.get("", response_model=list[ResourceGroupSummary])
def list_resource_groups(
    provider: ResourceProvider = Depends(get_resource_provider),
    access: AccessScope = Depends(require_access),
) -> list[ResourceGroupSummary]:
    return [group for group in provider.list_resource_groups() if access.allows(group.name)]
