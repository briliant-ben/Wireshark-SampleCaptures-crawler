# sample-captures-crawler

A tool that crawls the Wireshark SampleCaptures wiki, downloads all sample capture files, and organizes them into directories by section/protocol. If a directory contains files with descriptions on the wiki, the tool also generates a README.md in that directory with the collected notes.

## Browse the captures online

If you only need the packet captures (without running this tool), browse and download the aggregated collection directly on GitHub:

- SampleCaptures: https://github.com/briliant-ben/SampleCaptures

### Features
- **Full coverage**: Supports `.pcapng`, `.pcap`, `.cap` and compressed forms (`.gz`, `.xz`, `.bz2`).
- **Categorized layout**: Uses page structure to group files: `H2` as top-level directories; within “Specific Protocols and Protocol Families”, `H3/H4` become subdirectories.
- **Auto README generation**: If any file in a group has a description, a `README.md` is created listing files and their notes.
- **Idempotent and resumable**: Existing non-empty files are skipped. Failed items are skipped after retries so the rest can continue.
- **Concurrency and retries**: Configurable concurrency, timeout, and retry policy for robust downloading.

## Requirements
- OS: Linux/macOS/Windows
- Python: >= 3.10
- Environment/packaging: `uv` (recommended)

Install uv (one of the following):

```bash
# Official installer (recommended)
curl -LsSf https://astral.sh/uv/install.sh | sh
# Or via pipx
# pipx install uv
```

Set up the environment and install dependencies:

```bash
uv sync --frozen
```

## Usage
Show help:

```bash
uv run sample-captures-crawler --help
```

Parse a locally saved wiki HTML (dry run, no downloads):

```bash
uv run sample-captures-crawler \
  --offline-html "/home/blxu/Projects/Personal/SampleCaptures/SampleCaptures · Wiki · Wireshark Foundation _ Wireshark · GitLab.html" \
  --dry-run
```

Download to `downloads/` with default concurrency:

```bash
uv run sample-captures-crawler \
  -o downloads \
  --concurrency 8
```

Common options:
- `-o, --output PATH`: Output directory (default: `downloads`)
- `-c, --concurrency INT`: Max concurrent downloads (default: 8)
- `-r, --retries INT`: Max retries per file (default: 5)
- `-t, --timeout FLOAT`: HTTP timeout in seconds (default: 60)
- `--user-agent TEXT`: Custom User-Agent string
- `--offline-html PATH`: Parse a local saved wiki HTML (offline mode)
- `--dry-run`: Plan only; do not download files

## Directory layout
The tool maps wiki headings to directories:
- `H2` → top-level directory (e.g., `general-unsorted`, `viruses-and-worms`)
- Under `Specific Protocols and Protocol Families`:
  - `H3` / `H4` → second-/third-level subdirectories (e.g., `specific-protocols-and-protocol-families/airtunes/`)

Example (simplified):

```text
downloads/
  general-unsorted/
    README.md
    ipv4frags.pcap
    tfp_capture.pcapng
  specific-protocols-and-protocol-families/
    airtunes/
      README.md
      airtunes-1.pcap
    arp/
      README.md
      arp-storm.pcap
```

Notes:
- A `README.md` is created for a directory if at least one file in that directory has a description on the wiki.
- Folder names are normalized (lowercase, spaces → hyphens, special chars removed) for cross-platform compatibility.

## Important notes
- **Link validity**: Due to historical migrations, some legacy links on the wiki may return 404. The tool tries multiple candidate URL forms and skips persistent failures, reporting a failure count at the end.
- **Rate limiting and politeness**:
  - GitLab may rate-limit requests. Reduce `--concurrency` or increase `--timeout` if needed.
  - Consider setting a meaningful `--user-agent` to identify your purpose.
- **Disk usage**: A full download is large. Ensure you have sufficient free space.
- **Network/proxy**: Use `HTTP_PROXY` / `HTTPS_PROXY` environment variables if needed.
- **Repeatable runs**: Safe to re-run. Existing non-empty files are skipped; missing items are fetched.
- **Legal/compliance**: Follow Wireshark/GitLab terms and `robots.txt`. Sample captures may contain real traffic; use responsibly and legally.

## How it works
- HTML parsing:
  - Identify `H2` headings as top-level groups. When inside “Specific Protocols and Protocol Families”, also pick up `H3/H4` as subgroups.
  - Extract capture links and descriptions from paragraphs/lists.
- Download strategy:
  - For each link, try multiple candidate download URLs (to accommodate historical paths).
  - Download concurrently with retries; skip unrecoverable errors; generate per-group `README.md` when applicable.

## Tech stack
- Python 3.10+
- Libraries: `httpx` (async HTTP), `beautifulsoup4` + `lxml` (HTML parsing), `typer` (CLI), `rich` (console/progress), `tenacity` (retries)
- Environment/build: `uv` for virtualenv + dependency locking; `pyproject.toml` + `hatchling`

## AI tools and models
- **During development**: Implemented with AI assistance in Cursor, primarily using GPT-5 for code and documentation suggestions.
- **At runtime**: No AI models are used. The program runs deterministically with standard parsing/downloading logic.
- **Possible extensions (not included)**: Future ideas include LLM-generated richer documentation per directory or smarter protocol clustering.

## FAQ
- Q: Why do some files return 404?
  - A: Wiki path migrations. The tool attempts alternative URL forms; remaining failures are skipped and reported.
- Q: How do I do a dry run only?
  - A: Use `--dry-run`. For fast local testing, combine with `--offline-html`.
- Q: Can I re-run to fill in missing files?
  - A: Yes. Existing non-empty files are skipped; the tool continues with missing items.

## License
This project is licensed under the MIT License. See `LICENSE` for details.
