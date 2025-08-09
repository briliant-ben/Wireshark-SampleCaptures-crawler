from __future__ import annotations

import asyncio
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, Optional

import httpx
from bs4 import BeautifulSoup
from rich.console import Console
from rich.progress import Progress, SpinnerColumn, TextColumn, BarColumn, TimeElapsedColumn
from tenacity import retry, stop_after_attempt, wait_exponential, retry_if_exception_type

console = Console()


SAMPLE_CAPTURES_URL = (
    "https://gitlab.com/wireshark/wireshark/-/wikis/SampleCaptures"
)


SUPPORTED_EXT_REGEX = re.compile(
    r"\.(?:pcapng|pcap|cap)(?:\.(?:gz|xz|bz2))?$",
    flags=re.IGNORECASE,
)


@dataclass
class CrawlConfig:
    output_dir: Path
    concurrency: int = 8
    retries: int = 5
    timeout: float = 60.0
    user_agent: str = "SampleCapturesCrawler/0.1"
    offline_html: Optional[Path] = None
    dry_run: bool = False


@dataclass
class CaptureItem:
    category: str
    url: str
    filename: str
    description: str
    # Optional nested subcategories (e.g., under "Specific Protocols and Protocol Families": AirTunes, TCP, UDP)
    subcategories: tuple[str, ...] = tuple()


async def crawl_sample_captures(config: CrawlConfig) -> None:
    config.output_dir.mkdir(parents=True, exist_ok=True)

    if config.offline_html:
        html = config.offline_html.read_text(encoding="utf-8", errors="ignore")
    else:
        html = await _fetch_html(SAMPLE_CAPTURES_URL, config)

    items = _parse_html_for_items(html)
    if not items:
        console.print("[yellow]No capture links found.[/yellow]")
        return

    # Group by full path parts: [category] + subcategories
    group_to_items: dict[tuple[str, ...], list[CaptureItem]] = {}
    for item in items:
        parts = (item.category, *item.subcategories)
        group_to_items.setdefault(parts, []).append(item)

    # Write READMEs and prepare directories
    for parts, cat_items in group_to_items.items():
        group_dir = config.output_dir
        for p in parts:
            group_dir = group_dir / _slugify(p)
        group_dir.mkdir(parents=True, exist_ok=True)
        # Only create README if at least one item has description
        if any(i.description for i in cat_items):
            readme_path = group_dir / "README.md"
            readme_content = _generate_readme(_join_title(parts), cat_items)
            readme_path.write_text(readme_content, encoding="utf-8")

    if config.dry_run:
        console.print(f"[green]Planned {sum(len(v) for v in group_to_items.values())} files across {len(group_to_items)} groups (dry-run).[/green]")
        return

    # Download concurrently
    semaphore = asyncio.Semaphore(config.concurrency)

    async with httpx.AsyncClient(timeout=config.timeout, headers={"User-Agent": config.user_agent}) as client:
        tasks: list[asyncio.Task] = []
        progress = Progress(
            SpinnerColumn(),
            TextColumn("{task.description}"),
            BarColumn(),
            TextColumn("{task.completed}/{task.total}"),
            TimeElapsedColumn(),
            transient=True,
        )
        with progress:
            for parts, cat_items in group_to_items.items():
                group_dir = config.output_dir
                for p in parts:
                    group_dir = group_dir / _slugify(p)
                for item in cat_items:
                    dest_path = group_dir / item.filename
                    task = asyncio.create_task(
                        _download_with_retries(client, item.url, dest_path, semaphore, config)
                    )
                    tasks.append(task)
            if tasks:
                results = await asyncio.gather(*tasks, return_exceptions=True)
                failures = 0
                for res in results:
                    if isinstance(res, Exception):
                        failures += 1
                if failures:
                    console.print(f"[yellow]{failures} files failed to download (skipped).[/yellow]")

    console.print("[green]Downloads completed (with possible skips).[/green]")


def _parse_html_for_items(html: str) -> list[CaptureItem]:
    soup = BeautifulSoup(html, "lxml")

    # Build a map of anchor tags to their descriptions and nearest preceding h2 heading as category
    items: list[CaptureItem] = []
    last_category = "Uncategorized"
    last_h3: Optional[str] = None
    last_h4: Optional[str] = None

    # Identify content area
    content_root = soup

    # Iterate through tags in order, track latest H2/H3/H4 as category/subcategories
    for el in content_root.find_all(["h2", "h3", "h4", "a", "p", "li"], recursive=True):
        if el.name == "h2":
            heading_text = el.get_text(strip=True)
            if heading_text and heading_text.lower() not in {"comments", "pages"}:
                last_category = heading_text
                last_h3 = None
                last_h4 = None
        elif el.name == "h3":
            heading_text = el.get_text(strip=True)
            if heading_text:
                last_h3 = heading_text
                last_h4 = None
        elif el.name == "h4":
            heading_text = el.get_text(strip=True)
            if heading_text:
                last_h4 = heading_text
        elif el.name in {"a", "p", "li"}:
            # Within paragraphs or list items, find links to capture files
            anchors: Iterable = el.find_all("a", href=True) if el.name != "a" else [el]
            for a in anchors:
                href: str = a["href"]
                text = a.get_text(strip=True) or href.rsplit("/", 1)[-1]
                if _looks_like_capture(href):
                    url = _absolute_url(href)
                    filename = _extract_filename_from_url(url)
                    description = _extract_description(el, a)
                    # Only refine into subdirectories for the "Specific Protocols and Protocol Families" section
                    subcats: tuple[str, ...] = tuple()
                    if _is_specific_protocols_section(last_category):
                        parts: list[str] = []
                        if last_h3:
                            parts.append(last_h3)
                        if last_h4:
                            parts.append(last_h4)
                        subcats = tuple(parts)
                    items.append(
                        CaptureItem(
                            category=last_category,
                            url=url,
                            filename=filename,
                            description=description,
                            subcategories=subcats,
                        )
                    )

    # Deduplicate by URL
    seen = set()
    unique_items: list[CaptureItem] = []
    for item in items:
        if item.url in seen:
            continue
        seen.add(item.url)
        unique_items.append(item)
    return unique_items


