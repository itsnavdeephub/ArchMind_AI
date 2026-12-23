"""Geometry-lock alignment verification comparing stylized renders to exact 3D depth/edge passes."""

from __future__ import annotations

import numpy as np

from archmind.render.passes import RenderedPassSet
from archmind.render.schemas import AlignmentMetrics


def _grayscale(img: np.ndarray) -> np.ndarray:
    if img.ndim == 2:
        return img.astype(np.float32)
    return (
        0.299 * img[:, :, 0].astype(np.float32)
        + 0.587 * img[:, :, 1].astype(np.float32)
        + 0.114 * img[:, :, 2].astype(np.float32)
    )


def _edge_pixels(gray: np.ndarray, threshold: float = 14.0) -> np.ndarray:
    gx = np.zeros_like(gray)
    gy = np.zeros_like(gray)
    gx[:, :-1] = np.abs(gray[:, 1:] - gray[:, :-1])
    gy[:-1, :] = np.abs(gray[1:, :] - gray[:-1, :])
    return np.hypot(gx, gy) >= threshold


def _dilate_1px(mask: np.ndarray) -> np.ndarray:
    out = mask.copy()
    out[:, :-1] |= mask[:, 1:]
    out[:, 1:] |= mask[:, :-1]
    out[:-1, :] |= mask[1:, :]
    out[1:, :] |= mask[:-1, :]
    return out


def measure_geometry_alignment(
    passes: RenderedPassSet,
    stylized_rgb: np.ndarray,
    min_edge_recall: float = 0.85,
    min_opening_lock: float = 0.85,
) -> AlignmentMetrics:
    """Check that walls and openings stayed in place within 1 px after style conditioning."""
    ref_edges = passes.edge_u8 > 127
    # Exclude the very bottom banner area (unused here because caller passes raw_stylized).
    sty_edges = _dilate_1px(_edge_pixels(_grayscale(stylized_rgb)))

    edge_total = int(ref_edges.sum())
    edge_hit = int((ref_edges & sty_edges).sum())
    edge_recall = round(edge_hit / edge_total, 4) if edge_total > 0 else 1.0

    # Measure opening boundary lock specifically on door/window border pixels.
    op_mask = passes.opening_mask > 127
    op_total = int(op_mask.sum())
    if op_total > 0:
        op_border = np.zeros_like(op_mask)
        op_border[:, :-1] |= op_mask[:, :-1] != op_mask[:, 1:]
        op_border[:-1, :] |= op_mask[:-1, :] != op_mask[1:, :]
        op_border &= _dilate_1px(ref_edges)
        border_count = int(op_border.sum())
        opening_lock = round(int((op_border & sty_edges).sum()) / border_count, 4) if border_count > 0 else 1.0
    else:
        opening_lock = 1.0

    passed = edge_recall >= min_edge_recall and opening_lock >= min_opening_lock
    msg = (
        f"Walls & openings locked (edge_recall={edge_recall:.2%}, opening_lock={opening_lock:.2%})."
        if passed
        else (
            f"Geometry drift detected (edge_recall={edge_recall:.2%} < {min_edge_recall:.0%} "
            f"or opening_lock={opening_lock:.2%} < {min_opening_lock:.0%})."
        )
    )
    return AlignmentMetrics(
        view_id=passes.camera.id,
        edge_recall=edge_recall,
        opening_lock_score=opening_lock,
        visible_opening_pixels=op_total,
        visible_edge_pixels=edge_total,
        passed=passed,
        message=msg,
    )
