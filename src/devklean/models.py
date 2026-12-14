from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class CleanableItem:
    """A discovered directory that devklean can remove."""

    path: str
    name: str
    size: int
    display_label: str


@dataclass(frozen=True)
class DeleteFailure:
    path: str
    error: str


@dataclass(frozen=True)
class PartialDeletion:
    """Archive trashed but original directory could not be removed.

    Distinct from success (original gone) and failure (nothing trashed):
    the compressed archive genuinely exists in trash, the source is still
    on disk and must be removed manually.
    """

    path: str
    error: str
    archive_path: str
    archive_format: str = "gzip"
    original_size: int | None = None
    compressed_size: int | None = None


@dataclass(frozen=True)
class CompressedDeletion:
    """A directory removed via compress-before-trash.

    The original directory was deleted from disk; only the compressed archive
    went to the trash, so ``original_size - compressed_size`` is freed
    immediately and ``compressed_size`` stays in the trash.
    """

    path: str
    original_size: int
    compressed_size: int


@dataclass(frozen=True)
class DeleteResult:
    deleted: tuple[str, ...]
    failed: tuple[DeleteFailure, ...]
    total_size: int
    partial: tuple[PartialDeletion, ...] = ()
    # Subset of ``deleted`` that went through compress-before-trash.
    compressed: tuple[CompressedDeletion, ...] = ()

    @property
    def deleted_count(self) -> int:
        return len(self.deleted)

    @property
    def failed_count(self) -> int:
        return len(self.failed)

    @property
    def partial_count(self) -> int:
        return len(self.partial)

    @property
    def compressed_count(self) -> int:
        return len(self.compressed)
