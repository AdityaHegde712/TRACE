"""Offline packaging, headless CLI and local HTTP integration tests."""

import json
import os
import queue
import subprocess
import sys
import threading
from html.parser import HTMLParser
from pathlib import Path
from urllib.request import urlopen

import pytest

from trace_v2x.demo_serve import bundle_demo_html, main, serve_demo

ROOT = Path(__file__).resolve().parents[1]
VIEWER = ROOT / "src" / "trace_v2x" / "demo_ui" / "index.html"
SCRIPT = ROOT / "src" / "trace_v2x" / "demo_serve.py"
SAMPLE = ROOT / "tests" / "fixtures" / "demo_sample.json"
SLOT = '<script type="application/json" id="demo-data"></script>'


class EmbeddedData(HTMLParser):
    def __init__(self, html: str) -> None:
        super().__init__()
        self.in_data = False
        self.payload = ""
        self.scripts = 0
        self.feed(html)

    def handle_starttag(self, tag: str, attrs: list) -> None:
        if tag == "script":
            self.scripts += 1
            self.in_data = dict(attrs).get("id") == "demo-data"

    def handle_endtag(self, tag: str) -> None:
        if tag == "script":
            self.in_data = False

    def handle_data(self, data: str) -> None:
        if self.in_data:
            self.payload += data


def test_bundle_roundtrips_json_and_is_reproducible(tmp_path: Path) -> None:
    first = tmp_path / "first" / "index.html"
    second = tmp_path / "second.html"
    assert bundle_demo_html(VIEWER, SAMPLE, first) == first
    bundle_demo_html(VIEWER, SAMPLE, second)
    assert first.read_bytes() == second.read_bytes()
    assert b"\r\n" not in first.read_bytes()
    parsed = EmbeddedData(first.read_text(encoding="utf-8"))
    assert json.loads(parsed.payload) == json.loads(SAMPLE.read_text(encoding="utf-8"))
    assert parsed.scripts == 2


def test_escape_script_endings_and_preserve_unicode(tmp_path: Path) -> None:
    data = json.loads(SAMPLE.read_text(encoding="utf-8"))
    attack = "</ScRiPt><script>window.injected=true</script><!-- <script> café & >"
    data["scenarios"]["default_towns"]["scenario_id"] = attack
    source = tmp_path / "data.json"
    source.write_text(json.dumps(data), encoding="utf-8")
    output = tmp_path / "index.html"
    bundle_demo_html(VIEWER, source, output)
    parsed = EmbeddedData(output.read_text(encoding="utf-8"))
    assert parsed.scripts == 2
    assert "<" not in parsed.payload
    assert json.loads(parsed.payload) == data


@pytest.mark.parametrize(
    "html", ["<html></html>", SLOT + SLOT, SLOT.replace("></script>", ">{} </script>")]
)
def test_rejects_missing_ambiguous_or_filled_slot(tmp_path: Path, html: str) -> None:
    template = tmp_path / "template.html"
    template.write_text(html, encoding="utf-8")
    output = tmp_path / "index.html"
    with pytest.raises(ValueError, match="demo-data"):
        bundle_demo_html(template, SAMPLE, output)
    assert not output.exists()


@pytest.mark.parametrize("raw", ['{"scenarios": {}}', '{"broken":', "[]"])
def test_invalid_data_does_not_overwrite_output(tmp_path: Path, raw: str) -> None:
    source = tmp_path / "data.json"
    source.write_text(raw, encoding="utf-8")
    output = tmp_path / "index.html"
    output.write_text("keep me", encoding="utf-8")
    with pytest.raises(ValueError):
        bundle_demo_html(VIEWER, source, output)
    assert output.read_text(encoding="utf-8") == "keep me"


def test_cli_check_is_stdlib_only_and_does_not_create_output(tmp_path: Path) -> None:
    output = tmp_path / "not-created"
    result = subprocess.run(
        check=False,
        args=[
            sys.executable,
            "-S",
            str(SCRIPT),
            "--data",
            str(SAMPLE),
            "--out-dir",
            str(output),
            "--check",
        ],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        timeout=15,
    )
    assert result.returncode == 0, result.stderr
    assert "Check passed" in result.stdout
    assert not output.exists()


