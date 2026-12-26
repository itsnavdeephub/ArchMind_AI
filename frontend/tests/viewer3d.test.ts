import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import path from "node:path";
import test from "node:test";
import { fileURLToPath } from "node:url";

import compact1bhk from "../../fixtures/compact_1bhk_single_floor.json" with { type: "json" };
import family3bhk from "../../fixtures/family_3bhk_two_floor.json" with { type: "json" };
import courtyardL from "../../fixtures/courtyard_l_shape_two_floor.json" with { type: "json" };
import type { BuildingModel } from "../src/types/building.ts";
import { computeCameraPreset } from "../src/three/cameraPresets.ts";
import { buildExteriorDecor } from "../src/three/exteriorBuilder.ts";
import { exportObjectToGltf } from "../src/three/exportGltf.ts";
import { subtractPolygonsToRects } from "../src/three/polygonOps.ts";
import { buildBuildingScene, MM_TO_M } from "../src/three/sceneBuilder.ts";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const REPO_ROOT = path.resolve(__dirname, "../..");
const PYTHON = path.join(REPO_ROOT, ".venv/bin/python");

interface Opening2D {
  id: string;
  floor_index: number;
  kind: "door" | "window";
  cx_mm: number;
  cy_mm: number;
  width_mm: number;
  height_mm: number;
}

function get2DOpeningsFromPython(fixtureFilename: string): Opening2D[] {
  const script = `
import json, sys
from pathlib import Path
sys.path.insert(0, "backend/src")
from archmind.models import BuildingModel
from archmind.export import build_floor_projection

model = BuildingModel.model_validate_json(Path("fixtures/${fixtureFilename}").read_text(encoding="utf-8"))
out = []
for floor in model.floors:
    proj = build_floor_projection(model, floor_index=floor.index)
    for d in proj.doors:
        out.append({
            "id": d.id,
            "floor_index": floor.index,
            "kind": "door",
            "cx_mm": (d.hinge.x + d.leaf_end.x) / 2.0,
            "cy_mm": (d.hinge.y + d.leaf_end.y) / 2.0,
            "width_mm": d.width_mm,
            "height_mm": next(x.height_mm for x in floor.doors if x.id == d.id),
        })
    for d in floor.doors:
        # Compute exact opening span midpoint along wall directly for 2D plan verification
        w = next(x for x in floor.walls if x.id == d.wall_id)
        dx, dy = w.end.x - w.start.x, w.end.y - w.start.y
        L = (dx*dx + dy*dy) ** 0.5
        s_mid = d.offset_mm + d.width_mm / 2.0
        for rec in out:
            if rec["id"] == d.id:
                rec["cx_mm"] = w.start.x + dx * s_mid / L
                rec["cy_mm"] = w.start.y + dy * s_mid / L
    for win in proj.windows:
        xs = [p.x for p in win.frame_poly]
        ys = [p.y for p in win.frame_poly]
        out.append({
            "id": win.id,
            "floor_index": floor.index,
            "kind": "window",
            "cx_mm": (min(xs) + max(xs)) / 2.0,
            "cy_mm": (min(ys) + max(ys)) / 2.0,
            "width_mm": win.width_mm,
            "height_mm": win.height_mm,
        })
print(json.dumps(out))
`;
  const stdout = execFileSync(PYTHON, ["-c", script], { cwd: REPO_ROOT, encoding: "utf-8" });
  return JSON.parse(stdout) as Opening2D[];
}

const FIXTURES: Array<{ filename: string; model: BuildingModel }> = [
  { filename: "compact_1bhk_single_floor.json", model: compact1bhk as BuildingModel },
  { filename: "family_3bhk_two_floor.json", model: family3bhk as BuildingModel },
  { filename: "courtyard_l_shape_two_floor.json", model: courtyardL as BuildingModel },
];

