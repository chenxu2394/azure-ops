from typing import NoReturn

from azure.core.exceptions import HttpResponseError
from fastapi import APIRouter, Depends, HTTPException, status

from app.auth import AccessScope, require_access
from app.schemas.plans import (
    SKU_PROFILES,
    AlwaysOnRequest,
    AppServicePlanSummary,
    ScalePreview,
    ScalePreviewRequest,
    ScaleRequest,
)
from app.services.azure.base import InvalidResourceOperation, ResourceProvider
from app.services.provider import get_resource_provider

router = APIRouter(prefix="/plans", tags=["actions"])


def _raise_azure_error(error: HttpResponseError) -> NoReturn:
    response_status = getattr(error, "status_code", None)
    if response_status in {400, 403, 404, 409}:
        raise HTTPException(
            status_code=response_status,
            detail="Azure rejected the requested operation; check the plan state and AzureOps permissions.",
        ) from error
    raise HTTPException(
        status_code=status.HTTP_502_BAD_GATEWAY,
        detail="Azure did not complete the requested operation.",
    ) from error


@router.post("/{resource_group}/{plan_name}/scale/preview", response_model=ScalePreview)
def preview_scale(
    resource_group: str,
    plan_name: str,
    request: ScalePreviewRequest,
    provider: ResourceProvider = Depends(get_resource_provider),
    access: AccessScope = Depends(require_access),
) -> ScalePreview:
    access.require(resource_group)
    try:
        plan = provider.get_plan(resource_group, plan_name)
    except KeyError as error:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Plan not found") from error
    except HttpResponseError as error:
        _raise_azure_error(error)

    target_always_on_eligible = SKU_PROFILES[request.target_sku][2]
    enabled_apps = [app.name for app in plan.web_apps if app.always_on is True]
    warning = None
    if not target_always_on_eligible:
        warning = "Always On is unavailable on F1."
        if enabled_apps:
            warning += f" Disable it for {', '.join(enabled_apps)} before applying this change."

    return ScalePreview(
        resource_group=plan.resource_group,
        plan_name=plan.name,
        current_sku=plan.sku_name,
        target_sku=request.target_sku,
        will_change=plan.sku_name.upper() != request.target_sku.upper(),
        warning=warning,
    )


@router.post("/{resource_group}/{plan_name}/scale", response_model=AppServicePlanSummary)
def update_scale(
    resource_group: str,
    plan_name: str,
    request: ScaleRequest,
    provider: ResourceProvider = Depends(get_resource_provider),
    access: AccessScope = Depends(require_access),
) -> AppServicePlanSummary:
    access.require(resource_group)
    if not request.confirm:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="A confirmed scale request is required.",
        )

    try:
        current = provider.get_plan(resource_group, plan_name)
        if request.expected_current_sku and current.sku_name.upper() != request.expected_current_sku:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="The plan changed since it was loaded; refresh and try again.",
            )
        return provider.update_plan_sku(resource_group, plan_name, request.target_sku)
    except KeyError as error:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Plan not found") from error
    except InvalidResourceOperation as error:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(error)) from error
    except HttpResponseError as error:
        _raise_azure_error(error)


@router.patch(
    "/{resource_group}/{plan_name}/web-apps/{app_name}/always-on",
    response_model=AppServicePlanSummary,
)
def update_always_on(
    resource_group: str,
    plan_name: str,
    app_name: str,
    request: AlwaysOnRequest,
    provider: ResourceProvider = Depends(get_resource_provider),
    access: AccessScope = Depends(require_access),
) -> AppServicePlanSummary:
    access.require(resource_group)
    if not request.confirm:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="A confirmed Always On request is required.",
        )

    try:
        current = provider.get_plan(resource_group, plan_name)
        app = next((web_app for web_app in current.web_apps if web_app.name == app_name), None)
        if app is None:
            raise KeyError(app_name)
        if request.expected_current is not None and app.always_on != request.expected_current:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="The web app changed since it was loaded; refresh and try again.",
            )
        if request.enabled and not current.always_on_eligible:
            raise InvalidResourceOperation("Always On requires an App Service Plan tier of Basic or higher")
        return provider.update_web_app_always_on(resource_group, plan_name, app_name, request.enabled)
    except KeyError as error:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Web app not found") from error
    except InvalidResourceOperation as error:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(error)) from error
    except HttpResponseError as error:
        _raise_azure_error(error)
