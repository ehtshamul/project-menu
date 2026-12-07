"""Recursive scan of Images-by-Topic: inventory, health checks, topic-map proposal.

Read-only with respect to IMAGES_DIR. Writes only docs/FOLDER_SCAN_REPORT.md
and config/topic_map.json.
"""

from __future__ import annotations

import argparse
import difflib
import json
import re
import sys
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from fpsc import config, syllabus

SUPPORTED_IMAGE_EXT = {".jpg", ".jpeg", ".png", ".tif", ".tiff"}
IMAGE_LIKE_EXT = {".heic", ".heif", ".webp", ".bmp", ".gif", ".jfif"}
PDF_EXT = {".pdf"}
DATA_EXT = {".csv", ".json", ".txt", ".md"}

SMALL_FILE_BYTES = 20 * 1024
LARGE_FILE_BYTES = 15 * 1024 * 1024
SMALL_MIN_DIMENSION = 400
LARGE_MAX_DIMENSION = 8000


@dataclass
class FileEntry:
    rel_path: str
    top_folder: str
    mapping_folder: str
    ext: str
    kind: str  # image | pdf | data | unsupported
    size: int
    width: int | None = None
    height: int | None = None
    problem: str | None = None


@dataclass
class ScanResult:
    root: Path
    scanned_at: str
    entries: list[FileEntry] = field(default_factory=list)

    def by_kind(self, kind: str) -> list[FileEntry]:
        return [e for e in self.entries if e.kind == kind]

    @property
    def total_size(self) -> int:
        return sum(e.size for e in self.entries)


def _human(size: int) -> str:
    value = float(size)
    for unit in ("B", "KB", "MB", "GB"):
        if value < 1024 or unit == "GB":
            return f"{value:.1f} {unit}"
        value /= 1024
    return f"{value:.1f} GB"


def _mapping_folder(parts: tuple[str, ...]) -> str:
    if len(parts) >= 3:
        return "/".join(parts[:2])
    return parts[0] if parts else "."


def _inspect_image(path: Path) -> tuple[int, int, str | None]:
    from PIL import Image

    try:
        with Image.open(path) as img:
            width, height = img.size
            img.verify()
        return width, height, None
    except Exception as exc:  # noqa: BLE001 - report any unreadable image
        return 0, 0, f"{type(exc).__name__}: {exc}"


def scan(root: Path, verify_images: bool = True) -> ScanResult:
    result = ScanResult(root=root, scanned_at=datetime.now().isoformat(timespec="seconds"))
    files = sorted(p for p in root.rglob("*") if p.is_file())
    for index, path in enumerate(files, start=1):
        rel = path.relative_to(root)
        parts = rel.parts
        ext = path.suffix.lower()
        try:
            size = path.stat().st_size
        except OSError as exc:
            entry = FileEntry(
                rel_path=str(rel), top_folder=parts[0], mapping_folder=_mapping_folder(parts),
                ext=ext, kind="unsupported", size=0, problem=f"stat failed: {exc}",
            )
            result.entries.append(entry)
            continue

        if ext in SUPPORTED_IMAGE_EXT:
            kind = "image"
        elif ext in PDF_EXT:
            kind = "pdf"
        elif ext in DATA_EXT:
            kind = "data"
        else:
            kind = "unsupported"

        entry = FileEntry(
            rel_path=str(rel), top_folder=parts[0], mapping_folder=_mapping_folder(parts),
            ext=ext, kind=kind, size=size,
        )
        if kind == "image" and verify_images:
            entry.width, entry.height, entry.problem = _inspect_image(path)
            if entry.problem:
                entry.kind = "unreadable"
        result.entries.append(entry)
        if verify_images and index % 500 == 0:
            print(f"  inspected {index}/{len(files)} files...", flush=True)
    return result


def _normalize(name: str) -> str:
    name = name.lower().replace("&", " and ")
    name = re.sub(r"[^a-z0-9]+", " ", name)
    return re.sub(r"\s+", " ", name).strip()


