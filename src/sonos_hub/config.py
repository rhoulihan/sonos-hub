from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="SONOS_HUB_", env_file=".env", extra="ignore")

    port: int = 8080
    subnet: str = "192.168.1.0/24"
    db_path: str = "/data/hub.db"
    fake: bool = False
    event_port: int = 1401
    static_dir: str = "web/dist"
