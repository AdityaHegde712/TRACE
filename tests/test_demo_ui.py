"""CPU-only Chromium checks for the standalone Track B inspector."""

import json
from collections.abc import Iterator
from pathlib import Path

import pytest
from playwright.sync_api import Browser, Page, expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]
VIEWER = ROOT / "src" / "trace_v2x" / "demo_ui" / "index.html"
SAMPLE = ROOT / "tests" / "fixtures" / "demo_sample.json"
DATA_SLOT = '<script type="application/json" id="demo-data"></script>'


def test_viewer_exposes_one_offline_data_slot() -> None:
    assert VIEWER.is_file(), "Track B viewer HTML is missing"
    assert VIEWER.read_text(encoding="utf-8").count(DATA_SLOT) == 1


@pytest.fixture(scope="module")
def browser() -> Iterator[Browser]:
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        yield browser
        browser.close()


@pytest.fixture
def page(browser: Browser) -> Iterator[Page]:
    page = browser.new_page(viewport={"width": 1440, "height": 900})
    yield page
    page.close()


def _open_bundle(page: Page, tmp_path: Path, *, data: str | None = None) -> list[str]:
    assert VIEWER.is_file(), "Track B viewer HTML is missing"
    html = VIEWER.read_text(encoding="utf-8")
    assert html.count(DATA_SLOT) == 1
    if data is not None:
        html = html.replace(DATA_SLOT, DATA_SLOT.replace("></script>", f">{data}</script>"))
    bundle = tmp_path / "index.html"
    bundle.write_text(html, encoding="utf-8")
    errors: list[str] = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.on("console", lambda message: errors.append(message.text) if message.type == "error" else None)
    page.goto(bundle.as_uri())
    return errors


@pytest.fixture
def demo(page: Page, tmp_path: Path) -> list[str]:
    return _open_bundle(page, tmp_path, data=SAMPLE.read_text(encoding="utf-8"))


def test_offline_bundle_loads_without_errors_or_overflow(page: Page, demo: list[str]) -> None:
    expect(page.get_by_role("heading", name="Collaborative Perception Inspector")).to_be_visible()
    for name in ("No-Fusion", "AttFuse", "Where2comm"):
        expect(page.get_by_role("img", name=f"{name} bird’s-eye view")).to_be_visible()
    assert page.locator("canvas").count() == 3
    assert page.evaluate("document.documentElement.scrollWidth === innerWidth")
    page.get_by_role("tab", name="Accuracy vs. Bandwidth").click()
    expect(page.get_by_test_id("pareto-chart").get_by_role("button")).to_have_count(3)
    expect(page.get_by_test_id("pareto-chart").get_by_role("img")).to_have_count(3)
    assert demo == []


def test_split_toggle_updates_scene_chart_and_meter(page: Page, demo: list[str]) -> None:
    expect(page.get_by_test_id("scenario")).to_have_text("mock-default_towns")
    expect(page.get_by_test_id("selected-ap")).to_have_text("73.00%")
    page.get_by_role("button", name="Culver City").click()
    expect(page.get_by_test_id("scenario")).to_have_text("mock-culver_city")
    expect(page.get_by_test_id("selected-ap")).to_have_text("68.00%")
    expect(page.get_by_test_id("frame-payload")).to_have_text("1,220 KB/frame")
    expect(page.get_by_role("button", name="Culver City")).to_have_attribute("aria-pressed", "true")
    assert demo == []


def test_threshold_buttons_and_pareto_points_share_selection(page: Page, demo: list[str]) -> None:
    expect(page.get_by_test_id("frame-payload")).to_have_text("1,200 KB/frame")
    page.get_by_role("button", name="0.01", exact=True).click()
    expect(page.get_by_test_id("frame-payload")).to_have_text("2,200 KB/frame")
    page.get_by_role("tab", name="Accuracy vs. Bandwidth").click()
    point = page.get_by_role("button", name="Where2comm 0.10", exact=False)
    point.click()
    page.get_by_role("tab", name="Scene Inspector").click()
    expect(page.get_by_role("button", name="0.10", exact=True)).to_have_attribute("aria-pressed", "true")
    expect(page.get_by_test_id("frame-payload")).to_have_text("600 KB/frame")
    expect(page.get_by_test_id("selected-ap")).to_have_text("69.00%")
    assert demo == []


