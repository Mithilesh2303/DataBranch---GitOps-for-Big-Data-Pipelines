"""Wrapper over the official lakeFS Python SDK for DataBranch operations."""

from __future__ import annotations

import lakefs
from lakefs.exceptions import (
    ConflictException,
    LakeFSException,
    NotFoundException,
)

from common.config import Settings, get_settings


class LakeFSError(Exception):
    """Base error raised for lakeFS client or repository failures."""


class LakeFSMergeConflictError(LakeFSError):
    """Raised when merging a lakeFS branch encounters a conflict."""


def get_lakefs_client(settings: Settings | None = None) -> lakefs.Client:
    """Instantiate an authenticated lakeFS Client from environment settings."""
    cfg = settings or get_settings()
    if not cfg.lakefs_access_key or not cfg.lakefs_secret_key:
        raise LakeFSError("LAKEFS_ACCESS_KEY and LAKEFS_SECRET_KEY must be set.")
    return lakefs.Client(
        host=cfg.lakefs_endpoint,
        username=cfg.lakefs_access_key,
        password=cfg.lakefs_secret_key,
    )


def _get_repo(
    repo_name: str | None = None,
    client: lakefs.Client | None = None,
) -> tuple[lakefs.Repository, str]:
    cfg = get_settings()
    name = repo_name or cfg.lakefs_repo
    lfs_client = client or get_lakefs_client(cfg)
    return lakefs.repository(name, client=lfs_client), name


def ensure_repo(
    repo_name: str | None = None,
    storage_namespace: str | None = None,
    default_branch: str = "main",
    client: lakefs.Client | None = None,
) -> str:
    """Ensure the lakeFS repository exists, creating it idempotently if missing."""
    repo, name = _get_repo(repo_name=repo_name, client=client)
    namespace = storage_namespace or f"s3://lakefs-data/{name}"
    try:
        repo.create(
            storage_namespace=namespace,
            default_branch=default_branch,
            exist_ok=True,
        )
    except LakeFSException as exc:
        raise LakeFSError(f"Failed to ensure repository {name!r}: {exc}") from exc
    return repo.id


def commit(
    branch: str,
    message: str,
    metadata: dict[str, str] | None = None,
    allow_empty: bool = False,
    repo_name: str | None = None,
    client: lakefs.Client | None = None,
) -> str:
    """Commit uncommitted changes on a branch; returns the resulting commit ID."""
    repo, _ = _get_repo(repo_name=repo_name, client=client)
    br = repo.branch(branch)
    try:
        has_changes = any(True for _ in br.uncommitted(max_amount=1))
        if not has_changes and not allow_empty:
            return br.get_commit().id
        ref = br.commit(message=message, metadata=metadata)
        return ref.id
    except LakeFSException as exc:
        raise LakeFSError(f"Failed to commit branch {branch!r}: {exc}") from exc


def create_branch(
    name: str,
    source: str = "main",
    exist_ok: bool = False,
    repo_name: str | None = None,
    client: lakefs.Client | None = None,
) -> str:
    """Create a branch from source reference and return its name."""
    repo, _ = _get_repo(repo_name=repo_name, client=client)
    try:
        repo.branch(name).create(source, exist_ok=exist_ok)
        return name
    except ConflictException as exc:
        raise LakeFSMergeConflictError(f"Branch {name!r} already exists: {exc}") from exc
    except LakeFSException as exc:
        raise LakeFSError(f"Failed to create branch {name!r} from {source!r}: {exc}") from exc


def merge(
    branch: str,
    into: str = "main",
    message: str | None = None,
    repo_name: str | None = None,
    client: lakefs.Client | None = None,
) -> str:
    """Merge branch atomically into destination branch and return merge commit ID."""
    repo, _ = _get_repo(repo_name=repo_name, client=client)
    try:
        return repo.branch(branch).merge_into(
            into,
            message=message or f"Merge {branch} into {into}",
        )
    except ConflictException as exc:
        raise LakeFSMergeConflictError(
            f"Merge conflict merging {branch!r} into {into!r}: {exc}"
        ) from exc
    except LakeFSException as exc:
        raise LakeFSError(f"Failed to merge {branch!r} into {into!r}: {exc}") from exc


def delete_branch(
    name: str,
    missing_ok: bool = True,
    repo_name: str | None = None,
    client: lakefs.Client | None = None,
) -> None:
    """Delete a lakeFS branch."""
    repo, _ = _get_repo(repo_name=repo_name, client=client)
    try:
        repo.branch(name).delete()
    except NotFoundException:
        if not missing_ok:
            raise
    except LakeFSException as exc:
        raise LakeFSError(f"Failed to delete branch {name!r}: {exc}") from exc


def head_commit_id(
    ref: str = "main",
    repo_name: str | None = None,
    client: lakefs.Client | None = None,
) -> str:
    """Return the commit ID at the head of ref (branch, tag, or commit)."""
    repo, _ = _get_repo(repo_name=repo_name, client=client)
    try:
        return repo.ref(ref).get_commit().id
    except LakeFSException as exc:
        raise LakeFSError(f"Failed to fetch commit for ref {ref!r}: {exc}") from exc


def list_branches(
    prefix: str | None = None,
    repo_name: str | None = None,
    client: lakefs.Client | None = None,
) -> list[str]:
    """List branch names in the repository."""
    repo, _ = _get_repo(repo_name=repo_name, client=client)
    try:
        return [b.id for b in repo.branches(prefix=prefix)]
    except LakeFSException as exc:
        raise LakeFSError(f"Failed to list branches: {exc}") from exc
