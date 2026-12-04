"""Validate the demo exporter/viewer interchange format using only stdlib."""

from __future__ import annotations

import base64
import binascii
import math
from typing import Any

SPLITS = ("default_towns", "culver_city")
OPERATING_POINTS = (
    "no_fusion",
    "late_fusion",
    "attfuse",
    "where2comm_0.01",
    "where2comm_0.05",
    "where2comm_0.10",
)


def _object(value: Any, path: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise ValueError(f"{path}: expected an object")  # noqa: TRY004 - schema contract
    return value


def _array(value: Any, path: str) -> list[Any]:
    if not isinstance(value, list):
        raise ValueError(f"{path}: expected an array")  # noqa: TRY004 - schema contract
    return value


def _required(value: dict[str, Any], key: str, path: str) -> Any:
    if key not in value:
        raise ValueError(f"{path}.{key}: required field is missing")
    return value[key]


def _text(value: Any, path: str) -> None:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{path}: expected a nonempty string")


def _number(
    value: Any,
    path: str,
    minimum: float | None = None,
    maximum: float | None = None,
) -> None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{path}: expected a finite number")  # noqa: TRY004 - schema contract
    try:
        finite = math.isfinite(value)
    except OverflowError:
        finite = False
    if not finite:
        raise ValueError(f"{path}: expected a finite number")
    if minimum is not None and value < minimum:
        raise ValueError(f"{path}: must be >= {minimum}")
    if maximum is not None and value > maximum:
        raise ValueError(f"{path}: must be <= {maximum}")


def _integer(value: Any, path: str) -> None:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ValueError(f"{path}: expected a nonnegative integer")


def _names(value: Any, expected: tuple[str, ...], path: str) -> None:
    names = _array(value, path)
    for index, name in enumerate(names):
        _text(name, f"{path}[{index}]")
    if len(names) != len(expected) or set(names) != set(expected):
        raise ValueError(f"{path}: expected exactly {', '.join(expected)}")


def _coordinates(value: Any, width: int, path: str, limit: int | None = None) -> None:
    rows = _array(value, path)
    if limit is not None and len(rows) > limit:
        raise ValueError(f"{path}: at most {limit} points per frame")
    for index, row in enumerate(rows):
        row_path = f"{path}[{index}]"
        coordinates = _array(row, row_path)
        if len(coordinates) != width:
            raise ValueError(f"{row_path}: expected {width} coordinates")
        for column, coordinate in enumerate(coordinates):
            _number(coordinate, f"{row_path}[{column}]")


def _camera(value: Any, path: str) -> None:
    if value is None:
        return
    prefix = "data:image/jpeg;base64,"
    if not isinstance(value, str) or not value.startswith(prefix):
        raise ValueError(
            f"{path}: expected null or a data:image/jpeg;base64,... string"
        )
    encoded = value[len(prefix) :]
    if not encoded:
        raise ValueError(f"{path}: JPEG base64 payload must not be empty")
    try:
        base64.b64decode(encoded, validate=True)
    except (ValueError, binascii.Error) as error:
        raise ValueError(f"{path}: invalid JPEG base64 payload") from error


def _heatmap(value: Any, path: str) -> None:
    rows = _array(value, path)
    width = None
    for index, row in enumerate(rows):
        row_path = f"{path}[{index}]"
        values = _array(row, row_path)
        if width is None:
            width = len(values)
        if not values or len(values) != width:
            raise ValueError(f"{row_path}: expected a rectangular nonempty heatmap row")
        for column, confidence in enumerate(values):
            _number(confidence, f"{row_path}[{column}]", 0, 1)


def _prediction(value: Any, path: str) -> None:
    prediction = _object(value, path)
    _coordinates(_required(prediction, "boxes", path), 5, f"{path}.boxes")
    _number(_required(prediction, "kb_per_frame", path), f"{path}.kb_per_frame", 0)
    if "conf_heatmap" in prediction:
        _heatmap(prediction["conf_heatmap"], f"{path}.conf_heatmap")


def _scenario(value: Any, path: str) -> None:
    scenario = _object(value, path)
    _text(_required(scenario, "scenario_id", path), f"{path}.scenario_id")
    frames = _array(_required(scenario, "frames", path), f"{path}.frames")
    if not frames:
        raise ValueError(f"{path}.frames: expected at least one frame")
    seen: set[int] = set()
    for index, frame_value in enumerate(frames):
        frame_path = f"{path}.frames[{index}]"
        frame = _object(frame_value, frame_path)
        frame_idx = _required(frame, "frame_idx", frame_path)
        _integer(frame_idx, f"{frame_path}.frame_idx")
        if frame_idx in seen:
            raise ValueError(
                f"{frame_path}.frame_idx: duplicate frame index {frame_idx}"
            )
        seen.add(frame_idx)
        _coordinates(
            _required(frame, "lidar_xy", frame_path), 2, f"{frame_path}.lidar_xy", 5000
        )
        _coordinates(
            _required(frame, "gt_boxes", frame_path), 5, f"{frame_path}.gt_boxes"
        )
        _camera(frame.get("camera0_b64"), f"{frame_path}.camera0_b64")
        predictions_path = f"{frame_path}.predictions"
        predictions = _object(
            _required(frame, "predictions", frame_path), predictions_path
        )
        for point in OPERATING_POINTS:
            _prediction(
                _required(predictions, point, predictions_path),
                f"{predictions_path}.{point}",
            )


def _metric_key(row: dict[str, Any], path: str) -> tuple[str, str]:
    split = _required(row, "split", path)
    if split not in SPLITS:
        raise ValueError(f"{path}.split: expected one of {SPLITS}")
    model = _required(row, "model", path)
    threshold = _required(row, "comm_thre", path)
    if model == "where2comm":
        _number(threshold, f"{path}.comm_thre")
        if threshold not in (0.01, 0.05, 0.10):
            raise ValueError(f"{path}.comm_thre: expected 0.01, 0.05 or 0.10")
        return split, f"where2comm_{threshold:.2f}"
    if model not in OPERATING_POINTS[:3]:
        raise ValueError(
            f"{path}.model: expected no_fusion, late_fusion, attfuse or where2comm"
        )
    if threshold is not None:
        raise ValueError(f"{path}.comm_thre: expected null for {model}")
    return split, model


def _metrics(value: Any) -> None:
    rows = _array(value, "$.pareto_metrics")
    seen: set[tuple[str, str]] = set()
    for index, row_value in enumerate(rows):
        path = f"$.pareto_metrics[{index}]"
        row = _object(row_value, path)
        key = _metric_key(row, path)
        if key in seen:
            raise ValueError(f"{path}: duplicate operating point {key}")
        seen.add(key)
        for name in ("ap_50", "ap_70"):
            _number(_required(row, name, path), f"{path}.{name}", 0, 1)
        _number(_required(row, "avg_kb_per_frame", path), f"{path}.avg_kb_per_frame", 0)
        _integer(_required(row, "num_samples", path), f"{path}.num_samples")
    for split in SPLITS:
        for point in OPERATING_POINTS:
            if (split, point) not in seen:
                raise ValueError(
                    f"$.pareto_metrics: missing operating point {split}/{point}"
                )


def validate_demo_data(data: Any) -> None:
    """Raise ValueError with a JSON field path when demo data is invalid.

    Accept the parsed JSON object, preserve it unchanged, and require all twelve
    split/operating-point metrics plus all six predictions on every frame.
    """
    root = _object(data, "$")
    metadata = _object(_required(root, "metadata", "$"), "$.metadata")
    _text(_required(metadata, "generated_at", "$.metadata"), "$.metadata.generated_at")
    _names(_required(metadata, "splits", "$.metadata"), SPLITS, "$.metadata.splits")
    _names(
        _required(metadata, "models", "$.metadata"),
        OPERATING_POINTS,
        "$.metadata.models",
    )
    _metrics(_required(root, "pareto_metrics", "$"))
    scenarios = _object(_required(root, "scenarios", "$"), "$.scenarios")
    for split in SPLITS:
        _scenario(_required(scenarios, split, "$.scenarios"), f"$.scenarios.{split}")
