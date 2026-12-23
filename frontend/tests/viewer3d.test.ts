import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import path from "node:path";
import test from "node:test";
import { fileURLToPath } from "node:url";

import compact1bhk from "../../fixtures/compact_1bhk_single_floor.json" with { type: "json" };
import family3bhk from "../../fixtures/family_3bhk_two_floor.json" with { type: "json" };
import courtyardL from "../../fixtures/courtyard_l_shape_two_floor.json" with { type: "json" };
import type { BuildingModel } from "../src/types/building.ts";
import { exportObjectToGltf } from "../src/three/exportGltf.ts";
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
