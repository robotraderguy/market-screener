"""Environment settings.

Two kinds of value live in the environment and they behave differently:

* **Secrets and the schedule** are read from here every time and from nowhere
  else. No page can show them and no page can change them.
* **Everything else here is only a SEED.** It is copied into the run store the
  first time the app runs; after that the store is edited on the dashboard's
  pages and the store wins. Changing a seed later does nothing, on purpose.

`.env.example` says the same thing to the person filling it in.
"""

from __future__ import annotations

from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

PROJECT_ROOT = Path(__file__).resolve().parent.parent
SEED_UNIVERSE_DIR = PROJECT_ROOT / "data" / "universes"


class Settings(BaseSettings):
    """Read once at import. Anything not set falls back to the default here."""

    model_config = SettingsConfigDict(
        env_file=PROJECT_ROOT / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # --- Mail (secret; environment only). The email skill owns the sending;
    # these live here because the store must never be able to show them. ---
    smtp_host: str = "smtp.gmail.com"
    smtp_port: int = 587
    smtp_username: str = ""
    smtp_password: str = ""

    # --- Delivery over HTTPS (secret; environment only) ---
    # Set this and the morning email goes out over an HTTPS API instead of
    # SMTP. It exists because Railway services cannot open outbound SMTP
    # connections at all, while HTTPS to the same hosts works - which this app
    # already proves every morning when it fetches market data.
    resend_api_key: str = ""
    # The address the API sends FROM. The shared sender works without owning a
    # domain and only delivers to your own verified address, which is exactly
    # the shape of this build: one recipient, the owner.
    mail_from: str = "onboarding@resend.dev"

    # --- The schedule (environment only) ---
    scan_cron: str = "0 12 * * 1-5"

    # --- Seeds: copied into the store on first run, edited on the pages after ---
    email_to: str = ""
    scan_engine: str = "library"
    active_universe: str = "Market"
    shortlist_size: int = 10

    filter_relative_volume_min: float = 1.5
    filter_sma_period: int = 200
    filter_rsi_period: int = 14
    filter_rsi_min: float = 50.0
    filter_rsi_max: float = 70.0

    # --- Operational (environment only) ---
    # Where the one SQLite file lives. A path rather than a fixed name because
    # the deploy mounts a volume and points this at it.
    database_path: str = str(PROJECT_ROOT / "data" / "screener.sqlite3")

    # A restricted universe that loses more than this share of its symbols is
    # a PARTIAL run, not a clean one: a top-10 of the stocks that happened to
    # answer is not a top-10 of the universe that was asked for.
    partial_skip_threshold: float = 0.10

    # The one link in the morning email. Empty means no link rather than a
    # broken one - the deploy fills this in with the app's public address.
    dashboard_url: str = ""

    log_level: str = "INFO"


settings = Settings()
