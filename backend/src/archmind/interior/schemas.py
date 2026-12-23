"""Schemas for the Advanced Interior Designer engine (derived from canonical BuildingModel mm)."""

from __future__ import annotations

from typing import Literal

from pydantic import Field

from archmind.models.building import BuildingModel
from archmind.models.common import Point2D, StrictBaseModel

KitchenLayout = Literal["l_shape", "u_shape", "parallel"]
CeilingStyle = Literal["flat", "cove_perimeter", "tray", "timber_baffle"]
WallTexture = Literal["lime_plaster", "fluted_wood", "travertine", "linen", "terracotta", "oak"]
LightKind = Literal["downlight", "pendant", "cove_strip", "wall_sconce"]


class PalettePreset(StrictBaseModel):
    key: str
    name: str
    description: str
    wall_hex: str
    floor_hex: str
    accent_hex: str
    wood_hex: str
    fabric_hex: str
    ceiling_hex: str
    wall_texture: WallTexture
    recommended_kelvin: int


class LightFixture(StrictBaseModel):
    id: str
    room_id: str
    kind: LightKind
    position: Point2D
    mount_z_mm: int
    kelvin: int
    lumens: int


class FalseCeilingSpec(StrictBaseModel):
    room_id: str
    style: CeilingStyle
    drop_mm: int
    finished_height_mm: int
    material: str
    cove_kelvin: int | None = None
    notes: str


class RoomInteriorPlan(StrictBaseModel):
    room_id: str
    room_name: str
    floor_index: int
    palette_key: str
    wall_texture: WallTexture
    kitchen_layout: KitchenLayout | None = None
    kitchen_work_triangle_note: str | None = None
    ceiling: FalseCeilingSpec
    lights: list[LightFixture]
    furniture_count: int


class InteriorDesignRequest(StrictBaseModel):
    model: BuildingModel
    palette_key: str = "warm_minimal"
    wall_texture: WallTexture | None = None
    ceiling_style: CeilingStyle = "cove_perimeter"
    kitchen_layout: KitchenLayout = "l_shape"
    target_room_id: str | None = None
    auto_furnish: bool = True


class InteriorDesignResponse(StrictBaseModel):
    model: BuildingModel
    palette: PalettePreset
    room_plans: list[RoomInteriorPlan]
    validation_valid: bool
    warnings: list[str] = Field(default_factory=list)