def _extract_description(container, anchor) -> str:
    # Prefer the surrounding paragraph/list item text excluding the anchor text
    parent_text = container.get_text(" ", strip=True) if container else ""
    anchor_text = anchor.get_text(" ", strip=True)
    if parent_text and anchor_text:
        desc = parent_text.replace(anchor_text, "", 1).strip()
        return desc.lstrip("-: ").strip()
    return ""


def _generate_readme(category: str, items: list[CaptureItem]) -> str:
    lines = [f"# {category}", "", "This directory contains sample captures:", ""]
    for i in items:
        bullet = f"- {i.filename}"
        if i.description:
            bullet += f": {i.description}"
        lines.append(bullet)
    lines.append("")
    return "\n".join(lines)


def _looks_like_capture(href: str) -> bool:
    return bool(SUPPORTED_EXT_REGEX.search(href))


def _absolute_url(href: str) -> str:
    if href.startswith("http://") or href.startswith("https://"):
        return href
    # Many links are relative like "uploads/..." or "/wireshark/.../uploads/..."
    # For GitLab wiki pages, the correct absolute for uploads is under the project root
    if href.startswith("/"):
        return "https://gitlab.com" + href
    if href.startswith("uploads/"):
        return "https://gitlab.com/wireshark/wireshark/-/wikis/" + href
    # Some pages render "uploads/..." but the actual downloadable path can be under
    # the repository uploads path without the wiki prefix. Try both at download time.
    return "https://gitlab.com/wireshark/wireshark/-/wikis/" + href.lstrip("./")


def _extract_filename_from_url(url: str) -> str:
    name = url.rstrip("/").split("/", maxsplit=100)[-1]
    return name


def _slugify(text: str) -> str:
    text = re.sub(r"\s+", " ", text).strip().lower()
    text = text.replace("/", "-")
    text = re.sub(r"[^a-z0-9\- _]", "", text)
    text = text.replace(" ", "-")
    text = re.sub(r"-+", "-", text)
    return text or "uncategorized"


def _join_title(parts: tuple[str, ...]) -> str:
    if not parts:
        return ""
    return " / ".join(parts)


def _is_specific_protocols_section(heading: str) -> bool:
    return heading.strip().lower() == "specific protocols and protocol families"


async def _fetch_html(url: str, config: CrawlConfig) -> str:
    async with httpx.AsyncClient(timeout=config.timeout, headers={"User-Agent": config.user_agent}) as client:
        resp = await client.get(url)
        resp.raise_for_status()
        return resp.text


class DownloadError(Exception):
    pass


@retry(
    reraise=True,
    stop=stop_after_attempt(5),
    wait=wait_exponential(multiplier=1, min=1, max=30),
    retry=retry_if_exception_type(DownloadError),
)
async def _download_with_retries(
    client: httpx.AsyncClient,
    url: str,
    dest: Path,
    semaphore: asyncio.Semaphore,
    config: CrawlConfig,
) -> None:
    # If exists, skip
    if dest.exists() and dest.stat().st_size > 0:
        return
    async with semaphore:
        try:
            # Try the URL as-is first
            tried: list[str] = []
            for candidate in _candidate_download_urls(url):
                tried.append(candidate)
                resp = await client.get(candidate, follow_redirects=True)
                if resp.status_code == 200:
                    dest.write_bytes(resp.content)
                    return
            # If all failed
            raise DownloadError(f"All candidates 404 for {url}: tried {tried[:3]}{'...' if len(tried) > 3 else ''}")
        except Exception as exc:  # noqa: BLE001
            raise DownloadError(str(exc)) from exc


def _candidate_download_urls(url: str) -> list[str]:
    # Some links are historical MoinMoin paths. Try alternatives that GitLab may host.
    candidates = [url]
    if "/- /wikis/uploads/" in url or "/wikis/uploads/" in url:
        # Try repo uploads without wikis prefix
        alt = url.replace("/-/wikis/uploads/", "/-/uploads/").replace("/wikis/uploads/", "/-/uploads/")
        candidates.append(alt)
    # Some older links include '__moin_import__/attachments/SampleCaptures/' which may be mirrored under '/-/wikis/uploads/...'
    if "__moin_import__/attachments/SampleCaptures/" in url and "/wikis/" in url:
        base = "https://gitlab.com/wireshark/wireshark/-/wikis/uploads/"
        tail = url.split("__moin_import__/attachments/SampleCaptures/")[-1]
        candidates.append(base + tail)
    # Deduplicate, preserve order
    seen = set()
    unique: list[str] = []
    for c in candidates:
        if c not in seen:
            seen.add(c)
            unique.append(c)
    return unique


