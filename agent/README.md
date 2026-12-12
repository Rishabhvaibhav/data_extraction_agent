# Obscura Browser Agent

Autonomous LangChain/LangGraph web agent that drives the [Obscura](https://github.com/h4ckf0r0day/obscura) headless browser (`obscura mcp`) to research websites and emit structured JSON.

When a website has a hierarchical / tree-like structure (nested headings, categories, documentation trees, legal statutes, ARIA trees, nested lists, or `<details>` sections), the agent formats records using flattened path keys:

```json
{
  "task": "...",
  "browser": "obscura",
  "structure_type": "tree",
  "source_url": "https://...",
  "max_depth": 3,
  "total_items": 2,
  "summary": "...",
  "data": [
    {
      "source_url": "https://...#sec-1",
      "level1": "Root",
      "level2": "Branch A",
      "level3": "Leaf 1",
      "content": "..."
    }
  ]
}
```

For non-tree pages, the agent automatically selects `"list"`, `"table"`, or `"entity"` as the best JSON output structure.

## Setup

The `obscura` v0.2.9 macOS ARM64 stealth binary is bundled in `agent/bin/obscura`. You can also override it via `OBSCURA_BIN=/path/to/obscura`.

Set an LLM key in `.env` (already supported: `GOOGLE_API_KEY`, `OPENROUTER_API_KEY`, `OPENAI_API_KEY`, `GROQ_API_KEY`).

## Usage

```bash
.venv/bin/python -m agent.cli "Go to https://example.com and extract the page information"
```

Save output to a file:

```bash
.venv/bin/python -m agent.cli "Extract the documentation hierarchy from https://..." -o output.json
```

Choose a specific provider/model:

```bash
.venv/bin/python -m agent.cli "Extract all sections from https://..." --provider openrouter --model openai/gpt-4o-mini
```
