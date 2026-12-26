"""Pydantic request and response models for ``/settings`` endpoints."""

from __future__ import annotations

from typing import Any, List, Optional

from pydantic import BaseModel

from src.services import env_manager


# ------------------------------------------------------------------
# LLM settings models
# ------------------------------------------------------------------


class ChannelResponse(BaseModel):
    name: str
    provider: str
    enabled: bool
    api_key_env: str
    key_status: str  # "configured" | "missing"
    models: List[str]


class LLMSettingsResponse(BaseModel):
    channels: List[ChannelResponse]
    primary_model: str
    fallback_models: List[str]
    temperature: float
    max_output_tokens: int
    # "env_file" (local .env, savable here) | "secret_manager" (cloud, read-only here)
    key_source: str = env_manager.KEY_SOURCE_ENV_FILE
    keys_editable: bool = True


class ChannelUpdate(BaseModel):
    name: str
    provider: str
    enabled: bool
    api_key_env: str
    api_key_value: Optional[str] = None  # None = don't touch the key; sentinel = also skip
    models: List[str]


class LLMSettingsUpdate(BaseModel):
    channels: List[ChannelUpdate]
    primary_model: str
    fallback_models: List[str]
    temperature: float
    max_output_tokens: int


class ChannelTestRequest(BaseModel):
    provider: str
    model: str
    # Typed key to test. Empty = test the key the server is using (api_key_env).
    api_key: str = ""
    api_key_env: str = ""


class ChannelTestResponse(BaseModel):
    success: bool
    model: str
    latency_ms: Optional[int] = None
    error: Optional[str] = None


# ------------------------------------------------------------------
# Prompt models
# ------------------------------------------------------------------


class PromptBlock(BaseModel):
    text: str
    version: int
    updated_at: Optional[str]


class PromptsResponse(BaseModel):
    shared_persona: PromptBlock
    brief_instructions: PromptBlock
    review_instructions: PromptBlock
    review_questions: PromptBlock
    using_defaults: bool  # True if settings.yaml has no prompts section


class PromptUpdateRequest(BaseModel):
    shared_persona: Optional[str] = None
    brief_instructions: Optional[str] = None
    review_instructions: Optional[str] = None
    review_questions: Optional[str] = None


class PromptPreviewRequest(BaseModel):
    prompt_type: str  # "brief" | "review" | "review_questions"
    shared_persona: Optional[str] = None  # None = use current saved value
    instructions: Optional[str] = None   # None = use current saved value; "" = intentionally blank


class PromptPreviewResponse(BaseModel):
    composed_prompt: str
    current_prompt: str
    prompt_hash: str  # SHA-256 of composed_prompt


class PromptResetRequest(BaseModel):
    keys: List[str]  # e.g. ["shared_persona", "brief_instructions"]


# ------------------------------------------------------------------
# Source registry, upload, health, and events models
# ------------------------------------------------------------------


class SourceTestResult(BaseModel):
    reader: str
    file_found: bool
    file_path: Optional[str] = None
    is_valid: bool
    warnings: List[str] = []
    file_type: Optional[str] = None
    file_size_bytes: Optional[int] = None
    file_modified: Optional[str] = None  # ISO datetime


class LastUpdateInfo(BaseModel):
    origin: str  # "upload" | "fetch"
    at: str      # ISO-8601 UTC timestamp


class SourceConfigOut(BaseModel):
    key: str
    enabled: bool
    reader: str
    data_dir: Optional[str] = None
    file_patterns: dict = {}
    asset_prefixes: List[str] = []
    # Enriched at read time:
    resolved_dir: Optional[str] = None
    fallback_active: bool = False
    file_found: bool = False
    file_path: Optional[str] = None
    file_size_bytes: Optional[int] = None
    file_modified: Optional[str] = None
    resolved_files: dict[str, str] = {}
    # C5 additions:
    label: str = ""
    authority: str = "authoritative"  # "authoritative" | "co-authority" | "non-authoritative" | "historical-shadow"
    authority_note: Optional[str] = None
    format: str = "csv"  # "csv" | "xlsx" | "flex_csv"
    can_fetch: bool = False
    last_update: Optional[LastUpdateInfo] = None
    # ADR-023 / WS-A A3: cheap unmapped-column count for the mapping-management
    # amber chip. Computed ONLY for financial_summary (the only mapping-managed
    # reader in WS-A scope); None for every other reader, and None on any
    # failure (missing/unreadable file) — see _compute_fs_unmapped_count.
    unmapped_count: Optional[int] = None
    # P10 C4 + A4: real data recency and per-source freshness thresholds
    data_through: Optional[str] = None
    age_days: Optional[int] = None
    threshold_days: int = 46
    default_threshold_days: int = 46
    custom_threshold_days: Optional[int] = None
    freshness_exempt: bool = False
    stale_status: str = "unknown"
    file_stale: bool = False
    web_managed: bool = False  # kept on the web ledger (light-web-ledger.md §3.3); uploads are refused


class SourceRegistryResponse(BaseModel):
    sources: List[SourceConfigOut]
    fallback_dir: Optional[str] = None


