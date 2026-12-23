"""Typed edit command schemas, parse outputs, change diffs, and edit outcomes."""

from __future__ import annotations

from typing import Annotated, Literal, Union

from pydantic import Field

from archmind.cost.schemas import CostEstimate
from archmind.models.common import RoomType, StrictBaseModel, WallKind, WindowType
from archmind.rules.schemas import RuleEvaluationReport
from archmind.validation.validator import ValidationResult

Direction = Literal["east", "west", "north", "south", "auto"]


class ResizeRoomCommand(StrictBaseModel):
    action: Literal["resize_room"] = "resize_room"
    room_id: str | None = None
    room_type: RoomType | None = None
    floor_index: int | None = Field(default=None, strict=True, ge=0, le=1)
    axis: Literal["width", "depth"]
    delta_mm: int | None = Field(default=None, strict=True)
    target_mm: int | None = Field(default=None, strict=True, gt=0)
    direction: Direction = "auto"


class RenameRoomCommand(StrictBaseModel):
    action: Literal["rename_room"] = "rename_room"
    room_id: str | None = None
    room_type: RoomType | None = None
    floor_index: int | None = Field(default=None, strict=True, ge=0, le=1)
    new_name: str = Field(min_length=1, max_length=120)


class ChangeRoomTypeCommand(StrictBaseModel):
    action: Literal["change_room_type"] = "change_room_type"
    room_id: str | None = None
    room_type: RoomType | None = None
    floor_index: int | None = Field(default=None, strict=True, ge=0, le=1)
    new_room_type: RoomType


class ResizeDoorCommand(StrictBaseModel):
    action: Literal["resize_door"] = "resize_door"
    door_id: str | None = None
    room_id: str | None = None
    room_type: RoomType | None = None
    floor_index: int | None = Field(default=None, strict=True, ge=0, le=1)
    width_mm: int | None = Field(default=None, strict=True, gt=0)
    height_mm: int | None = Field(default=None, strict=True, gt=0)
    delta_width_mm: int | None = Field(default=None, strict=True)
    delta_height_mm: int | None = Field(default=None, strict=True)


class ResizeWindowCommand(StrictBaseModel):
    action: Literal["resize_window"] = "resize_window"
    window_id: str | None = None
    room_id: str | None = None
    room_type: RoomType | None = None
    floor_index: int | None = Field(default=None, strict=True, ge=0, le=1)
    width_mm: int | None = Field(default=None, strict=True, gt=0)
    height_mm: int | None = Field(default=None, strict=True, gt=0)
    sill_height_mm: int | None = Field(default=None, strict=True, ge=0)
    delta_width_mm: int | None = Field(default=None, strict=True)
    delta_height_mm: int | None = Field(default=None, strict=True)


class AddWindowCommand(StrictBaseModel):
    action: Literal["add_window"] = "add_window"
    room_id: str | None = None
    room_type: RoomType | None = None
    floor_index: int | None = Field(default=None, strict=True, ge=0, le=1)
    width_mm: int = Field(default=1200, strict=True, gt=0)
    height_mm: int = Field(default=1200, strict=True, gt=0)
    sill_height_mm: int = Field(default=900, strict=True, ge=0)
    window_type: WindowType = WindowType.SLIDING


class RemoveWindowCommand(StrictBaseModel):
    action: Literal["remove_window"] = "remove_window"
    window_id: str | None = None
    room_id: str | None = None
    room_type: RoomType | None = None
    floor_index: int | None = Field(default=None, strict=True, ge=0, le=1)


class RemoveDoorCommand(StrictBaseModel):
    action: Literal["remove_door"] = "remove_door"
    door_id: str | None = None
    room_id: str | None = None
    room_type: RoomType | None = None
    floor_index: int | None = Field(default=None, strict=True, ge=0, le=1)