RULES: list[tuple[str, str]] = [
    (r"write off", "write-off"),
    (r"catalogu", "cataloguing"),
    (r"classific", "classification"),
    (r"collection development", "collection-development"),
    (r"circulation", "circulation-control"),
    (r"reference and information", "reference-services"),
    (r"automation|information retrieval|integrated library", "automation-retrieval"),
    (r"serial", "serials"),
    (r"preservation|conservation", "preservation"),
    (r"premises|library rules", "library-rules"),
    (r"digital librar|medical information", "digital-libraries"),
    (r"basic it|information technology", "basic-it"),
    (r"introduction to library", "intro-lis"),
    (r"^vocabulary$", "vocabulary"),
    (r"^grammar", "grammar-usage"),
    (r"^sentence", "sentence-structuring"),
]


def match_topics(folder_name: str) -> list[str]:
    norm = _normalize(folder_name)
    matches: list[str] = []
    for pattern, topic_id in RULES:
        if re.search(pattern, norm) and topic_id not in matches:
            matches.append(topic_id)
    if "intro-lis" in matches and len(matches) > 1:
        matches.remove("intro-lis")
    if matches:
        return matches
    names = {t.name: t.id for t in syllabus.all_topics()}
    close = difflib.get_close_matches(folder_name, list(names), n=1, cutoff=0.6)
    return [names[close[0]]] if close else []


def propose_topic_map(result: ScanResult) -> dict:
    folders: dict[str, dict] = {}
    for entry in result.entries:
        if entry.kind in {"data", "unreadable", "unsupported"}:
            continue
        bucket = folders.setdefault(entry.mapping_folder, {"files": 0, "size": 0})
        bucket["files"] += 1
        bucket["size"] += entry.size

    topic_index = {t.id: t for t in syllabus.all_topics()}
    mappings, unassigned = [], []
    for folder in sorted(folders):
        leaf = folder.split("/")[-1]
        topic_ids = match_topics(leaf)
        record = {
            "folder": folder,
            "files": folders[folder]["files"],
            "size_bytes": folders[folder]["size"],
            "topics": topic_ids,
        }
        if topic_ids:
            record["section"] = topic_index[topic_ids[0]].section
            mappings.append(record)
        else:
            unassigned.append(record)

    return {
        "version": 1,
        "images_dir": str(result.root),
        "generated_at": result.scanned_at,
        "confirmed": False,
        "mappings": mappings,
        "unassigned": unassigned,
        "note": "Proposed automatically from folder names. Confirm or edit before ingestion; editable later from the UI.",
    }


def write_topic_map(topic_map: dict, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(topic_map, indent=2), encoding="utf-8")


def _naming_patterns(result: ScanResult) -> Counter:
    patterns: Counter = Counter()
    for entry in result.by_kind("image"):
        name = Path(entry.rel_path).name
        patterns[re.sub(r"\d+", "#", name)] += 1
    return patterns


