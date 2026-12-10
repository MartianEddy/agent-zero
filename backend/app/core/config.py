import os
import re
from functools import lru_cache
from typing import Literal
from urllib.parse import urlsplit
from uuid import UUID

from pydantic import AnyHttpUrl, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    app_env: Literal["development", "test", "staging", "production"] = "development"
    auth_mode: Literal["disabled", "oidc"] = "disabled"
    database_url: str = "postgresql+psycopg://agent_zero:agent_zero_local@localhost:5433/agent_zero"
    redis_url: str = "redis://localhost:6379/0"
    object_storage_endpoint: str = "http://localhost:9000"
    object_storage_bucket: str = "agent-zero"
    object_storage_access_key: str = "agentzero"
    object_storage_secret_key: str = "local-development-only"
    object_storage_region: str = "us-east-1"
    object_storage_secure: bool = False
    log_level: str = "INFO"
    otel_exporter_otlp_endpoint: str | None = None
    openai_api_key: SecretStr | None = None
    openai_model: str = "gpt-6-luna"
    # Point the model client at another OpenAI-compatible server (for example a local Ollama
    # at http://localhost:11434/v1). Unset means the hosted OpenAI API.
    openai_base_url: str | None = None
    # Optional second model backend, used when the primary fails (unavailable, rate limited,
    # out of quota, timing out, or returning unusable output). Any OpenAI-compatible server
    # works, for example a local Ollama (http://localhost:11434/v1, model qwen3:4b) or a
    # self-trained model later. It only serves the purposes listed below, so a weaker model
    # never silently does work it is not trusted with. Unset means no fallback.
    model_fallback_model: str | None = None
    model_fallback_base_url: str | None = None
    model_fallback_api_key: SecretStr | None = None
    model_fallback_name: str = "local"
    model_fallback_purposes: str = "WHATSAPP_CONVERSATION,CLAIM_EXTRACTION"
    openai_reasoning_effort: Literal["low", "medium"] = "low"
    exa_api_key: SecretStr | None = None
    # Optional extra discovery providers. Off unless set; see ADR-012 and ADR-013.
    google_factcheck_api_key: SecretStr | None = None
    gdelt_search_enabled: bool = False
    # Institution-only aggregate view (the Media Council). Unset means the endpoint answers 503.
    insights_api_key: SecretStr | None = None
    # Election claims need an official source before they can be confirmed or contradicted.
    election_policy_enabled: bool = False
    max_media_bytes: int = 25_000_000
    max_image_pixels: int = 20_000_000
    source_reader_provider: Literal[
        "disabled",
        "jina_reader",
        "trafilatura",
        "trafilatura_then_jina",
        "trafilatura_jina_exa",
    ] = "trafilatura_jina_exa"
    jina_api_key: SecretStr | None = None
    # OCR for scanned or very large PDFs (needs the `ocr` extra). Off until enabled.
    source_pdf_ocr_enabled: bool = False
    source_pdf_ocr_max_pages: int = 6
    source_pdf_ocr_budget_seconds: float = 40.0
    # Hard cap when a PDF is streamed to a temporary file instead of memory.
    source_pdf_max_download_bytes: int = 125_000_000
    # One failed provider attempt plus its retry costs two calls, so 4 left image cases short.
    max_model_calls_per_investigation: int = 6
    # An image or video case also gets one visual review, so it may make one more call.
    media_model_call_bonus: int = 1
    # Off by default. When on, redacted prompts and outputs are stored for evaluation and
    # training. Enable only after consent and retention decisions are recorded.
    capture_stage_samples: bool = False
    max_model_calls_per_whatsapp_conversation: int = 30
    max_claims_per_investigation: int = 3
    max_search_queries: int = 5
    max_search_results_per_query: int = 5
    max_sources_per_investigation: int = 14
    max_retrieved_sources: int = 8
    # Pages read at the same time. Each read holds a page in memory; 2 fits a 512 MB worker.
    source_read_parallelism: int = 2
    # Acquisition is bounded separately from the evidence/model context budgets.
    max_retrieved_document_chars: int = 60_000
    max_matching_regions_per_claim: int = 4
    max_source_chars_per_source: int = 6_000
    max_total_evidence_chars: int = 24_000
    max_evidence_windows_per_source_per_claim: int = 2
    max_images_to_model: int = 4
    max_model_output_tokens_research: int = 700
    max_model_output_tokens_synthesis: int = 900
    max_provider_retries: int = 1
    max_retry_after_seconds: float = 5.0
    model_request_timeout_seconds: float = 45.0
    investigation_deadline_seconds: float = 120.0
    # Image and video cases also read the media and ask for a visual review, so they get more time.
    media_deadline_bonus_seconds: float = 45.0
    max_model_input_chars: int = 12_000
    clickcast_api_token: SecretStr | None = None
    clickcast_identity_key: SecretStr | None = None
    clickcast_owner_id: UUID | None = None
    whatsapp_access_token: SecretStr | None = None
    whatsapp_app_secret: SecretStr | None = None
    whatsapp_verify_token: SecretStr | None = None
    whatsapp_phone_number_id: str | None = None
    whatsapp_identity_key: SecretStr | None = None
    whatsapp_owner_id: UUID | None = None
    whatsapp_graph_api_version: str = "v25.0"
    whatsapp_related_cases_enabled: bool = False
    # Result delivery and progress (see docs/engineering/whatsapp-delivery.md). One switch each.
    # Meta allows free-form messages only inside the 24-hour window after the person's last
    # message, and expects a clear way to reach a human (set WHATSAPP_SUPPORT_URL).
    whatsapp_auto_result: bool = False
    whatsapp_result_template: str | None = None
    whatsapp_result_template_language: str = "en"
    whatsapp_result_template_languages: str = ""
    whatsapp_result_templates: str = ""
    whatsapp_auto_delivery_only: str = ""
    whatsapp_progress_enabled: bool = False
    whatsapp_progress_min_gap_seconds: float = 20.0
    whatsapp_progress_still_working_seconds: float = 75.0
    whatsapp_progress_tick_seconds: float = 10.0
    whatsapp_ack_reaction: str = ""
    whatsapp_inbound_sweep_seconds: float = 60.0
    whatsapp_inbound_stale_seconds: float = 90.0
    whatsapp_inbound_max_attempts: int = 3
    # Only changed for end-to-end tests that point at a local fake of the Graph API.
    whatsapp_graph_base_url: str = "https://graph.facebook.com"
    whatsapp_support_url: AnyHttpUrl | None = None
    # Agent Zero's own WhatsApp number, used in forwarded result cards (wa.me link).
    whatsapp_public_number: str | None = None
    # After Submit, wait this long for a fast result before sending "I'm checking".
    whatsapp_fast_result_wait_seconds: float = 20.0
    # When set, the investigations API only answers the web server (which sends this
    # secret) and scopes cases to the browser identifier it forwards.
    web_proxy_secret: SecretStr | None = None
    # Key that turns a browser identifier into a case owner. Rotating it hides
    # existing web cases from their browsers.
    web_client_identity_key: SecretStr | None = None
    whatsapp_conversation_enabled: bool = False
    # Read images and videos sent on WhatsApp (docs/engineering/media-v2-contract.md). Off: they
    # get the same "not supported" reply as before.
    whatsapp_media_enabled: bool = False
    whatsapp_media_timeout_seconds: float = 20.0
    # Hosts Meta serves media from (suffix match). The download URL must be https on one of these.
    whatsapp_media_host_suffixes: str = "fbsbx.com,fbcdn.net,whatsapp.net"
    # How long an image or video waits for its claim before it is dropped.
    whatsapp_media_pending_minutes: int = 30
    # Accounts and web login by one-time code. Off until the rollout is approved.
    accounts_enabled: bool = False
    # Most cases (including claim reviews that call the model) one person may start from the
    # website in 24 hours, and across everyone. Zero turns a limit off. The signed-in limit is
    # higher because a phone number is harder to multiply than a browser.
    daily_case_limit_anonymous: int = 10
    daily_case_limit_account: int = 30
    daily_case_limit_global: int = 500
    login_code_ttl_seconds: int = 300
    web_session_ttl_days: int = 30
    # Most phone-number code requests allowed per day, across everyone. Bounds message cost.
    login_otp_daily_cap: int = 300
    # Approved Meta "Authentication" template used to message people who have not written
    # in the last 24 hours. Unset means plain messages, which only reach open chats.
    whatsapp_login_template: str | None = None
    whatsapp_login_template_language: str = "en"
    # Cloudflare Turnstile secret. Required outside development when accounts are enabled.
    turnstile_secret_key: SecretStr | None = None
    # Who Agent Zero says built it.
    agent_zero_builder: str = "Sinaps Technology"
    # Public website, linked from the "about Agent Zero" reply when set.
    public_site_url: AnyHttpUrl | None = None

    @property
    def is_deployed(self) -> bool:
        """True when running on a hosted service, whatever APP_ENV says.

        Render sets RENDER=true. The blueprint runs with APP_ENV=development because real
        authentication is not built yet, so APP_ENV alone cannot tell a laptop from a
        public service.
        """
        return os.environ.get("RENDER", "").lower() == "true" or self.app_env in {
            "staging",
            "production",
        }

    @model_validator(mode="after")
    def refuse_to_run_open_when_deployed(self) -> "Settings":
        """Fail closed: a deployed API must only answer the web server.

        Without WEB_PROXY_SECRET the API accepts anyone and gives every caller the same
        shared development owner. That is fine on a laptop and never acceptable deployed.
        """
        if self.is_deployed and not self.web_proxy_secret:
            raise ValueError(
                "WEB_PROXY_SECRET is required when the service is deployed: without it the "
                "API would answer anyone and share one owner between all callers"
            )
        return self

    @model_validator(mode="after")
    def require_auth_outside_development(self) -> "Settings":
        if self.app_env in {"staging", "production"} and self.auth_mode == "disabled":
            raise ValueError("AUTH_MODE=oidc is required outside local development/test")
        if self.app_env in {"staging", "production"} and not self.object_storage_secure:
            raise ValueError(
                "OBJECT_STORAGE_SECURE=true is required outside local development/test"
            )
        if self.app_env in {"staging", "production"}:
            raise ValueError(
                "Production deployment is blocked until the authentication adapter is implemented"
            )
        if self.clickcast_api_token:
            api_token = self.clickcast_api_token.get_secret_value()
            identity_key = (
                self.clickcast_identity_key.get_secret_value()
                if self.clickcast_identity_key
                else ""
            )
            if len(api_token) < 32 or not api_token.isalnum():
                raise ValueError(
                    "CLICKCAST_API_TOKEN must be at least 32 alphanumeric characters"
                )
            if len(identity_key) < 32:
                raise ValueError(
                    "CLICKCAST_IDENTITY_KEY must be at least 32 characters when intake is enabled"
                )
        whatsapp_values = (
            self.whatsapp_access_token,
            self.whatsapp_app_secret,
            self.whatsapp_verify_token,
            self.whatsapp_phone_number_id,
            self.whatsapp_identity_key,
        )
        if any(whatsapp_values):
            if not all(whatsapp_values):
                raise ValueError(
                    "WhatsApp Cloud API requires access token, app secret, verify token, "
                    "phone number ID, and identity key"
                )
            required_secrets = (
                self.whatsapp_access_token,
                self.whatsapp_app_secret,
                self.whatsapp_verify_token,
                self.whatsapp_identity_key,
            )
            if any(not value.get_secret_value().strip() for value in required_secrets):
                raise ValueError("WhatsApp Cloud API secret settings must not be empty")
            phone_number_id = self.whatsapp_phone_number_id
            if not phone_number_id.isascii() or not phone_number_id.isdigit():
                raise ValueError("WHATSAPP_PHONE_NUMBER_ID must contain only digits")
            if len(self.whatsapp_identity_key.get_secret_value()) < 32:
                raise ValueError("WHATSAPP_IDENTITY_KEY must be at least 32 characters")
        graph = urlsplit(self.whatsapp_graph_base_url)
        local_http = graph.scheme == "http" and graph.hostname in {"127.0.0.1", "localhost"}
        if (
            graph.scheme not in {"https", "http"}
            or (graph.scheme == "http" and not local_http)
            or (local_http and self.app_env not in {"development", "test"})
            or graph.username
            or graph.password
            or graph.path not in {"", "/"}
        ):
            raise ValueError(
                "WHATSAPP_GRAPH_BASE_URL must be an https origin (plain http only on localhost "
                "in development or test)"
            )
        if not re.fullmatch(r"v[0-9]+\.[0-9]+", self.whatsapp_graph_api_version):
            raise ValueError("WHATSAPP_GRAPH_API_VERSION must look like v25.0")
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()