class ChangeWallThicknessCommand(StrictBaseModel):
    action: Literal["change_wall_thickness"] = "change_wall_thickness"
    wall_id: str | None = None
    wall_kind: WallKind | None = None
    floor_index: int | None = Field(default=None, strict=True, ge=0, le=1)
    thickness_mm: int = Field(strict=True, gt=0)


class ChangeFloorHeightCommand(StrictBaseModel):
    action: Literal["change_floor_height"] = "change_floor_height"
    floor_index: int | None = Field(default=None, strict=True, ge=0, le=1)
    floor_to_floor_height_mm: int | None = Field(default=None, strict=True, gt=0)
    delta_mm: int | None = Field(default=None, strict=True)


class ResizeStairCommand(StrictBaseModel):
    action: Literal["resize_stair"] = "resize_stair"
    stair_id: str | None = None
    width_mm: int | None = Field(default=None, strict=True, gt=0)
    riser_height_mm: int | None = Field(default=None, strict=True, gt=0)
    tread_depth_mm: int | None = Field(default=None, strict=True, gt=0)


class SwapRoomsCommand(StrictBaseModel):
    action: Literal["swap_rooms"] = "swap_rooms"
    room_a_id: str | None = None
    room_b_id: str | None = None
    room_a_type: RoomType | None = None
    room_b_type: RoomType | None = None
    floor_index: int | None = Field(default=None, strict=True, ge=0, le=1)


class UpdateSetbacksCommand(StrictBaseModel):
    action: Literal["update_setbacks"] = "update_setbacks"
    north_mm: int | None = Field(default=None, strict=True, ge=0)
    south_mm: int | None = Field(default=None, strict=True, ge=0)
    east_mm: int | None = Field(default=None, strict=True, ge=0)
    west_mm: int | None = Field(default=None, strict=True, ge=0)


class UndoCommand(StrictBaseModel):
    action: Literal["undo"] = "undo"


EditCommand = Annotated[
    Union[
        ResizeRoomCommand,
        RenameRoomCommand,
        ChangeRoomTypeCommand,
        ResizeDoorCommand,
        ResizeWindowCommand,
        AddWindowCommand,
        RemoveWindowCommand,
        RemoveDoorCommand,
        ChangeWallThicknessCommand,
        ChangeFloorHeightCommand,
        ResizeStairCommand,
        SwapRoomsCommand,
        UpdateSetbacksCommand,
        UndoCommand,
    ],
    Field(discriminator="action"),
]


class AmbiguousEdit(StrictBaseModel):
    reason: str
    question: str
    candidates: list[str] = Field(default_factory=list)


class ParseResult(StrictBaseModel):
    status: Literal["parsed", "ambiguous", "unsupported"]
    command: EditCommand | None = None
    ambiguity: AmbiguousEdit | None = None
    message: str


class RuleDelta(StrictBaseModel):
    rule_id: str
    old_status: str
    new_status: str
    message: str


class CostDelta(StrictBaseModel):
    item_key: str
    unit: str
    old_qty: float
    new_qty: float
    qty_delta: float
    old_expected: float | None = None
    new_expected: float | None = None
    expected_delta: float | None = None


class ChangeDiff(StrictBaseModel):
    geometry_changes: list[str] = Field(default_factory=list)
    rule_changes: list[RuleDelta] = Field(default_factory=list)
    cost_changes: list[CostDelta] = Field(default_factory=list)
    total_low_delta: float | None = None
    total_expected_delta: float | None = None
    total_high_delta: float | None = None


class EditOutcome(StrictBaseModel):
    status: Literal["applied", "ambiguous", "rejected", "undone", "unsupported"]
    command: EditCommand | None = None
    message: str
    clarification_question: str | None = None
    candidates: list[str] = Field(default_factory=list)
    rejection_reasons: list[str] = Field(default_factory=list)
    version: int
    validation: ValidationResult | None = None
    rule_report: RuleEvaluationReport | None = None
    cost_estimate: CostEstimate | None = None
    diff: ChangeDiff | None = None
