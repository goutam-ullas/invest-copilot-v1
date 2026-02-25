# app/core/config.py
import os
from dataclasses import dataclass
from dotenv import load_dotenv

load_dotenv()


@dataclass(frozen=True)
class Settings:
    # Core
    NEON_CONN_STR: str = os.getenv("NEON_CONN_STR", "")
    OPENAI_API_KEY: str = os.getenv("OPENAI_API_KEY", "")

    # Optional external data
    SEC_API_KEY: str = os.getenv("SEC_API_KEY", "")
    MARKETAUX_API_TOKEN: str = os.getenv("MARKETAUX_API_TOKEN", "")
    FINNHUB_API_KEY: str = os.getenv("FINNHUB_API_KEY", "")
    ALPHAVANTAGE_API_KEY: str = os.getenv("ALPHAVANTAGE_API_KEY", "")
    # Polygon rebranded to Massive for a period; keep both env names supported.
    POLYGON_API_KEY: str = os.getenv("POLYGON_API_KEY", os.getenv("MASSIVE_API_KEY", ""))

    # Engine defaults
    EMBED_MODEL: str = os.getenv("EMBED_MODEL", "text-embedding-3-small")
    LLM_MODEL: str = os.getenv("LLM_MODEL", "gpt-5-mini")

    # Scheduler
    ENABLE_SCHEDULER: bool = os.getenv("ENABLE_SCHEDULER", "false").lower() in {"1", "true", "yes"}
    SCHEDULE_TZ: str = os.getenv("SCHEDULE_TZ", "UTC")
    DOCS_INGESTION_ENABLED_DEFAULT: bool = os.getenv("DOCS_INGESTION_ENABLED_DEFAULT", "true").lower() in {"1", "true", "yes"}

    # Auth
    ENABLE_AUTH: bool = os.getenv("ENABLE_AUTH", "false").lower() in {"1", "true", "yes"}
    SERVICE_API_KEY: str = os.getenv("SERVICE_API_KEY", "")
    DEFAULT_USER_ID: str = os.getenv("DEFAULT_USER_ID", "default")
    REQUIRE_USER_LOGIN: bool = os.getenv(
        "REQUIRE_USER_LOGIN",
        "true" if os.getenv("SUPABASE_URL") else "false",
    ).lower() in {"1", "true", "yes"}
    ALLOW_INSECURE_USER_ID_HEADER: bool = os.getenv("ALLOW_INSECURE_USER_ID_HEADER", "false").lower() in {"1", "true", "yes"}
    SUPABASE_URL: str = os.getenv("SUPABASE_URL", "")
    SUPABASE_JWT_AUD: str = os.getenv("SUPABASE_JWT_AUD", "authenticated")
    SUPABASE_JWT_SECRET: str = os.getenv("SUPABASE_JWT_SECRET", "")
    ALLOW_INTERNAL_JOB_BYPASS: bool = os.getenv("ALLOW_INTERNAL_JOB_BYPASS", "false").lower() in {"1", "true", "yes"}
    INTERNAL_JOB_TOKEN: str = os.getenv("INTERNAL_JOB_TOKEN", "")

    # Advisor
    ADVISOR_USE_LLM: bool = os.getenv("ADVISOR_USE_LLM", "false").lower() in {"1", "true", "yes"}
    ADVISOR_MODEL: str = os.getenv("ADVISOR_MODEL", "gpt-5.1")  # pick a deployed model you have access to

    # Broker integrations
    PLAID_CLIENT_ID: str = os.getenv("PLAID_CLIENT_ID", "")
    PLAID_SECRET: str = os.getenv("PLAID_SECRET", "")
    PLAID_ENV: str = os.getenv("PLAID_ENV", "sandbox")  # "sandbox" | "production"
    PLAID_ENABLED: bool = os.getenv("PLAID_ENABLED", "false").lower() in {"1", "true", "yes"}

    SCHWAB_CLIENT_ID: str = os.getenv("SCHWAB_CLIENT_ID", "")
    SCHWAB_CLIENT_SECRET: str = os.getenv("SCHWAB_CLIENT_SECRET", "")
    SCHWAB_REDIRECT_URI: str = os.getenv("SCHWAB_REDIRECT_URI", "")
    SCHWAB_ENABLED: bool = os.getenv("SCHWAB_ENABLED", "false").lower() in {"1", "true", "yes"}

    BROKER_ENCRYPTION_KEY: str = os.getenv("BROKER_ENCRYPTION_KEY", "")

    # IBKR (note: Fly cannot reach your local TWS/Gateway unless you tunnel/VPN)
    IBKR_HOST: str = os.getenv("IBKR_HOST", "127.0.0.1")
    IBKR_PORT: int = int(os.getenv("IBKR_PORT", "7497"))
    IBKR_CLIENT_ID: int = int(os.getenv("IBKR_CLIENT_ID", "7"))
    DEFAULT_ACCOUNT_ID: str = os.getenv("DEFAULT_ACCOUNT_ID", "IBKR_MAIN")
    IBKR_ENABLED: bool = os.getenv("IBKR_ENABLED", "false").lower() in {"1", "true", "yes"}

    # News params
    NEWS_LOOKBACK_DAYS: int = int(os.getenv("NEWS_LOOKBACK_DAYS", "30"))
    NEWS_LIMIT: int = int(os.getenv("NEWS_LIMIT", "10"))

    # Doc loader size caps
    MAX_PROFILE_CHARS: int = int(os.getenv("MAX_PROFILE_CHARS", "35000"))
    MAX_FIN_CHARS: int = int(os.getenv("MAX_FIN_CHARS", "35000"))

    # Universe table config
    UNIVERSE_US_TABLE: str = os.getenv("UNIVERSE_US_TABLE", "universe_us")
    UNIVERSE_INDIA_TABLE: str = os.getenv("UNIVERSE_INDIA_TABLE", "universe_india")
    UNIVERSE_SYMBOL_COL: str = os.getenv("UNIVERSE_SYMBOL_COL", "symbol")

    def validate(self) -> None:
        if not self.NEON_CONN_STR:
            raise RuntimeError("NEON_CONN_STR not set")

        # Only require OpenAI key if you actually turned on LLM usage
        if self.ADVISOR_USE_LLM and not self.OPENAI_API_KEY:
            raise RuntimeError("OPENAI_API_KEY not set but ADVISOR_USE_LLM=true")

        if self.ENABLE_AUTH and not self.SERVICE_API_KEY:
            raise RuntimeError("ENABLE_AUTH=true but SERVICE_API_KEY not set")

        if self.REQUIRE_USER_LOGIN and not self.SUPABASE_URL:
            raise RuntimeError("REQUIRE_USER_LOGIN=true but SUPABASE_URL not set")

        if self.ALLOW_INTERNAL_JOB_BYPASS and not self.INTERNAL_JOB_TOKEN:
            raise RuntimeError("ALLOW_INTERNAL_JOB_BYPASS=true but INTERNAL_JOB_TOKEN not set")

        if self.ALLOW_INSECURE_USER_ID_HEADER and self.ENABLE_AUTH:
            raise RuntimeError(
                "ALLOW_INSECURE_USER_ID_HEADER=true and ENABLE_AUTH=true are mutually exclusive. "
                "Set ALLOW_INSECURE_USER_ID_HEADER=false in any deployment where auth is enabled."
            )

        if self.PLAID_ENABLED or self.SCHWAB_ENABLED:
            if not self.BROKER_ENCRYPTION_KEY:
                raise RuntimeError(
                    "BROKER_ENCRYPTION_KEY must be set when PLAID_ENABLED or SCHWAB_ENABLED is true. "
                    "Generate one with: python -c \"from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())\""
                )
            try:
                from cryptography.fernet import Fernet
                Fernet(self.BROKER_ENCRYPTION_KEY.encode())
            except Exception as exc:
                raise RuntimeError(f"BROKER_ENCRYPTION_KEY is not a valid Fernet key: {exc}") from exc


settings = Settings()
