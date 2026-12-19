from functools import lru_cache
from pathlib import Path
from typing import Literal, cast
from uuid import UUID

from pydantic import AliasChoices, BaseModel, Field, SecretStr, field_validator, model_validator
from pydantic_settings import (
    BaseSettings,
    DotEnvSettingsSource,
    PydanticBaseSettingsSource,
    SettingsConfigDict,
)
from pydantic_settings.sources.utils import parse_env_vars

from app.env_file import read_env_file


def repository_env_file() -> Path | None:
    # Container images have no source checkout and use injected settings instead.
    return next(
        (
            parent / ".env"
            for parent in Path(__file__).resolve().parents
            if (parent / "pnpm-workspace.yaml").is_file()
        ),
        None,
    )


class LiteralDotEnvSource(DotEnvSettingsSource):
    def _read_env_file(self, file_path: Path):
        return parse_env_vars(
            read_env_file(file_path, self.env_file_encoding or "utf-8"),
            case_sensitive=self.case_sensitive,
            ignore_empty=self.env_ignore_empty,
            parse_none_str=self.env_parse_none_str,
        )


class PartnerAccess(BaseModel):
    object_id: UUID = Field(alias="objectId")
    resource_groups: list[str] = Field(alias="resourceGroups")

    @field_validator("resource_groups")
    @classmethod
    def validate_resource_groups(cls, groups: list[str]) -> list[str]:
        if any(not group.strip() for group in groups):
            raise ValueError("resource group names cannot be blank")
        normalized = [group.strip() for group in groups]
        if len({group.casefold() for group in normalized}) != len(normalized):
            raise ValueError("resource group names must be unique per partner")
        return normalized


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=repository_env_file(), env_file_encoding="utf-8", extra="ignore"
    )

    @classmethod
    def settings_customise_sources(
        cls,
        settings_cls: type[BaseSettings],
        init_settings: PydanticBaseSettingsSource,
        env_settings: PydanticBaseSettingsSource,
        dotenv_settings: PydanticBaseSettingsSource,
        file_secret_settings: PydanticBaseSettingsSource,
    ) -> tuple[PydanticBaseSettingsSource, ...]:
        dotenv_source = cast(DotEnvSettingsSource, dotenv_settings)
        return (
            init_settings,
            env_settings,
            LiteralDotEnvSource(
                settings_cls,
                env_file=dotenv_source.env_file,
                env_file_encoding=dotenv_source.env_file_encoding,
            ),
            file_secret_settings,
        )

    app_name: str = "AzureOps API"
    environment: str = Field(
        default="development",
        validation_alias=AliasChoices("AZUREOPS_ENVIRONMENT", "ENVIRONMENT"),
    )
    use_mock: bool = Field(
        default=True,
        validation_alias=AliasChoices("AZUREOPS_USE_MOCK", "USE_MOCK"),
    )
    management_scope: Literal["resourceGroup", "subscription"] = Field(
        default="subscription",
        validation_alias=AliasChoices("AZUREOPS_MANAGEMENT_SCOPE", "MANAGEMENT_SCOPE"),
    )
    subscription_id: str | None = Field(
        default=None,
        validation_alias=AliasChoices("AZUREOPS_SUBSCRIPTION_ID", "AZURE_SUBSCRIPTION_ID"),
    )
    resource_group: str | None = Field(
        default=None,
        validation_alias=AliasChoices("AZUREOPS_RESOURCE_GROUP", "RESOURCE_GROUP"),
    )
    plan_name: str | None = Field(
        default=None,
        validation_alias=AliasChoices("AZUREOPS_PLAN_NAME", "PLAN_NAME"),
    )
    allowed_origins: str = Field(
        default="http://localhost:5173",
        validation_alias=AliasChoices("AZUREOPS_ALLOWED_ORIGINS", "ALLOWED_ORIGINS"),
    )
    auth_tenant_id: str | None = Field(default=None, validation_alias="AZUREOPS_AUTH_TENANT_ID")
    azure_tenant_id: str | None = Field(default=None, validation_alias="AZURE_TENANT_ID")
    azure_client_id: str | None = Field(default=None, validation_alias="AZURE_CLIENT_ID")
    azure_client_secret: SecretStr | None = Field(default=None, validation_alias="AZURE_CLIENT_SECRET")
    owner_object_id: str | None = Field(default=None, validation_alias="AZUREOPS_OWNER_OBJECT_ID")
    partners: list[PartnerAccess] = Field(default_factory=list, validation_alias="AZUREOPS_PARTNERS")

    @model_validator(mode="after")
    def validate_production_access(self) -> "Settings":
        if self.environment not in {"prod", "production"}:
            return self
        for name in ("auth_tenant_id", "owner_object_id"):
            value = getattr(self, name)
            if not value:
                raise ValueError(f"{name} is required in production")
            try:
                UUID(value)
            except ValueError as error:
                raise ValueError(f"{name} must be a UUID") from error
        if "partners" not in self.model_fields_set:
            raise ValueError("AZUREOPS_PARTNERS is required in production. Use [] for owner-only access.")
        ids = [str(partner.object_id) for partner in self.partners]
        if len(set(ids)) != len(ids):
            raise ValueError("partner object IDs must be unique")
        if str(UUID(self.owner_object_id)) in ids:
            raise ValueError("owner object ID cannot also be a partner")
        return self

    @property
    def allowed_origin_list(self) -> list[str]:
        return [origin.strip() for origin in self.allowed_origins.split(",") if origin.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()
