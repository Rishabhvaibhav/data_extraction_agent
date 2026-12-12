"""LangChain tools wrapping Obscura browser control and structured data extraction."""

from __future__ import annotations

import json
from typing import Any

from langchain_core.tools import BaseTool, tool

from .obscura_client import ObscuraError, ObscuraMCPClient
from .schemas import ExtractionStore, StructureType, build_tree_record
from .tree_extractor import (
    TreeMode,
    build_extract_main_content_js,
    build_inspect_structure_js,
    extract_tree_records,
)


def _safe_json_loads(raw: str) -> Any:
    try:
        return json.loads(raw)
    except json.JSONDecodeError as exc:
        raise ValueError(f"Invalid JSON input: {exc}") from exc


def _normalize_and_save_tree(
    store: ExtractionStore,
    parsed: Any,
    replace: bool = False,
) -> int:
    if not isinstance(parsed, list):
        raise ValueError("For 'tree' structure_type, items must be a JSON list.")
    normalized = []
    for row in parsed:
        if not isinstance(row, dict):
            continue
        levels = []
        idx = 1
        while f"level{idx}" in row:
            levels.append(str(row[f"level{idx}"]))
            idx += 1
        if not levels and isinstance(row.get("levels"), list):
            levels = [str(x) for x in row["levels"]]
        content = str(row.get("content", row.get("contents", "")))
        src = row.get("source_url") or row.get("SourceURL")
        normalized.append(build_tree_record(levels=levels, content=content, source_url=src))
    return store.add_tree_records(normalized, replace=replace)


