import socket

import httpx
import pytest

from job_apply.discovery import (
    ATSProvider,
    JobPosting,
    JobSource,
    PublicATSClient,
    PublicJobPageScraper,
    _resolve_public_addresses,
    deduplicate_postings,
    discover_url,
    is_posting_live,
    source_from_url,
)


def test_greenhouse_and_lever_public_sources_are_parsed() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if "greenhouse" in request.url.host:
            return httpx.Response(
                200,
                json={
                    "jobs": [
                        {
                            "id": 1,
                            "title": "Platform Engineer",
                            "location": {"name": "Remote"},
                            "absolute_url": "https://example.com/jobs/1",
                            "content": "Required: Python",
                        }
                    ]
                },
            )
        return httpx.Response(
            200,
            json=[
                {
                    "id": "abc",
                    "text": "Platform Engineer",
                    "categories": {"location": "Remote"},
                    "hostedUrl": "https://example.com/jobs/1?source=lever",
                    "descriptionPlain": "Required: Python and Azure",
                }
            ],
        )

    client = httpx.Client(transport=httpx.MockTransport(handler))
    ats = PublicATSClient(client)
    greenhouse = ats.fetch(
        JobSource(provider=ATSProvider.GREENHOUSE, board_token="acme", company="Acme")
    )
    lever = ats.fetch(
        JobSource(provider=ATSProvider.LEVER, board_token="acme", company="Acme")
    )

    assert greenhouse[0].source_id == "1"
    assert greenhouse[0].description == "Required: Python"
    assert lever[0].source_id == "abc"


def test_public_ats_board_urls_are_detected() -> None:
    greenhouse = source_from_url("https://job-boards.greenhouse.io/anthropic")
    lever = source_from_url("https://jobs.lever.co/example-company/open-role")

    assert greenhouse == JobSource(
        provider=ATSProvider.GREENHOUSE,
        board_token="anthropic",
        company="Anthropic",
    )
    assert lever == JobSource(
        provider=ATSProvider.LEVER,
        board_token="example-company",
        company="Example Company",
    )
    assert source_from_url("https://careers.example.org/jobs") is None


def test_discover_url_prefers_public_ats_api() -> None:
    source = source_from_url("https://job-boards.greenhouse.io/anthropic")
    expected = JobPosting(
        source=ATSProvider.GREENHOUSE,
        source_id="1",
        source_ids=["greenhouse:1"],
        company="Anthropic",
        title="AI Engineer",
        url="https://job-boards.greenhouse.io/anthropic/jobs/1",
    )

    class FakeATS:
        def fetch(self, actual: JobSource) -> list[JobPosting]:
            assert actual == source
            return [expected]

    class FailingScraper:
        def fetch(self, url: str) -> list[JobPosting]:
            raise AssertionError("structured scraper should not run")

    assert discover_url(
        "https://job-boards.greenhouse.io/anthropic",
        ats=FakeATS(),  # type: ignore[arg-type]
        scraper=FailingScraper(),  # type: ignore[arg-type]
    ) == [expected]


def test_dedup_merges_sources_and_keeps_richer_description() -> None:
    postings = [
        JobPosting(
            source=ATSProvider.GREENHOUSE,
            source_id="1",
            source_ids=["greenhouse:1"],
            company="Acme",
            title="Platform Engineer",
            location="Remote",
            url="https://example.com/jobs/1",
            description="Python",
        ),
        JobPosting(
            source=ATSProvider.LEVER,
            source_id="abc",
            source_ids=["lever:abc"],
            company="ACME",
            title="Platform Engineer",
            location="Remote",
            url="https://example.com/jobs/1?source=lever",
            description="Python and Azure production services",
        ),
    ]

    result = deduplicate_postings(postings)

    assert len(result) == 1
    assert result[0].source_ids == ["greenhouse:1", "lever:abc"]
    assert result[0].description == "Python and Azure production services"


def test_liveness_falls_back_to_get_when_head_is_not_supported() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(405 if request.method == "HEAD" else 200)

    client = httpx.Client(transport=httpx.MockTransport(handler))

    assert is_posting_live(
        "https://example.com/job",
        client,
        resolver=lambda host: ["93.184.216.34"],
    )


def test_liveness_revalidates_redirect_targets() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            302,
            headers={"location": "http://127.0.0.1/admin"},
            request=request,
        )

    client = httpx.Client(transport=httpx.MockTransport(handler))

    with pytest.raises(ValueError, match="public HTTPS"):
        is_posting_live(
            "https://jobs.example.com/role",
            client,
            resolver=lambda host: ["93.184.216.34"],
        )


