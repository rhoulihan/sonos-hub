import uvicorn

from sonos_hub.api import create_app
from sonos_hub.config import Settings
from sonos_hub.fake_gateway import FakeGateway
from sonos_hub.gateway import SonosGateway


def build_gateway(settings: Settings) -> SonosGateway:
    if settings.fake:
        return FakeGateway()
    # SocoGateway(event_port=settings.event_port) lands in Task 5.
    raise NotImplementedError("real speaker gateway not implemented yet; set SONOS_HUB_FAKE=1")


def main() -> None:
    settings = Settings()
    # Store is wired in once it exists (Task 3).
    app = create_app(gateway=build_gateway(settings), store=None, settings=settings)
    uvicorn.run(app, host="0.0.0.0", port=settings.port)


if __name__ == "__main__":
    main()
