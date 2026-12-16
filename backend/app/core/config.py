from functools import lru_cache
from pathlib import Path

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# The repository root .env is the single authoritative local environment file.
# The path is derived from this module's location (backend/app/core/config.py),
# so it resolves the same way regardless of the process working directory.
REPO_ROOT: Path = Path(__file__).resolve().parents[3]
ENV_FILE: Path = REPO_ROOT / ".env"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=ENV_FILE,
        env_file_encoding="utf-8",
        extra="ignore",
        protected_namespaces=("settings_",),
    )

    app_env: str = Field(default="local", alias="APP_ENV")
    log_level: str = Field(default="INFO", alias="LOG_LEVEL")
    api_host: str = Field(default="0.0.0.0", alias="API_HOST")
    api_port: int = Field(default=8000, alias="API_PORT")
    cors_origins: str = Field(default="http://localhost:3000,http://localhost:5173", alias="CORS_ORIGINS")

    # Database - prefer DATABASE_URL; otherwise compose from DB_* (RDS-friendly)
    database_url: str | None = Field(default=None, alias="DATABASE_URL")
    db_host: str | None = Field(default=None, alias="DB_HOST")
    db_port: int = Field(default=5432, alias="DB_PORT")
    db_name: str = Field(default="stock_predictor", alias="DB_NAME")
    db_user: str | None = Field(default=None, alias="DB_USER")
    db_password: str | None = Field(default=None, alias="DB_PASSWORD")
    db_sslmode: str = Field(default="require", alias="DB_SSLMODE")

    # AWS / S3
    aws_region: str = Field(default="ap-south-1", alias="AWS_REGION")
    s3_bucket: str = Field(default="stockmarket01", alias="S3_BUCKET")
    s3_model_prefix: str = Field(default="models/stock-predictor", alias="S3_MODEL_PREFIX")
    use_s3_model: bool = Field(default=False, alias="USE_S3_MODEL")
    model_local_path: str = Field(default="ml/artifacts/model.joblib", alias="MODEL_LOCAL_PATH")

    # Market
    default_ticker: str = Field(default="AAPL", alias="DEFAULT_TICKER")
    prediction_horizon_minutes: int = Field(default=60, alias="PREDICTION_HORIZON_MINUTES")
    candle_interval_minutes: int = Field(default=5, alias="CANDLE_INTERVAL_MINUTES")
    data_source: str = Field(default="auto", alias="DATA_SOURCE")  # auto|yfinance|yahoo_chart|upstox
    yf_timeout_seconds: int = Field(default=3, alias="YF_TIMEOUT_SECONDS")
    price_cache_ttl_seconds: int = Field(default=300, alias="PRICE_CACHE_TTL_SECONDS")

   # Upstox market-data credentials. Token validity depends on token type.
    upstox_api_key: str | None = Field(default=None, alias="UPSTOX_API_KEY")
    upstox_api_secret: str | None = Field(default=None, alias="UPSTOX_API_SECRET")
    upstox_access_token: str | None = Field(default=None, alias="UPSTOX_ACCESS_TOKEN")
    upstox_ws_enabled: bool = Field(default=True, alias="UPSTOX_WS_ENABLED")
    upstox_redirect_uri: str = Field(
        default="http://localhost:8000/callback", alias="UPSTOX_REDIRECT_URI"
    )

    @field_validator("data_source")
    @classmethod
    def _validate_data_source(cls, value: str) -> str:
        normalized = (value or "auto").strip().lower()
        allowed = {"auto", "yfinance", "yahoo_chart", "upstox"}
        if normalized not in allowed:
            raise ValueError(f"DATA_SOURCE must be one of: {', '.join(sorted(allowed))}")
        return normalized

    @field_validator("upstox_access_token")
    @classmethod
    def _normalize_upstox_token(cls, value: str | None) -> str | None:
        """Treat blank/whitespace tokens as unset (never echo the value)."""
        token = (value or "").strip()
        return token or None

    @property
    def cors_origins_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    @property
    def fallback_allowed(self) -> bool:
        env = (self.app_env or "").strip().lower()
        # Fallback is development-only per project policy.
        return env == "development"

    @property
    def resolved_database_url(self) -> str:
        if self.database_url:
            return self.database_url
        if self.db_host and self.db_user and self.db_password:
            return (
                f"postgresql+psycopg2://{self.db_user}:{self.db_password}"
                f"@{self.db_host}:{self.db_port}/{self.db_name}?sslmode={self.db_sslmode}"
            )
        # Local fallback
        return "sqlite:///./stock_predictor.db"


@lru_cache
def get_settings() -> Settings:
    return Settings()