def test_frame_scrubber_updates_canvas_but_leaves_aggregate_ap_unchanged(
    page: Page, demo: list[str]
) -> None:
    canvas = page.get_by_role("img", name="Where2comm bird’s-eye view")
    before = canvas.evaluate("(canvas) => canvas.toDataURL()")
    page.get_by_role("slider", name="Frame").press("End")
    expect(page.get_by_test_id("frame-index")).to_have_text("02 / 02")
    expect(page.get_by_test_id("frame-payload")).to_have_text("1,217 KB/frame")
    expect(page.get_by_test_id("selected-ap")).to_have_text("73.00%")
    assert canvas.evaluate("(canvas) => canvas.toDataURL()") != before
    assert demo == []


def test_heatmap_only_changes_where2comm_view(page: Page, demo: list[str]) -> None:
    canvases = page.locator("canvas")
    image_data = "(canvases) => canvases.map(canvas => canvas.toDataURL())"
    before = canvases.evaluate_all(image_data)
    page.get_by_role("checkbox", name="Confidence heatmap").uncheck()
    after = canvases.evaluate_all(image_data)
    assert before[:2] == after[:2]
    assert before[2] != after[2]
    assert demo == []


def test_play_pause_advances_then_holds_frame(page: Page, demo: list[str]) -> None:
    page.clock.install()
    page.get_by_role("button", name="Play", exact=True).click()
    page.clock.fast_forward(800)
    expect(page.get_by_test_id("frame-index")).to_have_text("02 / 02")
    page.get_by_role("button", name="Pause", exact=True).click()
    page.clock.fast_forward(1500)
    expect(page.get_by_test_id("frame-index")).to_have_text("02 / 02")
    assert demo == []


def test_bare_viewer_accepts_local_data_without_mock_fallback(page: Page, tmp_path: Path) -> None:
    errors = _open_bundle(page, tmp_path)
    expect(page.get_by_role("status")).to_have_text("Choose a demo_data.json export to begin.")
    expect(page.get_by_test_id("pareto-chart").get_by_role("button")).to_have_count(0)
    page.get_by_label("Open demo data").set_input_files(SAMPLE)
    expect(page.get_by_test_id("scenario")).to_have_text("mock-default_towns")
    assert errors == []


def test_invalid_data_displays_actionable_status(page: Page, tmp_path: Path) -> None:
    errors = _open_bundle(page, tmp_path, data='{"scenarios":{}}')
    expect(page.get_by_role("status")).to_contain_text("Could not load demo data")
    expect(page.get_by_label("Open demo data")).to_be_enabled()
    assert errors == []


def test_front_camera_follows_scrubber_and_clears_on_missing_image(
    page: Page, tmp_path: Path
) -> None:
    sample = json.loads(SAMPLE.read_text(encoding="utf-8"))
    assert all(
        frame["camera0_b64"] is None
        for scenario in sample["scenarios"].values()
        for frame in scenario["frames"]
    )
    images = page.evaluate(
        """() => ["#069", "#960"].map(color => {
            const canvas = document.createElement("canvas");
            canvas.width = 480;
            canvas.height = 270;
            const context = canvas.getContext("2d");
            context.fillStyle = color;
            context.fillRect(0, 0, 480, 270);
            return canvas.toDataURL("image/jpeg");
        })"""
    )
    for frame, image in zip(sample["scenarios"]["default_towns"]["frames"], images, strict=True):
        frame["camera0_b64"] = image
    errors = _open_bundle(page, tmp_path, data=json.dumps(sample))
    image = page.get_by_alt_text("Ego front-camera view", exact=True)
    fallback = page.get_by_text("No front-camera image for this frame.")
    expect(image).to_be_visible()
    assert image.get_attribute("src") == images[0]
    page.wait_for_function("() => document.getElementById('front-camera').naturalWidth === 480")
    page.get_by_role("slider", name="Frame").press("End")
    expect(image).to_have_attribute("src", images[1])
    expect(fallback).to_be_hidden()
    page.get_by_role("button", name="Culver City").click()
    expect(image).to_be_hidden()
    assert image.get_attribute("src") is None
    expect(fallback).to_be_visible()
    assert errors == []


def test_each_birds_eye_canvas_draws_concentric_range_rings(
    page: Page, tmp_path: Path
) -> None:
    page.add_init_script(
        """(() => {
            window.ringObservations = {};
            const original = CanvasRenderingContext2D.prototype.arc;
            CanvasRenderingContext2D.prototype.arc = function (...args) {
                if (!this.canvas.id) return original.apply(this, args);
                const records = window.ringObservations[this.canvas.id] ||= [];
                records.push(args.slice(0, 3));
                return original.apply(this, args);
            };
        })()"""
    )
    errors = _open_bundle(page, tmp_path, data=SAMPLE.read_text(encoding="utf-8"))
    for name in ("No-Fusion", "AttFuse", "Where2comm"):
        canvas = page.get_by_role("img", name=f"{name} bird’s-eye view")
        rings = page.evaluate(
            "(id) => window.ringObservations[id] || []", canvas.get_attribute("id")
        )
        assert len({tuple(ring[:2]) for ring in rings}) == 1, f"{name}: no shared ego center"
        radii = {radius for _, _, radius in rings}
        assert len(radii) >= 3 and min(radii) > 0, f"{name}: missing range rings"
    assert errors == []


