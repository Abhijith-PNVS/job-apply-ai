import sys

import httpx
import pytest

from job_apply import discover_cli


def test_cli_reports_scraper_errors_without_traceback(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(sys, "argv", ["job-apply-discover", "https://missing.example/jobs"])
    monkeypatch.setattr(
        discover_cli,
        "discover_url",
        lambda url: (_ for _ in ()).throw(
            ValueError("Could not resolve host 'missing.example'. Check the URL.")
        ),
    )

    with pytest.raises(SystemExit) as error:
        discover_cli.main()

    assert error.value.code == 2
    stderr = capsys.readouterr().err
    assert "Could not resolve host 'missing.example'" in stderr
    assert "Traceback" not in stderr


def test_cli_reports_invalid_urls_without_traceback(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(sys, "argv", ["job-apply-discover", "https://example.com:bad/jobs"])
    monkeypatch.setattr(
        discover_cli,
        "discover_url",
        lambda url: (_ for _ in ()).throw(httpx.InvalidURL("Invalid port")),
    )

    with pytest.raises(SystemExit) as error:
        discover_cli.main()

    assert error.value.code == 2
    stderr = capsys.readouterr().err
    assert "Invalid port" in stderr
    assert "Traceback" not in stderr