class SourceConfigUpdate(BaseModel):
    key: str
    enabled: Optional[bool] = None
    data_dir: Optional[str] = None  # empty string = clear to null
    file_patterns: Optional[dict[str, str]] = None


class SourceRegistryUpdateRequest(BaseModel):
    sources: List[SourceConfigUpdate]


class UploadResult(BaseModel):
    reader: str
    file_path: str
    file_size_bytes: int
    is_valid: bool
    warnings: List[str] = []
    file_type: Optional[str] = None


class SourceFileEntry(BaseModel):
    filename: str
    file_path: str
    file_size_bytes: int
    file_modified: str  # ISO datetime string
    is_active: bool


class SourceFilesResponse(BaseModel):
    reader: str
    directory: str
    files: list[SourceFileEntry]
    total_count: int


class TestSourceRequest(BaseModel):
    data_dir: Optional[str] = None


class SourceHealthEntry(BaseModel):
    reader: str
    last_sync_at: Optional[str] = None
    row_count: Optional[int] = None
    net_value_cny: Optional[float] = None
    file_path: Optional[str] = None
    file_modified: Optional[str] = None
    file_size_bytes: Optional[int] = None
    file_stale: bool = False
    web_managed: bool = False  # kept on the web ledger (light-web-ledger.md §3.3); uploads are refused
    status: str = "unknown"  # "ok" | "stale" | "pending_sync" | "missing" | "never_synced" | "unknown"


class SourceHealthResponse(BaseModel):
    sources: List[SourceHealthEntry]
    last_sync_at: Optional[str] = None
    all_healthy: bool = True
    # Reporting envelope (text-outputs-currency.md T9.3): stored sync values, CNY in every view.
    reporting_currency: Optional[str] = None
    fx_rate: Optional[float] = None
    fx_as_of: Optional[str] = None
    currency_meta: Optional[dict] = None


class UploadHistoryEntry(BaseModel):
    id: int
    reader: str
    filename: str
    file_size_bytes: Optional[int]
    uploaded_at: str  # ISO datetime
    is_valid: Optional[bool]
    warnings: list[str]
    previous_filename: Optional[str]


class UploadHistoryResponse(BaseModel):
    reader: Optional[str]
    entries: list[UploadHistoryEntry]
    total_count: int


class SourceEvent(BaseModel):
    id: int
    reader: str
    origin: str  # "upload" | "fetch"
    filename: str
    file_size_bytes: Optional[int]
    occurred_at: str  # ISO-8601 UTC
    is_valid: Optional[bool]
    warnings: List[str]
    previous_filename: Optional[str]


class SourceEventsResponse(BaseModel):
    reader: Optional[str]
    events: List[SourceEvent]
    total_count: int


class FetchResult(BaseModel):
    reader: str
    file_path: str
    file_size_bytes: int
    line_count: int
    fetched_at: str  # ISO-8601 UTC
    pruned: List[str]  # filenames removed by retention (local + GCS)


# ------------------------------------------------------------------
# User profile & reporting currency models
# ------------------------------------------------------------------


class InvestorPhilosophy(BaseModel):
    """Structured investor philosophy / strategy document.

    All fields are optional — callers may supply any subset.
    - goal: High-level financial goal (e.g. "财务独立 2000万 RMB")
    - horizon: Target investment horizon (e.g. "10-20年")
    - risk_tolerance: Risk tolerance statement (e.g. "最大回撤30%")
    - core_weakness: Known behavioural weaknesses (e.g. "追涨杀跌")
    - portfolio_structure: Full strategic allocation narrative including tier
      labels, target ranges, and dynamic valve rules (free-text, no truncation).
    """

    goal: Optional[str] = None
    horizon: Optional[str] = None
    risk_tolerance: Optional[str] = None
    core_weakness: Optional[str] = None
    portfolio_structure: Optional[str] = None


class ProfileResponse(BaseModel):
    display_name: str
    avatar_url: Optional[str] = None
    philosophy: InvestorPhilosophy = InvestorPhilosophy()


class ProfileUpdate(BaseModel):
    display_name: Optional[str] = None
    avatar_url: Optional[str] = None
    philosophy: Optional[InvestorPhilosophy] = None


class ReportingCurrencyUpdate(BaseModel):
    # Any, not a Literal: every bad value gets the ERR_REPORTING_CURRENCY body (A7), not
    # FastAPI's default {"detail": [...]}.
    reporting_currency: Optional[Any] = None


# ------------------------------------------------------------------
# Import adapter request models
# ------------------------------------------------------------------


class ImportAdapterConfigureRequest(BaseModel):
    run_id: int
    column_mapping: dict[str, str]
    fx_rate: Optional[float] = None


class ImportAdapterRunRequest(BaseModel):
    run_id: int


class ImportAdapterApproveRequest(BaseModel):
    source_system: str
    asset_prefixes: list[str]
    authority_priority: int
    approved_by: Optional[str] = None
    generate_reader: bool = True
    display_name: Optional[str] = None
