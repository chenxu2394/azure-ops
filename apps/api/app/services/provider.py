from functools import lru_cache

from app.services.azure.azure_provider import AzureResourceProvider
from app.services.azure.base import ResourceProvider
from app.services.azure.fake import FakeResourceProvider
from app.settings import get_settings


@lru_cache
def get_resource_provider() -> ResourceProvider:
    settings = get_settings()
    if settings.use_mock:
        return FakeResourceProvider()
    return AzureResourceProvider(settings)
