import compact1bhk from "../../fixtures/compact_1bhk_single_floor.json" with { type: "json" };
import family3bhk from "../../fixtures/family_3bhk_two_floor.json" with { type: "json" };
import courtyardL from "../../fixtures/courtyard_l_shape_two_floor.json" with { type: "json" };
import type { BuildingModel, PlotSide, VerificationStatus } from "../src/types/building.ts";

// All 3 JSON fixtures must satisfy the generated TypeScript BuildingModel contract.
const models: BuildingModel[] = [
  compact1bhk as BuildingModel,
  family3bhk as BuildingModel,
  courtyardL as BuildingModel,
];

function checkSummary(model: BuildingModel): string {
  const side: PlotSide = model.plot.road_side;
  const setbackStatus: VerificationStatus = model.plot.setbacks_mm.source_ref.status;
  const totalRooms = model.floors.reduce((acc, floor) => acc + (floor.rooms?.length ?? 0), 0);
  return `${model.project.id} (${side}, ${model.plot.north_direction_deg}deg, ${setbackStatus}, ${totalRooms} rooms)`;
}

export const summaries: string[] = models.map(checkSummary);

// Negative type check: invalid literal must be rejected by strict TypeScript.
// @ts-expect-error invalid PlotSide literal
export const badSide: PlotSide = "northwest";

// @ts-expect-error unit must be "mm"
export const badModel: BuildingModel = { ...compact1bhk, unit: "ft" };
