"""Autonomous browser research & structured extraction agent powered by Obscura."""

from __future__ import annotations

import json
import re
from typing import Any

from langchain.agents import create_agent
from langchain_core.language_models.chat_models import BaseChatModel

from .config import create_llm
from .obscura_client import ObscuraConfig, ObscuraMCPClient
from .schemas import ExtractionStore
from .tools import create_agent_tools

SYSTEM_PROMPT = """You are an autonomous web browsing and data extraction agent operating the Obscura headless browser.

Your goal is to complete the user's task by navigating pages, interacting with elements if needed, extracting accurate data directly from the live browser, and returning the best structured JSON output for the website and task.

Workflow:
1. Navigate to the target URL (or starting search/page) with `browser_navigate`.
2. Inspect the page using `analyze_page_structure` and `browser_snapshot` (or `browser_markdown` / `browser_links`).
3. Choose the best output structure based on the website's layout and the user's request:
   - `tree`: Use whenever the website or target section has a hierarchical / tree-like structure (e.g., nested headings h1->h2->h3..., nested categories/subcategories, sidebar TOCs, statutes/documentation/manuals, nested lists, ARIA trees, collapsible `<details>` trees).
     * Every record in `data` MUST follow the flattened path format:
       `{"source_url": "...", "level1": "...", "level2": "...", ..., "levelN": "...", "content": "..."}`
     * Prefer `extract_tree_from_page` for single-page trees, or `crawl_tree_branches` when tree nodes link to child pages.
     * You may also use `browser_evaluate` + `save_structured_items(structure_type="tree", ...)` if custom DOM parsing is needed.
   - `list` or `table`: Use for flat collections, search results, product catalogs, or tabular data where each item shares consistent fields.
   - `entity`: Use when the task asks for a single summary, answer, or structured object about one entity/page.
4. Always verify collected records with `get_collected_preview` before finishing if you used extraction tools.
5. End by calling `finalize_output(structure_type=..., summary=..., data_json=...)`.
   - If you already saved items into the store via `extract_tree_from_page`, `crawl_tree_branches`, or `save_structured_items`, pass `data_json=""` so you don't waste tokens repeating large datasets.
   - Never fabricate URLs, headings, or content not observed in Obscura."""


def _extract_message_text(content: Any) -> str:
    if isinstance(content, str):
        return content.strip()
    if isinstance(content, list):
        parts: list[str] = []
        for block in content:
            if isinstance(block, str):
                parts.append(block)
            elif isinstance(block, dict) and block.get("type") == "text":
                parts.append(str(block.get("text", "")))
        return "\n".join(p for p in parts if p).strip()
    return str(content).strip()


def _try_parse_json_from_text(text: str) -> Any | None:
    if not text:
        return None
    fenced = re.search(r"```(?:json)?\s*([\s\S]*?)```", text)
    candidate = fenced.group(1).strip() if fenced else text.strip()
    try:
        return json.loads(candidate)
    except json.JSONDecodeError:
        return None


class BrowserAgent:
    """Orchestrates LangChain tool calling over a persistent Obscura browser session."""

    def __init__(
        self,
        llm: BaseChatModel | None = None,
        obscura_config: ObscuraConfig | None = None,
        provider: str | None = None,
        model: str | None = None,
        max_steps: int = 25,
        verbose: bool = False,
    ) -> None:
        self.llm = llm or create_llm(provider=provider, model=model)
        self.obscura_config = obscura_config or ObscuraConfig()
        self.max_steps = max_steps
        self.verbose = verbose

    def run(self, task: str) -> dict[str, Any]:
        """Execute a browsing/extraction task and return a structured JSON-serializable dict."""
        store = ExtractionStore(task=task)

        with ObscuraMCPClient(self.obscura_config) as client:
            tools = create_agent_tools(client=client, store=store)
            graph = create_agent(
                model=self.llm,
                tools=tools,
                system_prompt=SYSTEM_PROMPT,
                debug=self.verbose,
            )

            result_state = graph.invoke(
                {"messages": [("user", task)]},
                config={"recursion_limit": max(15, self.max_steps * 2 + 5)},
            )

        messages = result_state.get("messages", [])
        final_text = _extract_message_text(messages[-1].content) if messages else ""

        if store.finalized or store.items or store.entity is not None:
            if not store.summary and final_text:
                store.summary = final_text
            return store.to_output_dict()

        parsed = _try_parse_json_from_text(final_text)
        if isinstance(parsed, dict):
            if "data" in parsed and "structure_type" in parsed:
                return parsed
            store.add_items("entity", parsed, replace=True)
            store.summary = "Extracted structured JSON entity."
            return store.to_output_dict()
        if isinstance(parsed, list):
            store.add_items("list", parsed, replace=True)
            store.summary = f"Extracted {len(parsed)} item(s)."
            return store.to_output_dict()

        store.add_items("entity", {"answer": final_text}, replace=True)
        store.summary = final_text
        return store.to_output_dict()


def run_agent(
    task: str,
    *,
    provider: str | None = None,
    model: str | None = None,
    allow_private_network: bool = False,
    stealth: bool = True,
    max_steps: int = 25,
    verbose: bool = False,
) -> dict[str, Any]:
    """Convenience helper to run the Obscura browser agent for a single task."""
    cfg = ObscuraConfig(
        stealth=stealth,
        allow_private_network=allow_private_network,
    )
    agent = BrowserAgent(
        obscura_config=cfg,
        provider=provider,
        model=model,
        max_steps=max_steps,
        verbose=verbose,
    )
    return agent.run(task)