for (const { filename, model } of FIXTURES) {
  test(`3D scene matches 2D plan openings & mobile perf budget: ${filename}`, () => {
    const built = buildBuildingScene(model);
    try {
      const twoDOpenings = get2DOpeningsFromPython(filename);
      const twoDDoors = twoDOpenings.filter((o) => o.kind === "door");
      const twoDWindows = twoDOpenings.filter((o) => o.kind === "window");

      // 1. Exact ID set parity
      assert.deepEqual(
        built.metadata.doors.map((d) => d.id).sort(),
        twoDDoors.map((d) => d.id).sort(),
      );
      assert.deepEqual(
        built.metadata.windows.map((w) => w.id).sort(),
        twoDWindows.map((w) => w.id).sort(),
      );

      // 2. Inverse-map actual Three.js Object3D positions back to mm and compare with 2D plan
      const byId2D = new Map(twoDOpenings.map((o) => [o.id, o]));
      for (const rec of [...built.metadata.doors, ...built.metadata.windows]) {
        const expected = byId2D.get(rec.id)!;
        const obj = built.root.getObjectByName(rec.id);
        assert.ok(obj, `Missing Three.js object for ${rec.kind} ${rec.id}`);

        const backXMm = obj.position.x / MM_TO_M;
        const backYMm = -obj.position.z / MM_TO_M;
        const backZMm = obj.position.y / MM_TO_M;

        assert.ok(
          Math.abs(backXMm - expected.cx_mm) < 0.5,
          `${rec.id} X mismatch: 3D=${backXMm} mm vs 2D=${expected.cx_mm} mm`,
        );
        assert.ok(
          Math.abs(backYMm - expected.cy_mm) < 0.5,
          `${rec.id} Y mismatch: 3D=${backYMm} mm vs 2D=${expected.cy_mm} mm`,
        );
        assert.equal(rec.width_mm, expected.width_mm);
        assert.equal(rec.height_mm, expected.height_mm);
        assert.equal(rec.floor_index, expected.floor_index);

        const floor = model.floors.find((f) => f.index === rec.floor_index)!;
        const expectedZ = floor.elevation_mm + rec.sill_height_mm + rec.height_mm / 2;
        assert.ok(
          Math.abs(backZMm - expectedZ) < 0.5,
          `${rec.id} Z mismatch: 3D=${backZMm} mm vs expected=${expectedZ} mm`,
        );
      }

      // 3. Roof & stairs present
      assert.ok(built.roofGroup.children.length > 0, "Expected roof geometry");
      for (const stair of model.stairs ?? []) {
        assert.ok(built.root.getObjectByName(stair.id), `Missing stair ${stair.id}`);
      }

      // 4. Mid-range phone performance budget
      assert.ok(
        built.metadata.triangle_count < 25_000,
        `Triangle count too high for mobile budget: ${built.metadata.triangle_count}`,
      );
      assert.ok(
        built.metadata.material_count <= 25,
        `Too many unique materials: ${built.metadata.material_count}`,
      );
    } finally {
      built.dispose();
    }
  });
}

test("glTF 2.0 JSON and binary GLB exports produce valid outputs", async () => {
  // Minimal browser FileReader shim for Three.js GLTFExporter running in Node 22.
  if (typeof globalThis.FileReader === "undefined") {
    class NodeFileReader {
      result: string | ArrayBuffer | null = null;
      onloadend: (() => void) | null = null;
      onerror: ((err: unknown) => void) | null = null;
      readAsDataURL(blob: Blob) {
        blob
          .arrayBuffer()
          .then((buf) => {
            this.result = `data:${blob.type || "application/octet-stream"};base64,${Buffer.from(buf).toString("base64")}`;
            this.onloadend?.();
          })
          .catch((err) => this.onerror?.(err));
      }
      readAsArrayBuffer(blob: Blob) {
        blob
          .arrayBuffer()
          .then((buf) => {
            this.result = buf;
            this.onloadend?.();
          })
          .catch((err) => this.onerror?.(err));
      }
    }
    (globalThis as unknown as { FileReader: typeof NodeFileReader }).FileReader = NodeFileReader;
  }

  const built = buildBuildingScene(family3bhk as BuildingModel);
  try {
    const gltf = (await exportObjectToGltf(built.root, {
      binary: false,
      onlyVisible: false,
    })) as Record<string, unknown>;
    const asset = gltf.asset as { version: string };
    assert.equal(asset.version, "2.0");
    assert.ok(Array.isArray(gltf.nodes) && gltf.nodes.length > 10);
    assert.ok(Array.isArray(gltf.meshes) && gltf.meshes.length > 10);

    const glb = await exportObjectToGltf(built.root, {
      binary: true,
      onlyVisible: false,
    });
    assert.ok(glb instanceof ArrayBuffer && glb.byteLength > 1000);
    const magic = Buffer.from(glb.slice(0, 4)).toString("ascii");
    assert.equal(magic, "glTF");
  } finally {
    built.dispose();
  }
});

