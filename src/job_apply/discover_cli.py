"""Local command-line entry point for public job-role discovery."""

from __future__ import annotations

import argparse
import json

import httpx

from job_apply.discovery import deduplicate_postings, discover_url


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Extract schema.org JobPosting records from public HTTPS pages."
    )
    parser.add_argument("urls", nargs="+", help="Public company career or job URLs.")
    args = parser.parse_args()

    try:
        postings = deduplicate_postings(
            [posting for url in args.urls for posting in discover_url(url)]
        )
    except (ValueError, httpx.HTTPError, httpx.InvalidURL) as error:
        parser.error(str(error))
    print(json.dumps([posting.model_dump(mode="json") for posting in postings], indent=2))


if __name__ == "__main__":
    main()