def create_agent_tools(
    client: ObscuraMCPClient,
    store: ExtractionStore,
) -> list[BaseTool]:
    """Build the toolset bound to an active Obscura session and ExtractionStore."""

    @tool
    def browser_navigate(url: str, wait_until: str = "load") -> str:
        """Navigate Obscura to a URL. wait_until can be 'load', 'domcontentloaded', or 'networkidle0'."""
        try:
            res = client.navigate(url=url, wait_until=wait_until)
            store.record_visit(url)
            return res
        except ObscuraError as exc:
            return f"Obscura error: {exc}"

    @tool
    def browser_snapshot(max_chars: int = 5000) -> str:
        """Get the current page URL, title, interactive element refs, and visible body text."""
        try:
            return client.snapshot(max_chars=max_chars)
        except ObscuraError as exc:
            return f"Obscura error: {exc}"

    @tool
    def browser_markdown(max_chars: int = 8000) -> str:
        """Extract the current page as structured Markdown (headings, lists, links, code)."""
        try:
            return client.markdown(max_chars=max_chars)
        except ObscuraError as exc:
            return f"Obscura error: {exc}"

    @tool
    def browser_links(internal_only: bool = True, limit: int = 100) -> str:
        """List anchor links on the current page as JSON array of {text, href}."""
        try:
            links = client.links(internal_only=internal_only, limit=limit)
            return json.dumps(links, ensure_ascii=False, indent=2)
        except ObscuraError as exc:
            return f"Obscura error: {exc}"

    @tool
    def browser_interactive_elements(limit: int = 100) -> str:
        """List clickable/typeable elements with stable ref IDs (like 'e1-1') for clicking or filling."""
        try:
            return client.interactive_elements(limit=limit)
        except ObscuraError as exc:
            return f"Obscura error: {exc}"

    @tool
    def browser_click(ref: str = "", selector: str = "") -> str:
        """Click an element by ref ID (from browser_snapshot/browser_interactive_elements) or CSS selector."""
        try:
            return client.click(ref=ref or None, selector=selector or None)
        except (ObscuraError, ValueError) as exc:
            return f"Obscura error: {exc}"

    @tool
    def browser_fill(value: str, ref: str = "", selector: str = "") -> str:
        """Set the value of an input element by ref ID or CSS selector."""
        try:
            return client.fill(value=value, ref=ref or None, selector=selector or None)
        except (ObscuraError, ValueError) as exc:
            return f"Obscura error: {exc}"

    @tool
    def browser_press_key(key: str, selector: str = "") -> str:
        """Send a keyboard key (e.g. 'Enter', 'Tab', 'Escape') to an element or the document."""
        try:
            return client.press_key(key=key, selector=selector or None)
        except ObscuraError as exc:
            return f"Obscura error: {exc}"

    @tool
    def browser_select_option(selector: str, value: str) -> str:
        """Select an option from a <select> element by CSS selector and option value/text."""
        try:
            return client.select_option(selector=selector, value=value)
        except ObscuraError as exc:
            return f"Obscura error: {exc}"

    @tool
    def browser_scroll(direction: str = "down", amount: int = 0) -> str:
        """Scroll the page: direction in 'top'|'bottom'|'up'|'down'|'left'|'right'."""
        try:
            return client.scroll(direction=direction, amount=amount or None)
        except ObscuraError as exc:
            return f"Obscura error: {exc}"

    @tool
    def browser_search(query: str, limit: int = 10) -> str:
        """Search visible page text for a substring and return matches with context."""
        try:
            return client.search(query=query, limit=limit)
        except ObscuraError as exc:
            return f"Obscura error: {exc}"

    @tool
    def browser_wait_for(selector: str = "", text: str = "", timeout: int = 15) -> str:
        """Wait for a CSS selector or visible text substring to appear on the page."""
        try:
            return client.wait_for(
                selector=selector or None,
                text=text or None,
                timeout=timeout,
            )
        except (ObscuraError, ValueError) as exc:
            return f"Obscura error: {exc}"

    @tool
    def browser_evaluate(expression: str) -> str:
        """Execute a JavaScript expression in Obscura's V8 engine and return the JSON/text result."""
        try:
            res = client.evaluate(expression)
            if isinstance(res, (dict, list)):
                return json.dumps(res, ensure_ascii=False, indent=2)
            return str(res)
        except ObscuraError as exc:
            return f"Obscura error: {exc}"

    @tool
    def browser_back() -> str:
        """Navigate back in browser history."""
        try:
            return client.back()
        except ObscuraError as exc:
            return f"Obscura error: {exc}"

    @tool
    def analyze_page_structure() -> str:
        """Profile the current DOM (headings h1..h6, ARIA trees, nested lists, details, tables, links) to choose the best extraction strategy."""
        try:
            res = client.evaluate(build_inspect_structure_js())
            return json.dumps(res, ensure_ascii=False, indent=2)
        except ObscuraError as exc:
            return f"Obscura error: {exc}"

    @tool
    def extract_tree_from_page(
        mode: TreeMode = "auto",
        root_selector: str = "",
        prefix_levels_json: str = "[]",
        include_empty: bool = False,
        save_to_store: bool = True,
    ) -> str:
        """Extract a hierarchical tree (level1..levelN + content) from the current page DOM.

        Args:
            mode: 'auto', 'headings', 'nested_list', 'aria_tree', or 'details'.
            root_selector: Optional CSS selector to scope extraction (e.g. '#content', 'aside nav').
            prefix_levels_json: Optional JSON array of parent level strings to prepend, e.g. '["Title 1"]'.
            include_empty: Whether to retain empty structural parent nodes.
            save_to_store: Save extracted records directly into the output store (recommended).
        """
        try:
            prefix = _safe_json_loads(prefix_levels_json) if prefix_levels_json else []
            if not isinstance(prefix, list):
                return "Error: prefix_levels_json must be a JSON array of strings."
            result = extract_tree_records(
                client=client,
                mode=mode,
                root_selector=root_selector or None,
                prefix_levels=[str(p) for p in prefix],
                include_empty=include_empty,
            )
            records = result["records"]
            if save_to_store and records:
                store.add_tree_records(records)
            return json.dumps(
                {
                    "mode_used": result["mode_used"],
                    "url": result["url"],
                    "extracted_count": len(records),
                    "saved_to_store": save_to_store,
                    "sample_records": records[:5],
                },
                ensure_ascii=False,
                indent=2,
            )
        except (ObscuraError, ValueError, json.JSONDecodeError) as exc:
            return f"Tree extraction error: {exc}"

    @tool
    def crawl_tree_branches(
        branches_json: str,
        content_selector: str = "",
        extract_subheadings: bool = True,
        max_pages: int = 25,
    ) -> str:
        """Visit a list of tree branch URLs and save level1..levelN + content records into the store.

        Args:
            branches_json: JSON list of objects: [{"levels": ["Level1", "Level2"], "url": "https://..."}].
            content_selector: Optional CSS selector for the main content container on each branch page.
            extract_subheadings: If true, extract nested h1..h6 sub-trees under the branch levels; otherwise save the page's text as content.
            max_pages: Safety cap on pages to crawl in one call (default 25).
        """
        try:
            branches = _safe_json_loads(branches_json)
            if not isinstance(branches, list):
                return "Error: branches_json must be a JSON list of {levels, url} objects."
        except ValueError as exc:
            return str(exc)

        added_count = 0
        errors: list[str] = []
        limit = max(1, min(int(max_pages), 100))

        for entry in branches[:limit]:
            if not isinstance(entry, dict) or "url" not in entry:
                continue
            url = str(entry["url"]).strip()
            levels = [str(x).strip() for x in entry.get("levels", []) if str(x).strip()]
            try:
                client.navigate(url, wait_until="load")
                store.record_visit(url)
                if extract_subheadings:
                    res = extract_tree_records(
                        client=client,
                        mode="headings",
                        root_selector=content_selector or None,
                        prefix_levels=levels,
                        include_empty=False,
                    )
                    if res["records"]:
                        added_count += store.add_tree_records(res["records"])
                        continue

                raw_content = client.evaluate(
                    build_extract_main_content_js(content_selector or None)
                )
                if isinstance(raw_content, str):
                    raw_content = json.loads(raw_content)
                rec = build_tree_record(
                    levels=levels or [raw_content.get("title", "Page")],
                    content=raw_content.get("content", ""),
                    source_url=raw_content.get("url") or url,
                )
                added_count += store.add_tree_records([rec])
            except Exception as exc:
                errors.append(f"{url}: {exc}")

        return json.dumps(
            {
                "crawled_branches": min(len(branches), limit),
                "records_added": added_count,
                "total_store_items": len(store.items),
                "errors": errors[:10],
            },
            ensure_ascii=False,
            indent=2,
        )

    @tool
    def save_structured_items(
        structure_type: StructureType,
        items_json: str,
        replace: bool = False,
    ) -> str:
        """Save extracted structured records into the output store.

        For tree structures, pass items with keys: source_url (optional), level1, level2, ..., levelN, content.
        For list/table/entity structures, pass JSON array of objects (or a single object for 'entity').
        """
        try:
            parsed = _safe_json_loads(items_json)
            if structure_type == "tree":
                count = _normalize_and_save_tree(store, parsed, replace=replace)
            else:
                count = store.add_items(structure_type, parsed, replace=replace)
            return f"Saved {count} record(s) under structure_type='{structure_type}'. Total items in store: {len(store.items)}."
        except (ValueError, TypeError) as exc:
            return f"Error saving items: {exc}"

    @tool
    def get_collected_preview(limit: int = 10) -> str:
        """Preview the records currently collected in the extraction store."""
        return json.dumps(
            {
                "structure_type": store.structure_type,
                "total_items": len(store.items),
                "has_entity": store.entity is not None,
                "sample": store.items[:limit] if store.items else store.entity,
            },
            ensure_ascii=False,
            indent=2,
        )

    @tool
    def finalize_output(
        structure_type: StructureType,
        summary: str,
        data_json: str = "",
    ) -> str:
        """Finalize the task and lock in the JSON output structure.

        Args:
            structure_type: Best output structure for the website/task: 'tree', 'list', 'table', or 'entity'.
            summary: Concise summary of the extracted data answering the user's task.
            data_json: Optional JSON payload if records were not already saved via extraction tools.
        """
        try:
            if data_json and data_json.strip():
                parsed = _safe_json_loads(data_json)
                if structure_type == "tree":
                    _normalize_and_save_tree(store, parsed, replace=True)
                else:
                    store.add_items(structure_type, parsed, replace=True)
            else:
                store.structure_type = structure_type

            store.summary = summary.strip()
            store.finalized = True
            return json.dumps(
                {
                    "status": "finalized",
                    "structure_type": store.structure_type,
                    "total_items": len(store.items) if store.entity is None else 1,
                },
                ensure_ascii=False,
            )
        except (ValueError, TypeError) as exc:
            return f"Error finalizing output: {exc}"

    return [
        browser_navigate,
        browser_snapshot,
        browser_markdown,
        browser_links,
        browser_interactive_elements,
        browser_click,
        browser_fill,
        browser_press_key,
        browser_select_option,
        browser_scroll,
        browser_search,
        browser_wait_for,
        browser_evaluate,
        browser_back,
        analyze_page_structure,
        extract_tree_from_page,
        crawl_tree_branches,
        save_structured_items,
        get_collected_preview,
        finalize_output,
    ]
