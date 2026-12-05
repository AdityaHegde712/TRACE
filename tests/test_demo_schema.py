"""Track C validation against the shared exporter/viewer fixture."""

import copy
import json
import re
from pathlib import Path

import pytest

from trace_v2x.demo_schema import validate_demo_data

SAMPLE = Path(__file__).parent / "fixtures" / "demo_sample.json"
FRAME = ("scenarios", "default_towns", "frames", 0)
PREDICTION = (*FRAME, "predictions", "where2comm_0.05")


@pytest.fixture
def data() -> dict:
    return json.loads(SAMPLE.read_text(encoding="utf-8"))


def field_path(keys: tuple) -> str:
    return "$" + "".join(
        f"[{key}]" if isinstance(key, int) else f".{key}" for key in keys
    )


def test_accepts_shared_fixture_without_mutating_it(data: dict) -> None:
    original = copy.deepcopy(data)
    validate_demo_data(data)
    assert data == original


@pytest.mark.parametrize("camera", [None, "data:image/jpeg;base64,/9j/2Q=="])
def test_accepts_optional_camera_and_empty_detections(
    data: dict, camera: str | None
) -> None:
    frame = data["scenarios"]["default_towns"]["frames"][0]
    frame["camera0_b64"] = camera
    frame["lidar_xy"] = []
    frame["gt_boxes"] = []
    frame["predictions"]["no_fusion"]["boxes"] = []
    validate_demo_data(data)
    del frame["camera0_b64"]
    validate_demo_data(data)


def test_accepts_metric_boundaries_and_5000_lidar_points(data: dict) -> None:
    data["pareto_metrics"][0].update(ap_50=0, ap_70=1, avg_kb_per_frame=0)
    data["scenarios"]["default_towns"]["frames"][0]["lidar_xy"] = [[0, 0]] * 5000
    validate_demo_data(data)


@pytest.mark.parametrize(
    ("keys", "value"),
    [
        ((), None),
        (("metadata",), []),
        (("metadata", "splits"), ["default_towns"]),
        (("metadata", "models"), ["no_fusion"]),
        (("metadata", "generated_at"), 12),
        (("scenarios",), []),
        (("scenarios", "default_towns"), None),
        (("scenarios", "default_towns", "scenario_id"), ""),
        (("scenarios", "default_towns", "frames"), []),
        (FRAME, None),
        ((*FRAME, "frame_idx"), -1),
        ((*FRAME, "frame_idx"), True),
        ((*FRAME, "lidar_xy"), [[0, 0]] * 5001),
        ((*FRAME, "lidar_xy", 0), [0]),
        ((*FRAME, "lidar_xy", 0, 0), float("inf")),
        ((*FRAME, "gt_boxes", 0), [0, 0, 1, 1]),
        ((*FRAME, "gt_boxes", 0, 4), float("nan")),
        ((*FRAME, "camera0_b64"), 42),
        ((*FRAME, "camera0_b64"), "https://example.com/image.jpg"),
        ((*FRAME, "camera0_b64"), "data:image/png;base64,AAAA"),
        ((*FRAME, "camera0_b64"), "data:image/jpeg;base64,???"),
        ((*FRAME, "predictions"), []),
        (PREDICTION, None),
        ((*PREDICTION, "boxes", 0), [0, 1]),
        ((*PREDICTION, "kb_per_frame"), -1),
        ((*PREDICTION, "kb_per_frame"), float("inf")),
        ((*PREDICTION, "conf_heatmap"), [[0.2], [0.1, 0.3]]),
        ((*PREDICTION, "conf_heatmap", 0, 0), 1.1),
        (("pareto_metrics",), {}),
        (("pareto_metrics", 0), None),
        (("pareto_metrics", 0, "split"), "unknown"),
        (("pareto_metrics", 0, "model"), "unknown"),
        (("pareto_metrics", 0, "comm_thre"), 0.1),
        (("pareto_metrics", 3, "comm_thre"), 0.03),
        (("pareto_metrics", 0, "ap_50"), -0.1),
        (("pareto_metrics", 0, "ap_70"), 1.1),
        (("pareto_metrics", 0, "ap_50"), float("nan")),
        (("pareto_metrics", 0, "ap_70"), float("inf")),
        (("pareto_metrics", 0, "ap_50"), True),
        (("pareto_metrics", 0, "ap_50"), "0.5"),
        (("pareto_metrics", 0, "avg_kb_per_frame"), -1),
        (("pareto_metrics", 0, "avg_kb_per_frame"), float("inf")),
        (("pareto_metrics", 0, "num_samples"), -1),
    ],
)
def test_rejects_invalid_values_with_field_path(
    data: dict, keys: tuple, value: object
) -> None:
    if not keys:
        data = value
    else:
        parent = data
        for key in keys[:-1]:
            parent = parent[key]
        parent[keys[-1]] = value
    with pytest.raises(ValueError, match=re.escape(field_path(keys))):
        validate_demo_data(data)


@pytest.mark.parametrize(
    "keys",
    [
        ("metadata",),
        ("scenarios", "culver_city"),
        ("pareto_metrics",),
        (*FRAME, "lidar_xy"),
        (*FRAME, "gt_boxes"),
        (*FRAME, "predictions", "late_fusion"),
        (*PREDICTION, "kb_per_frame"),
        ("pareto_metrics", 0, "ap_50"),
        ("pareto_metrics", 0, "comm_thre"),
    ],
)
def test_rejects_missing_required_fields(data: dict, keys: tuple) -> None:
    parent = data
    for key in keys[:-1]:
        parent = parent[key]
    del parent[keys[-1]]
    with pytest.raises(ValueError, match=re.escape(field_path(keys))):
        validate_demo_data(data)


def test_rejects_missing_operating_point_per_split(data: dict) -> None:
    data["pareto_metrics"].pop()
    with pytest.raises(
        ValueError, match=r"pareto_metrics.*culver_city.*where2comm_0.10"
    ):
        validate_demo_data(data)


def test_rejects_duplicate_metric_in_place_of_missing_point(data: dict) -> None:
    data["pareto_metrics"][-1] = copy.deepcopy(data["pareto_metrics"][0])
    with pytest.raises(ValueError, match=r"pareto_metrics\[11\].*duplicate"):
        validate_demo_data(data)


def test_rejects_duplicate_frame_indices(data: dict) -> None:
    data["scenarios"]["default_towns"]["frames"][1]["frame_idx"] = 0
    with pytest.raises(ValueError, match=r"frames\[1\].frame_idx.*duplicate"):
        validate_demo_data(data)
