from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Optional

import typer
from rich.console import Console

from .crawler import CrawlConfig, crawl_sample_captures

app = typer.Typer(add_completion=False, no_args_is_help=True)
console = Console()


@app.callback(invoke_without_command=True)
def root(
    output: Path = typer.Option(
        Path("downloads"),
        "--output",
        "-o",
        help="Output directory for downloaded captures, grouped by protocol.",
    ),
    concurrency: int = typer.Option(8, "--concurrency", "-c", min=1, help="Max concurrent downloads."),
    retries: int = typer.Option(5, "--retries", "-r", min=0, help="Max retries per file."),
    timeout: float = typer.Option(60.0, "--timeout", "-t", min=1.0, help="HTTP timeout in seconds."),
    user_agent: str = typer.Option(
        "SampleCapturesCrawler/0.1 (+https://gitlab.com/wireshark/wireshark/-/wikis/SampleCaptures)",
        "--user-agent",
        help="Custom User-Agent header.",
    ),
    offline_html: Optional[Path] = typer.Option(
        None,
        "--offline-html",
        help="Path to a saved HTML of the SampleCaptures wiki for offline parsing.",
    ),
    dry_run: bool = typer.Option(False, "--dry-run", help="Parse and plan without downloading files."),
):
    """Crawl Wireshark SampleCaptures wiki and download all capture files by category.

    It groups files into protocol/category directories and generates README.md with notes.
    """

    config = CrawlConfig(
        output_dir=output,
        concurrency=concurrency,
        retries=retries,
        timeout=timeout,
        user_agent=user_agent,
        offline_html=offline_html,
        dry_run=dry_run,
    )

    asyncio.run(crawl_sample_captures(config))


def main() -> None:  # entrypoint
    app()


if __name__ == "__main__":
    main()


