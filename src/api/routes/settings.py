"""Settings API façade — mounts domain routers from ``src/api/routes/_settings/``.

All public/private symbols, Pydantic models, helper functions, and patchable
dependencies remain exported on this module so callers and tests importing or
patching ``src.api.routes.settings.<name>`` stay 100% compatible.
"""

from __future__ import annotations

import logging
import shutil as shutil

import duckdb as _duckdb  # noqa: F401
from fastapi import APIRouter

from src.api.dependencies import get_db as get_db, get_writable_db as get_writable_db
from src.api.routes._errors import (
    ApiErrorResponse as ApiErrorResponse,
    api_error_response as api_error_response,
)
from src.api.routes.settings_llm_usage import (
    LLMUsageResponse as LLMUsageResponse,
    aggregate_llm_usage as aggregate_llm_usage,
)
from src.database.connector import (
    DatabaseConnector as DatabaseConnector,
    connect_read_connection as connect_read_connection,
    is_transient_conflict as is_transient_conflict,
)
from src.identity.authority_resolver import AuthorityResolver as AuthorityResolver
from src.import_adapters.service import ImportAdapterService as ImportAdapterService
from src.services import (
    env_manager as env_manager,
    settings_manager as settings_manager,
    source_freshness as source_freshness,
    source_storage as source_storage,
)
from src.services.db_write import write_in_thread as write_in_thread
from src.services.money import fx as _fx, reporting as _reporting  # noqa: F401
from src.sources.registry import get_registry as get_registry
from src.storage.gcs import (
    prune_source_blobs as prune_source_blobs,
    upload_source_to_gcs as upload_source_to_gcs,
)
from src.storage.gcs_flush import mark_dirty as mark_dirty

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/settings", tags=["settings"])

_KEY_SENTINEL = "••••••••"
_UPLOAD_MAX_BYTES = 50 * 1024 * 1024  # 50 MB


def _history_db_path() -> str:
    """DB path for upload-history and source-health queries (``settings_manager.settings_db_path``)."""
    return settings_manager.settings_db_path()


# ---------------------------------------------------------------------------
# Source registry constants — derived from config/readers/*.yaml at import time
# ---------------------------------------------------------------------------
_registry = get_registry()
_KNOWN_SOURCE_READERS: list = _registry.key_known_list()
_READER_ALLOWED_EXTS: dict = _registry.allowed_extensions()
_VALIDATOR_MAP: dict = _registry.validator_map()
_READER_LABEL_MAP: dict = _registry.key_to_system()

_authority_resolver = AuthorityResolver()
_COAUTHORITY_SYSTEMS: frozenset = _authority_resolver.coauthority_sources()

_FORMAT_MAP: dict[str, str] = {
    "csv": "csv",
    "excel": "xlsx",
    "flex_csv": "flex_csv",
}

_ID_FIELD_MAP_READER_YAML: dict[str, str] = {
    "gold": "config/readers/gold.yaml",
    "insurance": "config/readers/insurance.yaml",
    "rsu": "config/readers/rsu.yaml",
}

# Source-file helpers live in src/services/source_storage.py; these names stay importable/patchable here.
_resolve_source_file = source_storage.resolve_source_file
_ensure_upload_history_table = source_storage.ensure_upload_history_table

# ---------------------------------------------------------------------------
# Re-exported Pydantic schemas
# ---------------------------------------------------------------------------
from src.api.routes._settings.schemas import (
    ChannelResponse as ChannelResponse,
    ChannelTestRequest as ChannelTestRequest,
    ChannelTestResponse as ChannelTestResponse,
    ChannelUpdate as ChannelUpdate,
    FetchResult as FetchResult,
    ImportAdapterApproveRequest as ImportAdapterApproveRequest,
    ImportAdapterConfigureRequest as ImportAdapterConfigureRequest,
    ImportAdapterRunRequest as ImportAdapterRunRequest,
    InvestorPhilosophy as InvestorPhilosophy,
    LastUpdateInfo as LastUpdateInfo,
    LLMSettingsResponse as LLMSettingsResponse,
    LLMSettingsUpdate as LLMSettingsUpdate,
    ProfileResponse as ProfileResponse,
    ProfileUpdate as ProfileUpdate,
    PromptBlock as PromptBlock,
    PromptPreviewRequest as PromptPreviewRequest,
    PromptPreviewResponse as PromptPreviewResponse,
    PromptResetRequest as PromptResetRequest,
    PromptsResponse as PromptsResponse,
    PromptUpdateRequest as PromptUpdateRequest,
    ReportingCurrencyUpdate as ReportingCurrencyUpdate,
    SourceConfigOut as SourceConfigOut,
    SourceConfigUpdate as SourceConfigUpdate,
    SourceEvent as SourceEvent,
    SourceEventsResponse as SourceEventsResponse,
    SourceFileEntry as SourceFileEntry,
    SourceFilesResponse as SourceFilesResponse,
    SourceHealthEntry as SourceHealthEntry,
    SourceHealthResponse as SourceHealthResponse,
    SourceRegistryResponse as SourceRegistryResponse,
    SourceRegistryUpdateRequest as SourceRegistryUpdateRequest,
    SourceTestResult as SourceTestResult,
    TestSourceRequest as TestSourceRequest,
    UploadHistoryEntry as UploadHistoryEntry,
    UploadHistoryResponse as UploadHistoryResponse,
    UploadResult as UploadResult,
)

