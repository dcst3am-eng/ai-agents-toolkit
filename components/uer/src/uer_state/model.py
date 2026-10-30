"""Domain object and semantic invariants independent of storage."""

from dataclasses import dataclass
from typing import Any


class StateError(ValueError):
    pass


@dataclass(frozen=True)
class ReviewState:
    value: dict[str, Any]

    @property
    def mr(self) -> tuple[int, int]:
        return self.value["project_id"], self.value["mr_iid"]

    @property
    def snapshot_id(self) -> str:
        return self.value["snapshot_id"]

    @property
    def parent_id(self) -> str | None:
        return self.value["parent_snapshot_id"]

    @property
    def iteration(self) -> int:
        return self.value["iteration"]
