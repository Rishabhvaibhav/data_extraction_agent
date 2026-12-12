"""Command-line interface for the Obscura browser agent."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .browser_agent import run_agent


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="agent",
        description="Run an AI browser agent powered by Obscura and output structured JSON.",
    )
    parser.add_argument(
        "task",
        nargs="?",
        help="Task instruction (e.g. 'Go to https://example.com and extract the hierarchy').",
    )
    parser.add_argument(
        "-o",
        "--output",
        type=Path,
        help="Optional path to write the JSON output file.",
    )
    parser.add_argument(
        "--provider",
        choices=["google", "openrouter", "openai", "groq"],
        help="LLM provider override (defaults to auto-detection from .env).",
    )
    parser.add_argument(
        "--model",
        help="Model name override (e.g. gemini-2.5-flash, openai/gpt-4o-mini).",
    )
    parser.add_argument(
        "--allow-private-network",
        action="store_true",
        help="Allow Obscura to access localhost / private network URLs.",
    )
    parser.add_argument(
        "--no-stealth",
        action="store_true",
        help="Disable Obscura stealth mode.",
    )
    parser.add_argument(
        "--max-steps",
        type=int,
        default=25,
        help="Maximum agent reasoning/tool steps (default: 25).",
    )
    parser.add_argument(
        "-v",
        "--verbose",
        action="store_true",
        help="Enable LangGraph debug logging.",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    task = args.task
    if not task:
        if not sys.stdin.isatty():
            task = sys.stdin.read().strip()
        else:
            task = input("Enter browser task: ").strip()

    if not task:
        parser.error("A non-empty task is required.")

    result = run_agent(
        task,
        provider=args.provider,
        model=args.model,
        allow_private_network=args.allow_private_network,
        stealth=not args.no_stealth,
        max_steps=args.max_steps,
        verbose=args.verbose,
    )

    rendered = json.dumps(result, ensure_ascii=False, indent=2)
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(rendered + "\n", encoding="utf-8")
        print(f"Saved JSON output to {args.output}", file=sys.stderr)

    print(rendered)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