def test_check_never_starts_server(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def unexpected_server(*args: object, **kwargs: object) -> None:
        pytest.fail("--check must not bind a socket")

    monkeypatch.setattr("trace_v2x.demo_serve.serve_demo", unexpected_server)
    assert main(["--data", str(SAMPLE), "--out-dir", str(tmp_path), "--check"]) == 0


def test_cli_invalid_schema_has_nonzero_exit_and_field_path(tmp_path: Path) -> None:
    source = tmp_path / "invalid.json"
    source.write_text("{}", encoding="utf-8")
    result = subprocess.run(
        check=False,
        args=[sys.executable, "-S", str(SCRIPT), "--data", str(source), "--check"],
        capture_output=True,
        text=True,
        timeout=15,
    )
    assert result.returncode != 0
    assert "$.metadata" in result.stderr
    assert "Traceback" not in result.stderr


def test_bundle_only_writes_artifact_and_returns(tmp_path: Path) -> None:
    result = subprocess.run(
        check=False,
        args=[
            sys.executable,
            "-S",
            str(SCRIPT),
            "--data",
            str(SAMPLE),
            "--out-dir",
            str(tmp_path),
            "--bundle-only",
        ],
        capture_output=True,
        text=True,
        timeout=15,
    )
    assert result.returncode == 0, result.stderr
    assert json.loads(
        EmbeddedData((tmp_path / "index.html").read_text(encoding="utf-8")).payload
    )


def test_server_rejects_missing_bundle_without_changing_cwd(tmp_path: Path) -> None:
    before = Path.cwd()
    with pytest.raises(ValueError, match="index.html"):
        serve_demo(tmp_path)
    assert Path.cwd() == before


def test_server_serves_bundle_over_localhost(tmp_path: Path) -> None:
    bundle_demo_html(VIEWER, SAMPLE, tmp_path / "index.html")
    code = (
        "from pathlib import Path; from trace_v2x.demo_serve import serve_demo; "
        f"serve_demo(Path({str(tmp_path)!r}), port=0)"
    )
    process = subprocess.Popen(
        [sys.executable, "-u", "-c", code],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    lines: queue.Queue = queue.Queue()
    reader = threading.Thread(
        target=lambda: lines.put(process.stdout.readline()), daemon=True
    )
    reader.start()
    try:
        line = lines.get(timeout=20)
        assert line.startswith("Serving http://127.0.0.1:"), line
        url = line.strip().removeprefix("Serving ")
        with urlopen(url, timeout=5) as response:
            assert response.status == 200
            assert response.read() == (tmp_path / "index.html").read_bytes()
    finally:
        process.terminate()
        process.communicate(timeout=10)
        reader.join(timeout=2)


def test_bundle_runs_offline_in_existing_viewer(tmp_path: Path) -> None:
    from playwright.sync_api import expect, sync_playwright

    output = bundle_demo_html(VIEWER, SAMPLE, tmp_path / "index.html")
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        try:
            page = browser.new_page()
            errors: list[str] = []
            requests: list[str] = []
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.on("request", lambda request: requests.append(request.url))
            page.goto(output.as_uri())
            expect(page.get_by_test_id("scenario")).to_have_text("mock-default_towns")
            page.get_by_role("button", name="Culver City").click()
            expect(page.get_by_test_id("scenario")).to_have_text("mock-culver_city")
            assert errors == []
            assert requests == [output.as_uri()]
        finally:
            browser.close()


def test_module_imports_do_not_load_gpu_libraries_in_direct_script_mode(
    tmp_path: Path,
) -> None:
    code = (
        "import runpy, sys; "
        f"sys.path.insert(0, {str(SCRIPT.parent)!r}); "
        f"runpy.run_path({str(SCRIPT)!r}, run_name='test_import'); "
        "assert not {'torch', 'spconv', 'opencood', 'numpy', 'matplotlib'} & sys.modules.keys()"
    )
    result = subprocess.run(
        check=False,
        args=[sys.executable, "-S", "-c", code],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        timeout=15,
        env=os.environ.copy(),
    )
    assert result.returncode == 0, result.stderr
