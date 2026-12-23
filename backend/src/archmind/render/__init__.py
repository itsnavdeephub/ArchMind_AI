"""Fixed-camera 3D pass rendering, depth/edge conditioning, and alignment verification."""

from archmind.render.alignment import measure_geometry_alignment
from archmind.render.cameras import build_fixed_cameras
from archmind.render.passes import RenderedPassSet, extract_building_triangles, render_camera_passes
from archmind.render.schemas import (
    ILLUSTRATIVE_LABEL,
    AlignmentMetrics,
    CameraSpec,
    RenderBatchReport,
    StylizedViewResult,
)
from archmind.render.stylizer import (
    ControlNetHTTPStyleAdapter,
    DeterministicStylePreviewAdapter,
    StyleModelAdapter,
    render_five_stylized_views,
    stamp_illustrative_banner,
)

__all__ = [
    "AlignmentMetrics",
    "CameraSpec",
    "ControlNetHTTPStyleAdapter",
    "DeterministicStylePreviewAdapter",
    "ILLUSTRATIVE_LABEL",
    "RenderBatchReport",
    "RenderedPassSet",
    "StyleModelAdapter",
    "StylizedViewResult",
    "build_fixed_cameras",
    "extract_building_triangles",
    "measure_geometry_alignment",
    "render_camera_passes",
    "render_five_stylized_views",
    "stamp_illustrative_banner",
]
