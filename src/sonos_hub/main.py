from pathlib import Path

import uvicorn

from sonos_hub.api import create_app
from sonos_hub.config import Settings
from sonos_hub.fake_gateway import FakeGateway
from sonos_hub.gateway import SonosGateway
from sonos_hub.soco_gateway import SocoGateway
from sonos_hub.store import Store


def build_gateway(settings: Settings, store: Store) -> SonosGateway:
    if settings.fake:
        return FakeGateway()
    gateway = SocoGateway(settings.event_port, store.speaker_rows)
    gateway.load(store.speakers())  # the speakers cached by the last Discover
    return gateway


def main() -> None:
    settings = Settings()
    Path(settings.db_path).parent.mkdir(parents=True, exist_ok=True)
    store = Store(settings.db_path)
    app = create_app(gateway=build_gateway(settings, store), store=store, settings=settings)
    uvicorn.run(app, host="0.0.0.0", port=settings.port)


if __name__ == "__main__":
    main()
