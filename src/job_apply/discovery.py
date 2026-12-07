"""Public ATS discovery, deduplication, and liveness checks."""

from __future__ import annotations

import ipaddress
import json
import re
import socket
from datetime import datetime
from enum import StrEnum
from html import unescape
from html.parser import HTMLParser
from typing import Any
from urllib.parse import urljoin, urlsplit, urlunsplit

import httpx
from pydantic import BaseModel, Field, field_validator


_MAX_PAGE_BYTES = 2_000_000
_MAX_REDIRECTS = 5
_PINNED_ADDRESSES = "job_apply_validated_addresses"


class _JobPostingScriptParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self._capturing = False
        self._chunks: list[str] = []
        self.scripts: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attributes = {key.casefold(): (value or "") for key, value in attrs}
        if tag.casefold() == "script" and attributes.get("type", "").casefold() == "application/ld+json":
            self._capturing = True
            self._chunks = []

    def handle_data(self, data: str) -> None:
        if self._capturing:
            self._chunks.append(data)

    def handle_endtag(self, tag: str) -> None:
        if tag.casefold() == "script" and self._capturing:
            self.scripts.append("".join(self._chunks))
            self._capturing = False
            self._chunks = []


class ATSProvider(StrEnum):
    GREENHOUSE = "greenhouse"
    LEVER = "lever"
    STRUCTURED_WEB = "structured_web"


class JobSource(BaseModel):
    provider: ATSProvider
    board_token: str
    company: str


class JobPosting(BaseModel):
    source: ATSProvider
    source_id: str
    company: str
    title: str
    location: str = ""
    url: str
    description: str = ""
    posted_at: datetime | None = None
    source_ids: list[str] = Field(default_factory=list)

    @field_validator("url")
    @classmethod
    def require_public_https_url(cls, value: str) -> str:
        parts = urlsplit(value)
        if parts.scheme.casefold() != "https" or not parts.hostname:
            raise ValueError("Job posting URLs must use HTTPS.")
        return value

    def canonical_key(self) -> str:
        parts = [self.company, self.title, self.location]
        return "|".join(_canonical_text(part) for part in parts)


def _canonical_text(value: str) -> str:
    return " ".join(re.findall(r"[a-z0-9]+", value.casefold()))


def canonical_url(url: str) -> str:
    parts = urlsplit(url)
    return urlunsplit((parts.scheme.casefold(), parts.netloc.casefold(), parts.path.rstrip("/"), "", ""))


def _resolve_public_addresses(hostname: str) -> list[str]:
    try:
        addresses = {
            item[4][0]
            for item in socket.getaddrinfo(hostname, 443, type=socket.SOCK_STREAM)
        }
    except socket.gaierror as error:
        raise ValueError(
            f"Could not resolve host '{hostname}'. Check the URL and your DNS/network connection."
        ) from error
    return sorted(addresses)


def _validate_public_url(url: str, resolver=_resolve_public_addresses) -> list[str]:
    parts = urlsplit(url)
    if parts.scheme.casefold() != "https" or not parts.hostname:
        raise ValueError("Scraping is limited to public HTTPS URLs.")
    if parts.username is not None or parts.password is not None:
        raise ValueError("Scraping URLs must not contain embedded credentials.")
    # HTTPX uses this same IDNA-normalized host for the request and cookie jar.
    hostname = httpx.URL(url).raw_host.decode("ascii")
    addresses = resolver(hostname)
    if not addresses or any(not ipaddress.ip_address(address).is_global for address in addresses):
        raise ValueError("Scraping private, loopback, or reserved hosts is not allowed.")
    return addresses


def _validated_request(url: str, resolver=_resolve_public_addresses) -> tuple[dict[str, str], dict[str, Any]]:
    parts = urlsplit(url)
    addresses = _validate_public_url(url, resolver)
    hostname = httpx.URL(url).raw_host.decode("ascii")
    port = parts.port
    authority = f"[{hostname}]" if ":" in hostname else hostname
    if port is not None:
        authority = f"{authority}:{port}"
    return (
        {"Host": authority, "Connection": "close"},
        {_PINNED_ADDRESSES: tuple(addresses), "sni_hostname": hostname},
    )


class _PinnedTransport(httpx.BaseTransport):
    """Connect to validated IPs without changing the URL used for cookies."""

    def __init__(self, transport: httpx.BaseTransport, *, owns_transport: bool = False) -> None:
        self.transport = transport
        self.owns_transport = owns_transport

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        addresses = request.extensions.get(_PINNED_ADDRESSES)
        if not isinstance(addresses, tuple) or not addresses or any(
            not ipaddress.ip_address(address).is_global for address in addresses
        ):
            raise ValueError("Scraping private, loopback, or reserved hosts is not allowed.")

        extensions = dict(request.extensions)
        extensions.pop(_PINNED_ADDRESSES)
        extensions["sni_hostname"] = request.url.raw_host.decode("ascii")
        for index, address in enumerate(addresses):
            pinned = httpx.Request(
                request.method,
                request.url.copy_with(host=address),
                headers=request.headers,
                stream=request.stream,
                extensions=extensions,
            )
            try:
                return self.transport.handle_request(pinned)
            except (httpx.ConnectError, httpx.ConnectTimeout):
                if index == len(addresses) - 1:
                    raise
        raise AssertionError("Validated address list unexpectedly exhausted.")

    def close(self) -> None:
        if self.owns_transport:
            self.transport.close()