# ---------------------------------------------------------------------------
# Re-exported helpers & route handlers from domain submodules
# ---------------------------------------------------------------------------
from src.api.routes._settings.import_adapters import (
    approve_import_adapter as approve_import_adapter,
    configure_import_adapter as configure_import_adapter,
    get_import_adapter_staged_rows as get_import_adapter_staged_rows,
    get_import_adapters as get_import_adapters,
    router as _import_adapters_router,
    stage_import_adapter as stage_import_adapter,
    upload_import_adapter_file as upload_import_adapter_file,
    validate_import_adapter as validate_import_adapter,
)
from src.api.routes._settings.llm import (
    _build_response as _build_response,
    get_llm_settings as get_llm_settings,
    get_llm_usage as get_llm_usage,
    router as _llm_router,
    test_channel as test_channel,
    update_llm_settings as update_llm_settings,
)
from src.api.routes._settings.preferences import (
    _reporting_currency_setting as _reporting_currency_setting,
    get_profile as get_profile,
    get_reporting_currency as get_reporting_currency,
    put_reporting_currency as put_reporting_currency,
    router as _preferences_router,
    update_profile as update_profile,
)
from src.api.routes._settings.prompts import (
    _build_prompts_response as _build_prompts_response,
    _load_prompt_defaults as _load_prompt_defaults,
    get_prompts as get_prompts,
    preview_prompt as preview_prompt,
    reset_prompts as reset_prompts,
    router as _prompts_router,
    update_prompts as update_prompts,
)
from src.api.routes._settings.source_diagnostics import (
    get_source_files as get_source_files,
    get_sources_health as get_sources_health,
    router as _source_diagnostics_router,
    test_all_sources as test_all_sources,
    test_source as test_source,
)
from src.api.routes._settings.source_events import (
    _history_unavailable as _history_unavailable,
    _parse_warnings as _parse_warnings,
    _read_upload_history as _read_upload_history,
    _row_to_history_entry as _row_to_history_entry,
    _row_to_source_event as _row_to_source_event,
    get_all_source_events as get_all_source_events,
    get_all_upload_history as get_all_upload_history,
    get_reader_source_events as get_reader_source_events,
    get_reader_upload_history as get_reader_upload_history,
    router as _source_events_router,
)
from src.api.routes._settings.source_helpers import (
    _build_source_system_label_map as _build_source_system_label_map,
    _data_through_all as _data_through_all,
    _get_authority as _get_authority,
    _get_last_updates_all as _get_last_updates_all,
    _get_reader_meta as _get_reader_meta,
    _stored_record_context as _stored_record_context,
    _validate_data_dir as _validate_data_dir,
    _validate_file_at_path as _validate_file_at_path,
    _validate_file_patterns as _validate_file_patterns,
    prune_source_files as prune_source_files,
)
from src.api.routes._settings.source_ingestion import (
    _upload_refused_in_web_mode as _upload_refused_in_web_mode,
    fetch_source as fetch_source,
    router as _source_ingestion_router,
    upload_source_file as upload_source_file,
)
from src.api.routes._settings.sources import (
    _build_source_registry_response as _build_source_registry_response,
    _compute_fs_unmapped_count as _compute_fs_unmapped_count,
    _compute_id_field_map_unmapped_count as _compute_id_field_map_unmapped_count,
    _compute_unmapped_count as _compute_unmapped_count,
    _compute_vocab_unmapped_count as _compute_vocab_unmapped_count,
    get_sources as get_sources,
    router as _sources_router,
    update_source_freshness as update_source_freshness,
    update_sources as update_sources,
)

for _sub in (
    _llm_router,
    _prompts_router,
    _sources_router,
    _source_diagnostics_router,
    _source_ingestion_router,
    _source_events_router,
    _import_adapters_router,
    _preferences_router,
):
    router.include_router(_sub)