def write_report(result: ScanResult, topic_map: dict, path: Path) -> None:
    images = result.by_kind("image")
    pdfs = result.by_kind("pdf")
    data_files = result.by_kind("data")
    unsupported = [e for e in result.entries if e.kind == "unsupported"]
    unreadable = [e for e in result.entries if e.kind == "unreadable"]

    small = [e for e in images if e.size < SMALL_FILE_BYTES or (e.width and min(e.width, e.height) < SMALL_MIN_DIMENSION)]
    large = [e for e in images if e.size > LARGE_FILE_BYTES or (e.width and max(e.width, e.height) > LARGE_MAX_DIMENSION)]

    tree: dict[str, dict[str, dict]] = defaultdict(lambda: defaultdict(lambda: {"count": 0, "size": 0}))
    for entry in result.entries:
        node = tree[entry.top_folder][entry.mapping_folder]
        node["count"] += 1
        node["size"] += entry.size

    lines = [
        "# Images-by-Topic folder scan report",
        "",
        f"- **Root:** `{result.root}`",
        f"- **Scanned at:** {result.scanned_at}",
        f"- **Total files:** {len(result.entries)} ({_human(result.total_size)})",
        f"- **Supported images:** {len(images)} | **PDFs:** {len(pdfs)} | **Data files:** {len(data_files)}",
        f"- **Unsupported:** {len(unsupported)} | **Unreadable/corrupt:** {len(unreadable)}",
        f"- **Read-only:** this scan does not modify anything inside the folder.",
        "",
        "## File types",
        "",
        "| Extension | Count | Size |",
        "|---|---:|---:|",
    ]
    ext_stats: dict[str, list[int]] = defaultdict(lambda: [0, 0])
    for entry in result.entries:
        ext_stats[entry.ext or "(none)"][0] += 1
        ext_stats[entry.ext or "(none)"][1] += entry.size
    for ext, (count, size) in sorted(ext_stats.items(), key=lambda kv: -kv[1][0]):
        lines.append(f"| `{ext}` | {count} | {_human(size)} |")

    lines += ["", "## Folders", "", "| Top folder | Subfolder | Files | Size |", "|---|---|---:|---:|"]
    for top in sorted(tree):
        for sub in sorted(tree[top]):
            node = tree[top][sub]
            lines.append(f"| {top} | {sub} | {node['count']} | {_human(node['size'])} |")

    lines += ["", "## Unsupported files", ""]
    if unsupported:
        lines += [f"- `{e.rel_path}` ({e.ext or 'no extension'}, {_human(e.size)})" for e in unsupported]
    else:
        lines.append("None.")

    lines += ["", "## Unreadable or corrupt files", ""]
    if unreadable:
        lines += [f"- `{e.rel_path}` - {e.problem}" for e in unreadable]
    else:
        lines.append("None.")

    lines += ["", "## Size anomalies", ""]
    lines.append(f"- Unusually small (< {_human(SMALL_FILE_BYTES)} or a side under {SMALL_MIN_DIMENSION}px): **{len(small)}**")
    for e in small[:15]:
        lines.append(f"  - `{e.rel_path}` - {e.width}x{e.height}, {_human(e.size)}")
    lines.append(f"- Unusually large (> {_human(LARGE_FILE_BYTES)} or a side over {LARGE_MAX_DIMENSION}px): **{len(large)}**")
    for e in large[:15]:
        lines.append(f"  - `{e.rel_path}` - {e.width}x{e.height}, {_human(e.size)}")

    lines += ["", "## File-naming patterns", "", "| Pattern | Count |", "|---|---:|"]
    for pattern, count in _naming_patterns(result).most_common(15):
        lines.append(f"| `{pattern}` | {count} |")

    lines += ["", "## Proposed topic map", "", "| Folder | Files | Topic(s) |", "|---|---:|---|"]
    topic_names = {t.id: t.name for t in syllabus.all_topics()}
    for record in topic_map["mappings"]:
        names = ", ".join(topic_names[t] for t in record["topics"])
        lines.append(f"| `{record['folder']}` | {record['files']} | {names} |")
    for record in topic_map["unassigned"]:
        lines.append(f"| `{record['folder']}` | {record['files']} | **Unassigned** |")

    lines += [
        "",
        "## Notes",
        "",
        "- Topic folders map 1:1 to syllabus categories; `manifest.csv` page tags can refine chunk metadata.",
        "- Folder names were matched with keyword rules and fuzzy fallback; confirm the map before ingestion.",
        "",
    ]
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines), encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Scan Images-by-Topic and propose a topic map.")
    parser.add_argument("--images-dir", default=None, help="Override IMAGES_DIR")
    parser.add_argument("--skip-verify", action="store_true", help="Skip image integrity checks (fast)")
    parser.add_argument("--no-write", action="store_true", help="Print summary only; write no files")
    args = parser.parse_args(argv)

    root = Path(args.images_dir) if args.images_dir else config.images_dir()
    print(f"Scanning {root} ...", flush=True)
    result = scan(root, verify_images=not args.skip_verify)
    topic_map = propose_topic_map(result)

    if not args.no_write:
        write_report(result, topic_map, config.project_path("docs", "FOLDER_SCAN_REPORT.md"))
        write_topic_map(topic_map, config.CONFIG_DIR / "topic_map.json")
        print("Wrote docs/FOLDER_SCAN_REPORT.md and config/topic_map.json")

    print(
        f"Files: {len(result.entries)} | "
        f"Images: {len(result.by_kind('image'))} | "
        f"Unreadable: {len(result.by_kind('unreadable'))} | "
        f"Unsupported: {len(result.by_kind('unsupported'))} | "
        f"Mapped folders: {len(topic_map['mappings'])} | "
        f"Unassigned: {len(topic_map['unassigned'])}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
