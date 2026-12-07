"""Fetch web pages, extract text and rank sources by authority."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date
from html.parser import HTMLParser
from urllib.parse import urlparse

import requests

from fpsc.research.search import SearchResult, get_provider

# Preferred sources first (Section 8 of the specification).
PREFERRED_DOMAINS = [
    ("fpsc.gov.pk", 10), ("gov.pk", 9), ("hec.gov.pk", 8), ("loc.gov", 8),
    ("oclc.org", 8), ("ala.org", 7), ("ifla.org", 7), ("rda", 7), ("marc", 7),
    ("who.int", 6), ("nih.gov", 6), ("ncbi.nlm.nih.gov", 6), ("medlineplus.gov", 6),
    ("edu", 5), ("ac.uk", 5), ("org", 3),
]

SKIP_TAGS = {"script", "style", "noscript", "svg", "template"}


class _TextExtractor(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.parts: list[str] = []
        self._skip = 0

    def handle_starttag(self, tag, attrs):
        if tag in SKIP_TAGS:
            self._skip += 1

    def handle_endtag(self, tag):
        if tag in SKIP_TAGS and self._skip:
            self._skip -= 1

    def handle_data(self, data):
        if not self._skip and data.strip():
            self.parts.append(data.strip())


def html_to_text(html: str) -> str:
    parser = _TextExtractor()
    parser.feed(html)
    return re.sub(r"\s+", " ", " ".join(parser.parts)).strip()


def source_score(url: str) -> int:
    host = urlparse(url).netloc.lower()
    return max((weight for domain, weight in PREFERRED_DOMAINS if domain in host), default=0)


def rank_results(results: list[SearchResult]) -> list[SearchResult]:
    return sorted(results, key=lambda result: -source_score(result.url))


def fetch_page(url: str, timeout: int = 30, max_chars: int = 200_000) -> str:
    response = requests.get(
        url, timeout=timeout,
        headers={"User-Agent": "FPSC-Library-Assistant/0.1 (local study tool)"},
    )
    response.raise_for_status()
    content_type = response.headers.get("content-type", "").lower()
    if "html" in content_type or "<html" in response.text[:500].lower():
        text = html_to_text(response.text)
    else:
        text = response.text
    return text[:max_chars]


@dataclass
class WebEvidence:
    query: str
    title: str
    url: str
    accessed: str
    text: str


def collect_evidence(
    query: str,
    *,
    max_results: int = 3,
    max_chars: int = 6000,
    provider=None,
) -> list[dict]:
    """Search + fetch evidence. The query must contain topic keywords only, never book passages."""
    provider = provider or get_provider()
    results = rank_results(provider.search(query, max_results=max_results * 2))[:max_results]
    today = date.today().isoformat()
    evidence: list[dict] = []
    for result in results:
        try:
            text = fetch_page(result.url)
        except Exception:  # noqa: BLE001 - skip unreachable sources
            continue
        if len(text) < 200:
            continue
        evidence.append({
            "text": text[:max_chars],
            "source_reference": f"{result.title} - {result.url} (accessed {today})",
            "ocr_confidence": None,
        })
    return evidence