def test_structured_job_page_is_scraped_without_browser_automation() -> None:
    html = """
    <html><head><script type="application/ld+json">
    {
      "@context": "https://schema.org",
      "@type": "JobPosting",
      "identifier": {"value": "role-42"},
      "title": "Senior AI Engineer",
      "description": "<p>Build safe agent workflows.</p>",
      "datePosted": "2026-11-20",
      "hiringOrganization": {"name": "Acme"},
      "jobLocation": {"address": {
        "addressLocality": "Seattle",
        "addressRegion": "WA",
        "addressCountry": "US"
      }},
      "url": "/careers/role-42"
    }
    </script></head></html>
    """
    client = httpx.Client(
        transport=httpx.MockTransport(
            lambda request: httpx.Response(
                200,
                headers={"content-type": "text/html; charset=utf-8"},
                text=html,
                request=request,
            )
        )
    )
    scraper = PublicJobPageScraper(client, resolver=lambda host: ["93.184.216.34"])

    result = scraper.fetch("https://jobs.example.com/careers")

    assert len(result) == 1
    assert result[0].source is ATSProvider.STRUCTURED_WEB
    assert result[0].source_id == "role-42"
    assert result[0].description == "Build safe agent workflows."
    assert result[0].location == "Seattle, WA, US"
    assert result[0].url == "https://jobs.example.com/careers/role-42"


def test_structured_scraper_handles_type_arrays_and_list_items() -> None:
    html = """
    <script type="application/ld+json">
    {"@type": "ItemList", "itemListElement": [{"@type": "ListItem", "item": {
      "@type": ["Thing", "JobPosting"],
      "identifier": "role-7",
      "title": "Platform Engineer",
      "hiringOrganization": {"name": "Acme"},
      "url": "/roles/7"
    }}]}
    </script>
    """
    client = httpx.Client(transport=httpx.MockTransport(
        lambda request: httpx.Response(
            200,
            headers={"content-type": "text/html"},
            text=html,
            request=request,
        )
    ))
    scraper = PublicJobPageScraper(client, resolver=lambda host: ["93.184.216.34"])

    result = scraper.fetch("https://jobs.example.com/careers")

    assert len(result) == 1
    assert result[0].source_id == "role-7"


def test_structured_scraper_connects_to_the_validated_address() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.host == "93.184.216.34"
        assert request.headers["host"] == "jobs.example.com"
        assert request.headers["connection"] == "close"
        assert request.extensions["sni_hostname"] == "jobs.example.com"
        return httpx.Response(
            200,
            headers={"content-type": "text/html"},
            text="<html></html>",
            request=request,
        )

    client = httpx.Client(transport=httpx.MockTransport(handler))
    scraper = PublicJobPageScraper(client, resolver=lambda host: ["93.184.216.34"])

    assert scraper.fetch("https://jobs.example.com/careers") == []


def test_dns_lookup_failure_has_an_actionable_error(monkeypatch: pytest.MonkeyPatch) -> None:
    def fail_lookup(*args, **kwargs):
        raise socket.gaierror(11001, "getaddrinfo failed")

    monkeypatch.setattr(socket, "getaddrinfo", fail_lookup)

    with pytest.raises(ValueError, match="Could not resolve host 'missing.example'"):
        _resolve_public_addresses("missing.example")


def test_structured_scraper_blocks_private_hosts_before_request() -> None:
    client = httpx.Client(
        transport=httpx.MockTransport(
            lambda request: (_ for _ in ()).throw(AssertionError("request should not run"))
        )
    )
    scraper = PublicJobPageScraper(client, resolver=lambda host: ["127.0.0.1"])

    try:
        scraper.fetch("https://internal.example/jobs")
    except ValueError as error:
        assert "private" in str(error)
    else:
        raise AssertionError("private host was not rejected")


def test_structured_scraper_revalidates_redirect_targets() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            302,
            headers={"location": "https://private.example/jobs"},
            request=request,
        )

    client = httpx.Client(transport=httpx.MockTransport(handler))
    scraper = PublicJobPageScraper(
        client,
        resolver=lambda host: ["127.0.0.1"] if host == "private.example" else ["93.184.216.34"],
    )

    try:
        scraper.fetch("https://jobs.example.com/careers")
    except ValueError as error:
        assert "private" in str(error)
    else:
        raise AssertionError("private redirect target was not rejected")
