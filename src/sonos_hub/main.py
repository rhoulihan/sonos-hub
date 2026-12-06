import uvicorn

from sonos_hub.api import create_app
from sonos_hub.config import Settings


def main() -> None:
    settings = Settings()
    # Real gateway/store are wired in once they exist (Tasks 2/3).
    app = create_app(gateway=None, store=None, settings=settings)
    uvicorn.run(app, host="0.0.0.0", port=settings.port)


if __name__ == "__main__":
    main()