def _pinned_client(client: httpx.Client | None) -> httpx.Client:
    if client is None:
        transport = _PinnedTransport(httpx.HTTPTransport(trust_env=False), owns_transport=True)
        return httpx.Client(transport=transport, timeout=20, trust_env=False)
    # HTTPX has no public transport accessor. Reuse the supplied transport for
    # injected test clients, but keep cookie handling on this hostname-URL client.
    transport = _PinnedTransport(client._transport)
    return httpx.Client(
        transport=transport,
        timeout=client.timeout,
        headers=client.headers,
        cookies=client.cookies.jar,
        trust_env=False,
    )


def _plain_text(value: Any) -> str:
    text = unescape(str(value or ""))
    text = re.sub(r"<[^>]+>", " ", text)
    return " ".join(text.split())


def _job_nodes(value: Any) -> list[dict[str, Any]]:
    if isinstance(value, list):
        return [node for item in value for node in _job_nodes(item)]
    if not isinstance(value, dict):
        return []
    raw_types = value.get("@type", [])
    types = raw_types if isinstance(raw_types, list) else [raw_types]
    nodes = [value] if "JobPosting" in types else []
    for key in ("@graph", "itemListElement", "item"):
        nodes.extend(_job_nodes(value.get(key)))
    return nodes


def _location_text(value: Any) -> str:
    locations = value if isinstance(value, list) else [value]
    parts: list[str] = []
    for location in locations:
        if not isinstance(location, dict):
            continue
        address = location.get("address", location)
        if isinstance(address, dict):
            text = ", ".join(
                str(address[key]).strip()
                for key in ("addressLocality", "addressRegion", "addressCountry")
                if address.get(key)
            )
            if text:
                parts.append(text)
    return "; ".join(parts)


class PublicJobPageScraper:
    """Extract schema.org JobPosting records from explicitly supplied public pages."""

    def __init__(
        self,
        client: httpx.Client | None = None,
        *,
        resolver=_resolve_public_addresses,
    ) -> None:
        self.client = _pinned_client(client)
        self.resolver = resolver

    def fetch(self, url: str) -> list[JobPosting]:
        current_url = url
        for _ in range(_MAX_REDIRECTS + 1):
            headers, extensions = _validated_request(current_url, self.resolver)
            with self.client.stream(
                "GET",
                current_url,
                headers=headers,
                extensions=extensions,
                follow_redirects=False,
            ) as response:
                if response.is_redirect:
                    location = response.headers.get("location")
                    if not location:
                        raise httpx.HTTPStatusError(
                            "Redirect is missing a location.",
                            request=response.request,
                            response=response,
                        )
                    current_url = urljoin(current_url, location)
                    continue
                response.raise_for_status()
                content_type = response.headers.get("content-type", "").casefold()
                if content_type and "text/html" not in content_type:
                    raise ValueError("Job page did not return HTML.")
                body = bytearray()
                for chunk in response.iter_bytes():
                    body.extend(chunk)
                    if len(body) > _MAX_PAGE_BYTES:
                        raise ValueError("Job page exceeds the 2 MB scraping limit.")
                html = body.decode(response.encoding or "utf-8", errors="replace")
                return self._parse(html, current_url)
        raise ValueError("Job page exceeded the redirect limit.")

    def _parse(self, html: str, page_url: str) -> list[JobPosting]:
        parser = _JobPostingScriptParser()
        parser.feed(html)
        postings: list[JobPosting] = []
        for script in parser.scripts:
            try:
                value = json.loads(script)
            except json.JSONDecodeError:
                continue
            for item in _job_nodes(value):
                title = _plain_text(item.get("title"))
                organization = item.get("hiringOrganization") or {}
                company = _plain_text(
                    organization.get("name") if isinstance(organization, dict) else organization
                )
                if not title or not company:
                    continue
                posting_url = urljoin(page_url, str(item.get("url") or page_url))
                try:
                    _validate_public_url(posting_url, self.resolver)
                except ValueError:
                    # One invalid item must not suppress other public postings.
                    continue
                identifier = item.get("identifier")
                if isinstance(identifier, dict):
                    identifier = identifier.get("value")
                source_id = _plain_text(identifier) or canonical_url(posting_url)
                posted_at = item.get("datePosted")
                postings.append(
                    JobPosting(
                        source=ATSProvider.STRUCTURED_WEB,
                        source_id=source_id,
                        company=company,
                        title=title,
                        location=_location_text(item.get("jobLocation")),
                        url=posting_url,
                        description=_plain_text(item.get("description")),
                        posted_at=posted_at or None,
                        source_ids=[f"structured_web:{source_id}"],
                    )
                )
        return deduplicate_postings(postings)


