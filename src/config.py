"""Configuration loader for Huinsight."""
from __future__ import annotations

import logging
import os
import yaml
from pathlib import Path
from typing import Any, Dict, List, Optional, Union

logger = logging.getLogger(__name__)

_PACKAGE_ROOT = Path(__file__).resolve().parents[1]


def _project_root() -> Path:
    from src.database.connector import project_root  # noqa: PLC0415

    return project_root()


def _candidate_repo_paths(path: Path) -> List[Path]:
    """Return ordered, deduplicated candidates for a relative repo path."""
    if path.is_absolute():
        return [path]
    candidates = [Path.cwd() / path, _project_root() / path, _PACKAGE_ROOT / path]
    seen: set[Path] = set()
    unique: List[Path] = []
    for cand in candidates:
        key = cand.resolve(strict=False)
        if key not in seen:
            seen.add(key)
            unique.append(cand)
    return unique


def resolve_repo_path(path: Union[str, Path]) -> Path:
    """Resolve a repo-relative path independent of process CWD.

    Absolute paths are returned unchanged. Relative paths check, in order:
    1. ``Path.cwd() / p`` (preserves ``monkeypatch.chdir(tmp_path)`` fixtures)
    2. ``project_root() / p`` (honours ``UIS_PROJECT_ROOT`` and worktree mapping)
    3. ``_PACKAGE_ROOT / p`` (package checkout fallback for DB-only isolation roots)

    Returns the first existing path, or ``project_root() / p`` if none exist.
    """
    p = Path(path)
    if p.is_absolute():
        return p
    for cand in _candidate_repo_paths(p):
        if cand.exists():
            return cand
    return _project_root() / p


def _resolve_config_file(config_file: Path) -> Path:
    """Return the config to load, falling back to its committed `.example` twin.

    The real `config/*.yaml` files hold owner-specific data (local finance
    directory, display name, asset labels) and are gitignored, so a fresh clone
    and a clean Docker image have only the `.example` templates. Production is
    unaffected: Cloud Run restores the real settings.yaml from GCS at startup
    (`src/api/main.py`), and this fallback only applies before/without that.

    For relative paths, checks the real config file across ``[cwd, project_root(),
    _PACKAGE_ROOT]`` BEFORE falling back to `.example` across the same chain so
    processes launched outside the repo root (e.g. MCP stdio) never degrade to a
    template or fail when the real config exists in the checkout.

    **In cloud mode the fallback is refused.** Before the open-source split the
    real settings.yaml was tracked and therefore baked into the image, so it was
    always present; now it is gitignored and must be restored from GCS at
    startup. If that restore fails, falling back would run production on the
    committed template — a different `finance_dir`, template prompts, and 8 of
    the owner's 18 config blocks simply absent — announced by nothing louder
    than a log line. Cloud Run keeps the previous revision serving when a new
    one refuses to start, so failing here costs a failed deploy; falling back
    costs a live instance quietly running on someone else's configuration.
    """
    candidates = _candidate_repo_paths(config_file)
    for cand in candidates:
        if cand.exists():
            return cand

    for cand in candidates:
        example = cand.with_suffix(f".example{cand.suffix}")
        if example.exists():
            if os.getenv("UIS_GCS_BUCKET"):
                raise FileNotFoundError(
                    f"Refusing to start: {config_file} is missing and this is a cloud "
                    f"deployment (UIS_GCS_BUCKET is set). The real config is restored "
                    f"from GCS at startup; falling back to {example.name} would run "
                    f"production on the committed template. Check that "
                    f"gs://{os.environ['UIS_GCS_BUCKET']}/config/{config_file.name} "
                    f"exists, or unset UIS_GCS_BUCKET to run against the template "
                    f"deliberately."
                )
            logger.info(
                "Config %s not found — using the committed template %s. "
                "Copy it to %s and edit to configure your own instance.",
                config_file, example.name, config_file.name,
            )
            return example

    example = config_file.with_suffix(f".example{config_file.suffix}")
    raise FileNotFoundError(
        f"Config file not found: {config_file} (and no template at {example})"
    )


def load_config(config_path: str = "config/settings.yaml") -> Dict[str, Any]:
    """
    Load configuration from YAML file.
    
    Args:
        config_path: Path to settings.yaml file
        
    Returns:
        Configuration dictionary
    """
    config_file = _resolve_config_file(Path(config_path))

    with open(config_file, 'r') as f:
        config = yaml.safe_load(f)

    # Cloud Run: override all source paths to uploaded files directory
    finance_dir_override = os.environ.get('UIS_FINANCE_DIR')
    if finance_dir_override and config:
        config['finance_dir'] = finance_dir_override
        # Map each reader to its own subdirectory to prevent cross-reader collision
        source_registry = config.get('source_registry', {})
        for reader_name, reader_cfg in source_registry.items():
            if isinstance(reader_cfg, dict):
                # Override data_dir regardless of current value (local paths not valid on Cloud Run)
                reader_cfg['data_dir'] = os.path.join(finance_dir_override, reader_name)

    return config


def get_subsystem_path(config: Dict[str, Any], subsystem_name: str) -> Optional[str]:
    """
    Get the filesystem path for a subsystem.
    
    Args:
        config: Loaded configuration dictionary
        subsystem_name: Name of the subsystem
        
    Returns:
        Path string or None if not found
    """
    subsystems = config.get('subsystems', {})
    subsystem = subsystems.get(subsystem_name, {})
    return subsystem.get('path')


