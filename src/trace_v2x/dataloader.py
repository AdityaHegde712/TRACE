"""Picklable dataset wrapper and DataLoader builder for Windows multi-worker training."""

from __future__ import annotations

import pickle
from typing import Any

from trace_v2x.shims import apply_opencood_shims

DataLoader: Any = None


class PicklableDatasetWrapper:
    """Wrap an OpenCOOD dataset so Windows spawn workers lazily rebuild pre_processor."""

    def __init__(self, dataset: Any) -> None:
        self._dataset = dataset
        self._pre_processor_params = dataset.params["preprocess"]
        self._train = bool(dataset.train)

    def __len__(self) -> int:
        return len(self._dataset)

    def __getitem__(self, idx: int) -> Any:
        return self._dataset[idx]

    def collate_batch_train(self, batch: list[Any]) -> Any:
        """Delegate training batch collation to the wrapped dataset."""
        return self._dataset.collate_batch_train(batch)

    def collate_batch_test(self, batch: list[Any]) -> Any:
        """Delegate evaluation batch collation to the wrapped dataset."""
        return self._dataset.collate_batch_test(batch)

    def __getstate__(self) -> dict[str, Any]:
        # Strip unpicklable C++ spconv Point2VoxelCPU handle without mutating main process state.
        ds = self._dataset
        pre_processor = ds.pre_processor
        ds.pre_processor = None
        try:
            dataset_bytes = pickle.dumps(ds)
        finally:
            ds.pre_processor = pre_processor
        return {
            "dataset_bytes": dataset_bytes,
            "pre_processor_params": self._pre_processor_params,
            "train": self._train,
        }

    def __setstate__(self, state: dict[str, Any]) -> None:
        # Apply sys.path and NumPy/Matplotlib shims before unpickling opencood classes in worker.
        apply_opencood_shims()
        from opencood.data_utils.pre_processor import build_preprocessor

        self._pre_processor_params = state["pre_processor_params"]
        self._train = bool(state["train"])
        self._dataset = pickle.loads(state["dataset_bytes"])
        self._dataset.pre_processor = build_preprocessor(self._pre_processor_params, self._train)


def build_dataloader(
    dataset: Any,
    *,
    batch_size: int,
    num_workers: int = 4,
    shuffle: bool = False,
    drop_last: bool = False,
    pin_memory: bool = False,
    prefetch_factor: int = 2,
    collate_fn_name: str = "collate_batch_train",
    dataloader_cls: Any = None,
) -> Any:
    """Build a DataLoader with PicklableDatasetWrapper when num_workers > 0."""
    if num_workers < 0:
        raise ValueError(f"num_workers must be >= 0, got {num_workers}")

    loader_cls = dataloader_cls or DataLoader
    if loader_cls is None:
        from torch.utils.data import DataLoader as _TorchDataLoader

        loader_cls = _TorchDataLoader
    if num_workers == 0:
        return loader_cls(
            dataset,
            batch_size=batch_size,
            num_workers=0,
            collate_fn=getattr(dataset, collate_fn_name),
            shuffle=shuffle,
            pin_memory=pin_memory,
            drop_last=drop_last,
        )

    wrapped = dataset if isinstance(dataset, PicklableDatasetWrapper) else PicklableDatasetWrapper(dataset)
    return loader_cls(
        wrapped,
        batch_size=batch_size,
        num_workers=num_workers,
        persistent_workers=False,
        prefetch_factor=prefetch_factor,
        collate_fn=getattr(wrapped, collate_fn_name),
        shuffle=shuffle,
        pin_memory=pin_memory,
        drop_last=drop_last,
    )
