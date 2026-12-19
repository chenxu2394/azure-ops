from azure.core.exceptions import ResourceNotFoundError
from fastapi import APIRouter, Depends, HTTPException, status

from app.auth import AccessScope, require_access
from app.schemas.plans import AppServicePlanSummary
from app.services.azure.base import ResourceProvider
from app.services.provider import get_resource_provider

router = APIRouter(prefix="/plans", tags=["plans"])


@router.get("", response_model=list[AppServicePlanSummary])
def list_plans(
    provider: ResourceProvider = Depends(get_resource_provider),
    access: AccessScope = Depends(require_access),
) -> list[AppServicePlanSummary]:
    return [plan for plan in provider.list_plans() if access.allows(plan.resource_group)]


@router.get("/{resource_group}/{plan_name}", response_model=AppServicePlanSummary)
def get_plan(
    resource_group: str,
    plan_name: str,
    provider: ResourceProvider = Depends(get_resource_provider),
    access: AccessScope = Depends(require_access),
) -> AppServicePlanSummary:
    access.require(resource_group)
    try:
        return provider.get_plan(resource_group, plan_name)
    except (KeyError, ResourceNotFoundError) as error:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Plan not found") from error