class PublicATSClient:
    def __init__(self, client: httpx.Client | None = None) -> None:
        self.client = client or httpx.Client(timeout=20, follow_redirects=True)

    def fetch(self, source: JobSource) -> list[JobPosting]:
        if source.provider is ATSProvider.GREENHOUSE:
            return self._greenhouse(source)
        if source.provider is ATSProvider.LEVER:
            return self._lever(source)
        raise ValueError(f"{source.provider} is not a supported public ATS feed.")

    def _greenhouse(self, source: JobSource) -> list[JobPosting]:
        response = self.client.get(
            f"https://boards-api.greenhouse.io/v1/boards/{source.board_token}/jobs",
            params={"content": "true"},
        )
        response.raise_for_status()
        postings = []
        for item in response.json().get("jobs", []):
            postings.append(
                JobPosting(
                    source=ATSProvider.GREENHOUSE,
                    source_id=str(item["id"]),
                    company=source.company,
                    title=item["title"],
                    location=item.get("location", {}).get("name", ""),
                    url=item["absolute_url"],
                    description=_plain_text(item.get("content", "")),
                    source_ids=[f"greenhouse:{item['id']}"],
                )
            )
        return postings

    def _lever(self, source: JobSource) -> list[JobPosting]:
        response = self.client.get(
            f"https://api.lever.co/v0/postings/{source.board_token}",
            params={"mode": "json"},
        )
        response.raise_for_status()
        postings = []
        for item in response.json():
            categories = item.get("categories", {})
            postings.append(
                JobPosting(
                    source=ATSProvider.LEVER,
                    source_id=str(item["id"]),
                    company=source.company,
                    title=item["text"],
                    location=categories.get("location", ""),
                    url=item.get("hostedUrl") or item.get("applyUrl", ""),
                    description=item.get("descriptionPlain", ""),
                    source_ids=[f"lever:{item['id']}"],
                )
            )
        return postings


def source_from_url(url: str) -> JobSource | None:
    parts = urlsplit(url)
    host = (parts.hostname or "").casefold()
    segments = [segment for segment in parts.path.split("/") if segment]
    if host in {"job-boards.greenhouse.io", "boards.greenhouse.io"} and segments:
        return JobSource(
            provider=ATSProvider.GREENHOUSE,
            board_token=segments[0],
            company=segments[0].replace("-", " ").title(),
        )
    if host == "jobs.lever.co" and segments:
        return JobSource(
            provider=ATSProvider.LEVER,
            board_token=segments[0],
            company=segments[0].replace("-", " ").title(),
        )
    return None


def discover_url(
    url: str,
    *,
    ats: PublicATSClient | None = None,
    scraper: PublicJobPageScraper | None = None,
) -> list[JobPosting]:
    source = source_from_url(url)
    if source:
        return (ats or PublicATSClient()).fetch(source)
    return (scraper or PublicJobPageScraper()).fetch(url)


def deduplicate_postings(postings: list[JobPosting]) -> list[JobPosting]:
    by_key: dict[str, JobPosting] = {}
    by_url: dict[str, str] = {}
    for posting in postings:
        key = posting.canonical_key()
        normalized_url = canonical_url(posting.url)
        existing_key = by_url.get(normalized_url, key)
        if existing_key in by_key:
            existing = by_key[existing_key]
            existing.source_ids = sorted(set(existing.source_ids + posting.source_ids))
            if len(posting.description) > len(existing.description):
                existing.description = posting.description
            by_url[normalized_url] = existing_key
            continue
        by_key[key] = posting.model_copy(deep=True)
        by_url[normalized_url] = key
    return list(by_key.values())


def _public_status(
    url: str,
    client: httpx.Client,
    method: str,
    resolver=_resolve_public_addresses,
) -> int:
    current_url = url
    for _ in range(_MAX_REDIRECTS + 1):
        headers, extensions = _validated_request(current_url, resolver)
        with client.stream(
            method,
            current_url,
            headers=headers,
            extensions=extensions,
            follow_redirects=False,
        ) as response:
            if response.is_redirect:
                location = response.headers.get("location")
                if not location:
                    return response.status_code
                current_url = urljoin(current_url, location)
                continue
            return response.status_code
    raise ValueError("Posting liveness check exceeded the redirect limit.")


def is_posting_live(
    url: str,
    client: httpx.Client,
    *,
    resolver=_resolve_public_addresses,
) -> bool:
    with _pinned_client(client) as pinned_client:
        status = _public_status(url, pinned_client, "HEAD", resolver)
        if status in {405, 501}:
            status = _public_status(url, pinned_client, "GET", resolver)
        return 200 <= status < 400


def discover_jobs(sources: list[JobSource], ats: PublicATSClient) -> list[JobPosting]:
    postings = [posting for source in sources for posting in ats.fetch(source)]
    return deduplicate_postings(postings)
