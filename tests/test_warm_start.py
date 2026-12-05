"""Tests for trace_v2x.warm_start."""

from __future__ import annotations

import pytest

torch = pytest.importorskip("torch")

from trace_v2x.warm_start import transfer_backbone_weights


def test_transfer_backbone_weights_copies_matching_prefixes_and_reports_diffs() -> None:
    src = {
        "pillar_vfe.pfn.weight": torch.ones(4, 4),
        "scatter.dummy": torch.full((2,), 3.0),
        "backbone.blocks.0.weight": torch.full((8, 8), 2.0),
        "cls_head.weight": torch.ones(2, 384, 1, 1),
        "att_only.bias": torch.zeros(4),
    }
    dst = {
        "pillar_vfe.pfn.weight": torch.zeros(4, 4),
        "scatter.dummy": torch.zeros(2),
        "backbone.blocks.0.weight": torch.zeros(8, 8),
        "cls_head.weight": torch.zeros(2, 256, 1, 1),
        "shrink_conv.weight": torch.zeros(256, 384, 3, 3),
        "fusion_net.weight": torch.zeros(256),
    }

    merged, report = transfer_backbone_weights(src, dst)

    assert torch.equal(merged["pillar_vfe.pfn.weight"], src["pillar_vfe.pfn.weight"])
    assert torch.equal(merged["scatter.dummy"], src["scatter.dummy"])
    assert torch.equal(merged["backbone.blocks.0.weight"], src["backbone.blocks.0.weight"])
    assert torch.equal(merged["cls_head.weight"], dst["cls_head.weight"])
    assert torch.equal(merged["shrink_conv.weight"], dst["shrink_conv.weight"])

    assert sorted(report.transferred_keys) == [
        "backbone.blocks.0.weight",
        "pillar_vfe.pfn.weight",
        "scatter.dummy",
    ]
    assert sorted(report.skipped_keys) == ["att_only.bias", "cls_head.weight"]
    assert sorted(report.target_new_keys) == ["fusion_net.weight", "shrink_conv.weight"]
