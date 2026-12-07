"""Web search behind a SearchProvider interface (Tavily, Brave or Serper)."""

from __future__ import annotations

from dataclasses import dataclass

import requests

from fpsc import config


class SearchError(RuntimeError):
    pass


@dataclass
class SearchResult:
    title: str
    url: str
    snippet: str


class SearchProvider:
    name = "base"

    def __init__(self, api_key: str) -> None:
        self.api_key = api_key

    def search(self, query: str, max_results: int = 5) -> list[SearchResult]:
        raise NotImplementedError


class TavilyProvider(SearchProvider):
    name = "tavily"
    endpoint = "https://api.tavily.com/search"

    def search(self, query: str, max_results: int = 5) -> list[SearchResult]:
        response = requests.post(
            self.endpoint,
            json={"api_key": self.api_key, "query": query,
                  "max_results": max_results, "search_depth": "basic"},
            timeout=30,
        )
        if response.status_code != 200:
            raise SearchError(f"Tavily error {response.status_code}: {response.text[:200]}")
        data = response.json()
        return [
            SearchResult(r.get("title", ""), r.get("url", ""), r.get("content", ""))
            for r in data.get("results", [])
        ][:max_results]


class BraveProvider(SearchProvider):
    name = "brave"
    endpoint = "https://api.search.brave.com/res/v1/web/search"

    def search(self, query: str, max_results: int = 5) -> list[SearchResult]:
        response = requests.get(
            self.endpoint, params={"q": query, "count": max_results},
            headers={"Accept": "application/json", "X-Subscription-Token": self.api_key},
            timeout=30,
        )
        if response.status_code != 200:
            raise SearchError(f"Brave error {response.status_code}: {response.text[:200]}")
        data = response.json()
        return [
            SearchResult(r.get("title", ""), r.get("url", ""), r.get("description", ""))
            for r in data.get("web", {}).get("results", [])
        ][:max_results]


class SerperProvider(SearchProvider):
    name = "serper"
    endpoint = "https://google.serper.dev/search"

    def search(self, query: str, max_results: int = 5) -> list[SearchResult]:
        response = requests.post(
            self.endpoint, json={"q": query, "num": max_results},
            headers={"X-API-KEY": self.api_key}, timeout=30,
        )
        if response.status_code != 200:
            raise SearchError(f"Serper error {response.status_code}: {response.text[:200]}")
        data = response.json()
        return [
            SearchResult(r.get("title", ""), r.get("link", ""), r.get("snippet", ""))
            for r in data.get("organic", [])
        ][:max_results]


PROVIDERS = {"tavily": TavilyProvider, "brave": BraveProvider, "serper": SerperProvider}


def get_provider() -> SearchProvider:
    name, key = config.search_config()
    if not key:
        raise SearchError("SEARCH_API_KEY is not set. Add it to .env to enable web research.")
    provider_class = PROVIDERS.get(name)
    if not provider_class:
        raise SearchError(f"Unknown search provider '{name}'. Use tavily, brave or serper.")
    return provider_class(key)
