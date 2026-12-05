"""Tests for trace_v2x.dataloader."""

from __future__ import annotations

import pickle
import sys
from types import ModuleType
from typing import Any
from unittest.mock import patch

import pytest

torch = pytest.importorskip("torch")

from trace_v2x.dataloader import PicklableDatasetWrapper, build_dataloader


class _UnpicklablePreprocessor:
    """Fake preprocessor whose C++ handle cannot be pickled."""

    def __init__(self, marker: str = "built") -> None:
        self.marker = marker

    def __getstate__(self) -> dict[str, Any]:
        raise TypeError("cannot pickle 'Point2VoxelCPU' object")


class _PicklableDummyDataset:
    """Minimal picklable dataset mimicking OpenCOOD IntermediateFusionDataset."""

    def __init__(self, length: int = 4) -> None:
        self.params = {"preprocess": {"core_method": "SpVoxelPreprocessor"}}
        self.train = True
        self.pre_processor: Any = _UnpicklablePreprocessor("main")
        self._length = length

    def __len__(self) -> int:
        return self._length

    def __getitem__(self, idx: int) -> dict[str, int]:
        return {"idx": idx}

    def collate_batch_train(self, batch: list[dict[str, int]]) -> dict[str, list[int]]:
        return {"idxs": [item["idx"] for item in batch]}

    def collate_batch_test(self, batch: list[dict[str, int]]) -> dict[str, list[int]]:
        return {"test_idxs": [item["idx"] for item in batch]}


def test_picklable_dataset_wrapper_roundtrip_rebuilds_preprocessor() -> None:
    ds = _PicklableDummyDataset(length=5)
    original_pp = ds.pre_processor
    wrapper = PicklableDatasetWrapper(ds)

    assert len(wrapper) == 5
    assert wrapper[2] == {"idx": 2}
    assert wrapper.collate_batch_train([{"idx": 1}, {"idx": 3}]) == {"idxs": [1, 3]}

    raw_bytes = pickle.dumps(wrapper)
    # Main object's pre_processor must be preserved after pickling.
    assert ds.pre_processor is original_pp

    rebuilt_calls: list[tuple[dict[str, Any], bool]] = []

    def _fake_build_preprocessor(params: dict[str, Any], train: bool) -> _UnpicklablePreprocessor:
        rebuilt_calls.append((params, train))
        return _UnpicklablePreprocessor("worker")

    fake_pp_mod = ModuleType("opencood.data_utils.pre_processor")
    fake_pp_mod.build_preprocessor = _fake_build_preprocessor  # type: ignore[attr-defined]
    fake_du_mod = ModuleType("opencood.data_utils")
    fake_du_mod.pre_processor = fake_pp_mod  # type: ignore[attr-defined]
    fake_oc_mod = ModuleType("opencood")
    fake_oc_mod.data_utils = fake_du_mod  # type: ignore[attr-defined]

    with (
        patch("trace_v2x.dataloader.apply_opencood_shims") as mock_shims,
        patch.dict(
            sys.modules,
            {
                "opencood": fake_oc_mod,
                "opencood.data_utils": fake_du_mod,
                "opencood.data_utils.pre_processor": fake_pp_mod,
            },
        ),
    ):
        unpickled = pickle.loads(raw_bytes)

    mock_shims.assert_called_once()
    assert rebuilt_calls == [({"core_method": "SpVoxelPreprocessor"}, True)]
    assert isinstance(unpickled._dataset.pre_processor, _UnpicklablePreprocessor)
    assert unpickled._dataset.pre_processor.marker == "worker"
    assert len(unpickled) == 5


def test_build_dataloader_zero_workers_omits_multiprocess_kwargs() -> None:
    ds = _PicklableDummyDataset(length=4)
    captured: list[dict[str, Any]] = []

    def _fake_dataloader(dataset: Any, **kwargs: Any) -> dict[str, Any]:
        captured.append({"dataset": dataset, **kwargs})
        return captured[-1]

    with patch("trace_v2x.dataloader.DataLoader", side_effect=_fake_dataloader):
        loader = build_dataloader(ds, batch_size=1, num_workers=0, shuffle=True, drop_last=True)

    assert loader["dataset"] is ds
    assert loader["num_workers"] == 0
    assert loader["collate_fn"] == ds.collate_batch_train
    assert loader["shuffle"] is True
    assert loader["drop_last"] is True
    assert loader["pin_memory"] is False
    assert "persistent_workers" not in loader
    assert "prefetch_factor" not in loader


def test_build_dataloader_multi_workers_wraps_and_sets_non_persistent_prefetch() -> None:
    ds = _PicklableDummyDataset(length=4)
    captured: list[dict[str, Any]] = []

    def _fake_dataloader(dataset: Any, **kwargs: Any) -> dict[str, Any]:
        captured.append({"dataset": dataset, **kwargs})
        return captured[-1]

    with patch("trace_v2x.dataloader.DataLoader", side_effect=_fake_dataloader):
        loader = build_dataloader(ds, batch_size=2, num_workers=10, shuffle=False, drop_last=False)

    assert isinstance(loader["dataset"], PicklableDatasetWrapper)
    assert loader["dataset"]._dataset is ds
    assert loader["collate_fn"] == loader["dataset"].collate_batch_train
    assert loader["num_workers"] == 10
    assert loader["persistent_workers"] is False
    assert loader["prefetch_factor"] == 2
    assert loader["shuffle"] is False
    assert loader["drop_last"] is False
    assert loader["pin_memory"] is False


def test_build_dataloader_negative_workers_raises() -> None:
    ds = _PicklableDummyDataset(length=2)
    with pytest.raises(ValueError, match="num_workers"):
        build_dataloader(ds, batch_size=1, num_workers=-1)


def test_picklable_dataset_wrapper_delegates_collate_batch_test() -> None:
    ds = _PicklableDummyDataset(length=3)
    wrapper = PicklableDatasetWrapper(ds)
    assert wrapper.collate_batch_test([{"idx": 0}, {"idx": 2}]) == {"test_idxs": [0, 2]}


def test_build_dataloader_supports_collate_batch_test() -> None:
    ds = _PicklableDummyDataset(length=4)
    captured: list[dict[str, Any]] = []

    def _fake_dataloader(dataset: Any, **kwargs: Any) -> dict[str, Any]:
        captured.append({"dataset": dataset, **kwargs})
        return captured[-1]

    with patch("trace_v2x.dataloader.DataLoader", side_effect=_fake_dataloader):
        loader = build_dataloader(
            ds,
            batch_size=1,
            num_workers=8,
            shuffle=False,
            drop_last=False,
            collate_fn_name="collate_batch_test",
        )

    assert isinstance(loader["dataset"], PicklableDatasetWrapper)
    assert loader["collate_fn"] == loader["dataset"].collate_batch_test
    assert loader["num_workers"] == 8
    assert loader["persistent_workers"] is False