test("closed envelope leaves zero unintended roof holes across fixtures and irregular L-shape", () => {
  for (const { filename, model } of FIXTURES) {
    const built = buildBuildingScene(model);
    try {
      // Every floor with enclosed rooms has exact roof patches covering uncovered enclosed area
      assert.ok(built.roofPatches.length >= 1, `${filename}: expected roof patches`);
      if (filename === "courtyard_l_shape_two_floor.json") {
        // Must include intermediate floor-0 roof patches over bed1/bath1/utility & living L-wing
        assert.ok(built.roofPatches.some((p) => p.floor_index === 0), "Expected intermediate roof over floor 0");
      }
      if (filename === "family_3bhk_two_floor.json") {
        assert.ok(built.roofPatches.some((p) => p.floor_index === 0), "Expected intermediate roof over floor 0");
      }
      // Verify 100% of enclosed floor-0 grid samples are covered either by floor 1 OR by a roofPatch
      const f0 = model.floors.find((f) => f.index === 0)!;
      const f1 = model.floors.find((f) => f.index === 1);
      const OPEN = new Set(["courtyard", "parking", "balcony"]);
      const enc0 = (f0.rooms ?? []).filter((r) => !r.is_exterior && !OPEN.has(r.room_type));
      const inPoly = (x: number, y: number, poly: Array<{ x: number; y: number }>) => {
        let inside = false;
        for (let i = 0, j = poly.length - 1; i < poly.length; j = i++) {
          const xi = poly[i].x, yi = poly[i].y, xj = poly[j].x, yj = poly[j].y;
          if ((yi > y) !== (yj > y) && x < ((xj - xi) * (y - yi)) / (yj - yi + 1e-12) + xi) inside = !inside;
        }
        return inside;
      };
      let uncovered = 0;
      for (let x = 100; x < model.plot.width_mm; x += 250) {
        for (let y = 100; y < model.plot.depth_mm; y += 250) {
          if (!enc0.some((r) => inPoly(x, y, r.polygon))) continue;
          const coveredAbove = f1 ? (f1.rooms ?? []).some((r) => inPoly(x, y, r.polygon)) : false;
          const coveredRoof = built.roofPatches.some(
            (p) => p.floor_index === 0 && x >= p.rect.x0 && x <= p.rect.x1 && y >= p.rect.y0 && y <= p.rect.y1,
          );
          if (!coveredAbove && !coveredRoof) uncovered++;
        }
      }
      assert.equal(uncovered, 0, `${filename}: found ${uncovered} uncovered enclosed floor-0 sample(s)`);
    } finally {
      built.dispose();
    }
  }

  // Irregular U/courtyard footprint hole subtraction
  const patches = subtractPolygonsToRects(
    [{ id: "main", poly: [{ x: 0, y: 0 }, { x: 10000, y: 0 }, { x: 10000, y: 10000 }, { x: 0, y: 10000 }] }],
    [[{ x: 3000, y: 3000 }, { x: 7000, y: 3000 }, { x: 7000, y: 7000 }, { x: 3000, y: 7000 }]],
  );
  const totalArea = patches.reduce((s, p) => s + (p.rect.x1 - p.rect.x0) * (p.rect.y1 - p.rect.y0), 0);
  assert.equal(totalArea, 84_000_000, "100 m2 minus 16 m2 courtyard hole must equal 84 m2 exactly");
});

test("street camera faces actual plot.road_side on all 4 cardinal orientations", () => {
  const base = family3bhk as BuildingModel;
  const cx = (base.plot.width_mm / 2) * MM_TO_M;
  const cz = -(base.plot.depth_mm / 2) * MM_TO_M;
  for (const side of ["east", "west", "north", "south"] as const) {
    const m: BuildingModel = { ...base, plot: { ...base.plot, road_side: side } };
    const pose = computeCameraPreset(m, 7.2, "front", null);
    assert.equal(pose.fov, 40);
    assert.ok(Math.abs(pose.position.y - 1.6) < 1e-6, `Expected 1.6m street eye height on ${side}`);
    if (side === "east") assert.ok(pose.position.x > cx, "east camera must be +X");
    if (side === "west") assert.ok(pose.position.x < cx, "west camera must be -X");
    if (side === "north") assert.ok(pose.position.z < cz, "north camera must be -Z");
    if (side === "south") assert.ok(pose.position.z > cz, "south camera must be +Z");
  }
});

test("exported glTF includes attached exterior_decor with zero unsupported bases", async () => {
  const rawPlan = execFileSync(
    PYTHON,
    [
      "-c",
      `import json, sys; from pathlib import Path; sys.path.insert(0, "backend/src"); from archmind.exterior import ExteriorDesignRequest, design_exterior; m = json.loads(Path("fixtures/courtyard_l_shape_two_floor.json").read_text()); print(design_exterior(ExteriorDesignRequest(model=m, facade_style="indian_contemporary")).model_dump_json())`,
    ],
    { cwd: REPO_ROOT, encoding: "utf-8" },
  );
  const plan = JSON.parse(rawPlan);
  const built = buildBuildingScene(courtyardL as BuildingModel);
  const ext = buildExteriorDecor(plan, false, built.roofPatches, false);
  built.root.add(ext.group);
  try {
    assert.equal(ext.unsupportedCount, 0, "Expected zero unsupported planters/pergola posts");
    const gltf = (await exportObjectToGltf(built.root, {
      binary: false,
      onlyVisible: false,
    })) as { nodes?: Array<{ name?: string }> };
    const names = new Set((gltf.nodes ?? []).map((n) => n.name));
    assert.ok(names.has("exterior_decor"), "glTF export must contain exterior_decor");
    assert.ok(names.has("entrance_gate"), "glTF export must contain entrance_gate");
    assert.ok(names.has("terrace_pergola"), "glTF export must contain terrace_pergola");
    assert.ok(names.has("planter_1"), "glTF export must contain seated planter_1");
  } finally {
    ext.group.parent?.remove(ext.group);
    ext.dispose();
    built.dispose();
  }
});
