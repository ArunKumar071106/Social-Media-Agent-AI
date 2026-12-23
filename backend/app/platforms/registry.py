from app.config import get_settings
from app.platforms.base import PlatformAdapter, PublishRejected
from app.platforms.linkedin import LinkedInAdapter
from app.platforms.mock import MockAdapter

ADAPTERS: dict[str, PlatformAdapter] = {"mock": MockAdapter(), "linkedin": LinkedInAdapter()}


def get_adapter(name: str) -> PlatformAdapter:
    if name not in ADAPTERS:
        raise PublishRejected(f"No '{name}' connection is available")
    if name == "linkedin" and not get_settings().linkedin_enabled:
        raise PublishRejected("LinkedIn is not set up on this server")
    return ADAPTERS[name]