def test_layout_v2_tabs_switch_between_scene_and_pareto(page: Page, demo: list[str]) -> None:
    scene_tab = page.get_by_role("tab", name="Scene Inspector")
    pareto_tab = page.get_by_role("tab", name="Accuracy vs. Bandwidth")
    expect(scene_tab).to_have_attribute("aria-selected", "true")
    expect(pareto_tab).to_have_attribute("aria-selected", "false")
    expect(page.locator("#tab-scene")).to_be_visible()
    expect(page.locator("#tab-pareto")).to_be_hidden()

    pareto_tab.click()
    expect(pareto_tab).to_have_attribute("aria-selected", "true")
    expect(page.locator("#tab-pareto")).to_be_visible()
    expect(page.locator("#tab-scene")).to_be_hidden()

    scene_tab.click()
    expect(scene_tab).to_have_attribute("aria-selected", "true")
    expect(page.locator("#tab-scene")).to_be_visible()
    assert demo == []


def test_layout_v2_two_by_three_grid_and_recovery_summary(page: Page, demo: list[str]) -> None:
    grid_cols = page.locator(".scene-grid").evaluate(
        "(el) => getComputedStyle(el).gridTemplateColumns.split(' ').length"
    )
    assert grid_cols == 3
    expect(page.get_by_role("heading", name="Legend & Recovery Summary")).to_be_visible()
    expect(page.get_by_role("heading", name="Ego Front Camera")).to_be_visible()
    expect(page.get_by_role("heading", name="Selected Operating Point")).to_be_visible()
    expect(page.get_by_test_id("bandwidth-reduction")).to_contain_text("% less")
    assert demo == []


def test_layout_v2_zoom_toggle_updates_bev_canvases(page: Page, demo: list[str]) -> None:
    zoom_btn = page.get_by_role("button", name="Zoom 150m", exact=True)
    full_btn = page.get_by_role("button", name="Full 280m", exact=True)
    expect(zoom_btn).to_have_attribute("aria-pressed", "true")
    expect(full_btn).to_have_attribute("aria-pressed", "false")

    canvases = page.locator("canvas")
    before = canvases.evaluate_all("(cs) => cs.map(c => c.toDataURL())")
    full_btn.click()
    expect(full_btn).to_have_attribute("aria-pressed", "true")
    expect(zoom_btn).to_have_attribute("aria-pressed", "false")
    after = canvases.evaluate_all("(cs) => cs.map(c => c.toDataURL())")
    assert all(b != a for b, a in zip(before, after, strict=True))
    assert demo == []


def test_layout_v2_pareto_y_axis_50_to_85_percent(page: Page, demo: list[str]) -> None:
    page.get_by_role("tab", name="Accuracy vs. Bandwidth").click()
    labels = page.get_by_test_id("pareto-chart").locator("text").all_text_contents()
    for tick in ("50%", "60%", "70%", "80%", "85%"):
        assert tick in labels
    for excluded in ("0%", "25%", "100%"):
        assert excluded not in labels
    assert demo == []


def test_layout_v2_tab3_system_and_validation(page: Page, demo: list[str]) -> None:
    system_tab = page.get_by_role("tab", name="System & Validation")
    system_tab.click()
    expect(system_tab).to_have_attribute("aria-selected", "true")
    expect(page.locator("#tab-system")).to_be_visible()
    expect(page.locator("#tab-scene")).to_be_hidden()
    expect(page.locator("#tab-pareto")).to_be_hidden()
    assert page.evaluate("document.documentElement.scrollWidth === innerWidth")

    expect(page.get_by_test_id("schema-status")).to_have_text("Valid")
    expect(page.get_by_test_id("bundle-splits")).to_contain_text("default_towns, culver_city")
    expect(page.get_by_test_id("bundle-frames")).to_have_text("4")
    expect(page.get_by_test_id("bundle-ops")).to_have_text("6")
    expect(page.get_by_role("heading", name="3-Track Engineering Architecture")).to_be_visible()
    expect(page.get_by_role("heading", name="OPV2V Dataset & Baseline Config Parity")).to_be_visible()
    expect(page.get_by_role("heading", name="CMPE 295B Research Gap Roadmap")).to_be_visible()
    assert demo == []
