"""Search providers, HTML extraction and source ranking (HTTP mocked)."""

import pytest

from fpsc.research import evidence, search


class FakeResponse:
    def __init__(self, data, status=200, text="", content_type="application/json"):
        self._data = data
        self.status_code = status
        self.text = text
        self.headers = {"content-type": content_type}

    def json(self):
        return self._data

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")


def test_tavily_parsing(monkeypatch):
    captured = {}

    def fake_post(url, json=None, timeout=None):
        captured.update(json)
        return FakeResponse({"results": [
            {"title": "DDC", "url": "https://example.org/ddc", "content": "Dewey info"},
        ]})

    monkeypatch.setattr(search.requests, "post", fake_post)
    provider = search.TavilyProvider("key")
    results = provider.search("Dewey Decimal Classification", max_results=3)
    assert results[0].title == "DDC"
    assert captured["query"] == "Dewey Decimal Classification"


def test_brave_parsing(monkeypatch):
    def fake_get(url, params=None, headers=None, timeout=None):
        assert headers["X-Subscription-Token"] == "key"
        return FakeResponse({"web": {"results": [
            {"title": "MARC", "url": "https://loc.gov/marc", "description": "MARC 21"},
        ]}})

    monkeypatch.setattr(search.requests, "get", fake_get)
    results = search.BraveProvider("key").search("MARC 21")
    assert results[0].url == "https://loc.gov/marc"


def test_serper_parsing(monkeypatch):
    def fake_post(url, json=None, headers=None, timeout=None):
        assert headers["X-API-KEY"] == "key"
        return FakeResponse({"organic": [
            {"title": "RDA", "link": "https://example.org/rda", "snippet": "RDA rules"},
        ]})

    monkeypatch.setattr(search.requests, "post", fake_post)
    results = search.SerperProvider("key").search("RDA")
    assert results[0].title == "RDA"


def test_provider_requires_key(monkeypatch):
    monkeypatch.setattr(search.config, "search_config", lambda: ("tavily", ""))
    with pytest.raises(search.SearchError):
        search.get_provider()


def test_html_to_text_strips_scripts():
    html = "<html><head><style>.x{}</style></head><body><h1>Title</h1><script>bad()</script><p>Good text</p></body></html>"
    text = evidence.html_to_text(html)
    assert "Title" in text and "Good text" in text
    assert "bad()" not in text and ".x{}" not in text


def test_source_ranking_prefers_official():
    results = [
        search.SearchResult("blog", "https://someblog.example/thing", ""),
        search.SearchResult("FPSC", "https://fpsc.gov.pk/syllabus", ""),
        search.SearchResult("LOC", "https://loc.gov/marc", ""),
    ]
    ranked = evidence.rank_results(results)
    assert ranked[0].url.startswith("https://fpsc.gov.pk")
    assert ranked[-1].url.startswith("https://someblog.example")


def test_collect_evidence_skips_unreachable(monkeypatch):
    class FakeProvider:
        def search(self, query, max_results=5):
            return [
                search.SearchResult("bad", "https://bad.example", ""),
                search.SearchResult("good", "https://good.example", ""),
            ]

    def fake_fetch(url, timeout=30, max_chars=200_000):
        if "bad" in url:
            raise RuntimeError("unreachable")
        return "Relevant library science content. " * 20

    monkeypatch.setattr(evidence, "fetch_page", fake_fetch)
    items = evidence.collect_evidence("classification", provider=FakeProvider())
    assert len(items) == 1
    assert "good.example" in items[0]["source_reference"]
    assert "accessed" in items[0]["source_reference"]
