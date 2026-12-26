"""In-memory bucket that enforces if_generation_match the way GCS does."""
from __future__ import annotations

from pathlib import Path


class PreconditionFailed(Exception):
    """Same class name as google.api_core's (not installed locally); gcs.py matches on the name."""


class FakeBlob:
    def __init__(self, bucket: "FakeBucket", name: str, generation: int | None = None):
        self.bucket, self.name, self.generation = bucket, name, generation

    def download_to_filename(self, path: str, if_generation_match: int | None = None) -> None:
        data, generation = self.bucket.objects[self.name]
        assert if_generation_match in (None, generation)
        Path(path).write_bytes(data)
        self.generation = generation

    def upload_from_filename(self, path: str, if_generation_match: int | None = None) -> None:
        if self.bucket.before_upload:
            self.bucket.before_upload(self.name)
        current = self.bucket.objects.get(self.name, (b"", 0))[1]
        if if_generation_match is not None and if_generation_match != current:
            raise PreconditionFailed("conditionNotMet")
        self.generation = self.bucket.put(self.name, Path(path).read_bytes())


class FakeBucket:
    def __init__(self):
        self.objects: dict[str, tuple[bytes, int]] = {}
        self.next_generation = 100
        self.before_upload = None  # callable(name): lets a test write, or fail, at that moment

    def put(self, name: str, data: bytes) -> int:
        self.next_generation += 1
        self.objects[name] = (data, self.next_generation)
        return self.next_generation

    def blob(self, name: str) -> FakeBlob:
        return FakeBlob(self, name)

    def get_blob(self, name: str) -> FakeBlob | None:
        return FakeBlob(self, name, self.objects[name][1]) if name in self.objects else None

    def list_blobs(self, prefix: str) -> list[FakeBlob]:
        return [self.get_blob(name) for name in sorted(self.objects) if name.startswith(prefix)]

    def names(self, prefix: str) -> list[str]:
        return [blob.name for blob in self.list_blobs(prefix)]


class FakeClient:
    def __init__(self, bucket: FakeBucket):
        self._bucket = bucket

    def bucket(self, name: str) -> FakeBucket:
        return self._bucket
