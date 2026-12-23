from app.platforms.base import PlatformAdapter, PublishRejected
from app.platforms.mock import MockAdapter

ADAPTERS: dict[str, PlatformAdapter] = {"mock": MockAdapter()}


def get_adapter(name: str) -> PlatformAdapter:
    if name not in ADAPTERS:
        raise PublishRejected(f"No '{name}' connection is available")
    return ADAPTERS[name]
