"""Output schemas and normalization helpers for extracted web data."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal

StructureType = Literal["tree", "list", "table", "entity"]


def build_tree_record(
    levels: list[str],
    content: str,
    source_url: str | None = None,
) -> dict[str, Any]:
    """Build a flattened tree record with ordered level1..levelN keys and content."""
    clean_levels = [str(lvl).strip() for lvl in levels if str(lvl).strip()]
    if not clean_levels:
        clean_levels = ["Root"]

    record: dict[str, Any] = {}
    if source_url:
        record["source_url"] = source_url
    for idx, label in enumerate(clean_levels, start=1):
        record[f"level{idx}"] = label
    record["content"] = content.strip() if isinstance(content, str) else str(content)
    return record


def max_tree_depth(records: list[dict[str, Any]]) -> int:
    """Compute the deepest levelN key across a list of tree records."""
    deepest = 0
    for rec in records:
        if not isinstance(rec, dict):
            continue
        for key in rec:
            if key.startswith("level") and key[5:].isdigit():
                deepest = max(deepest, int(key[5:]))
    return deepest


@dataclass
class ExtractionStore:
    """Mutable per-run store that holds extracted records outside the LLM context window."""

    task: str
    structure_type: StructureType | None = None
    source_url: str | None = None
    items: list[dict[str, Any]] = field(default_factory=list)
    entity: dict[str, Any] | None = None
    summary: str | None = None
    finalized: bool = False
    visited_urls: list[str] = field(default_factory=list)

    def record_visit(self, url: str) -> None:
        if url and (not self.visited_urls or self.visited_urls[-1] != url):
            self.visited_urls.append(url)
        if not self.source_url and url:
            self.source_url = url

    def add_tree_records(self, records: list[dict[str, Any]], replace: bool = False) -> int:
        if replace:
            self.items = []
        self.structure_type = "tree"
        self.items.extend(records)
        return len(records)

    def add_items(
        self,
        structure_type: StructureType,
        data: list[dict[str, Any]] | dict[str, Any],
        replace: bool = False,
    ) -> int:
        self.structure_type = structure_type
        if structure_type == "entity" and isinstance(data, dict):
            self.entity = data
            return 1
        rows = data if isinstance(data, list) else [data]
        if replace:
            self.items = []
        self.items.extend(rows)
        return len(rows)

    def to_output_dict(self) -> dict[str, Any]:
        """Serialize the collected results into the final JSON output structure."""
        st: StructureType = self.structure_type or ("entity" if self.entity is not None else "list")
        primary_url = self.source_url or (self.visited_urls[0] if self.visited_urls else None)

        payload: dict[str, Any] = {
            "task": self.task,
            "browser": "obscura",
            "structure_type": st,
            "source_url": primary_url,
            "visited_urls": list(dict.fromkeys(self.visited_urls)),
        }

        if st == "tree":
            payload["max_depth"] = max_tree_depth(self.items)
            payload["total_items"] = len(self.items)
            payload["summary"] = self.summary or f"Extracted {len(self.items)} hierarchical node(s)."
            payload["data"] = self.items
        elif st == "entity":
            data_obj = self.entity if self.entity is not None else (self.items[0] if self.items else {})
            payload["total_items"] = 1 if data_obj else 0
            payload["summary"] = self.summary or "Extracted structured entity."
            payload["data"] = data_obj
        else:
            payload["total_items"] = len(self.items)
            payload["summary"] = self.summary or f"Extracted {len(self.items)} item(s)."
            payload["data"] = self.items

        return payload
