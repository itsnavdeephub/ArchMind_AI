/**
 * glTF 2.0 (.gltf JSON / .glb binary) exporter using Three.js GLTFExporter.
 */

import type * as THREE from "three";
import { GLTFExporter } from "three/examples/jsm/exporters/GLTFExporter.js";

export interface GltfExportOptions {
  binary?: boolean;
  onlyVisible?: boolean;
}

export function exportObjectToGltf(
  object: THREE.Object3D,
  options: GltfExportOptions = {},
): Promise<ArrayBuffer | Record<string, unknown>> {
  const exporter = new GLTFExporter();
  const binary = options.binary ?? false;
  const onlyVisible = options.onlyVisible ?? true;

  return new Promise((resolve, reject) => {
    exporter.parse(
      object,
      (result) => {
        if (result instanceof ArrayBuffer) {
          resolve(result);
        } else {
          resolve(result as Record<string, unknown>);
        }
      },
      (err) => {
        reject(err instanceof Error ? err : new Error(String(err)));
      },
      { binary, onlyVisible },
    );
  });
}

export async function downloadGltf(
  object: THREE.Object3D,
  filenameStem: string,
  binary: boolean,
): Promise<void> {
  const result = await exportObjectToGltf(object, { binary, onlyVisible: false });
  const blob =
    result instanceof ArrayBuffer
      ? new Blob([result], { type: "model/gltf-binary" })
      : new Blob([JSON.stringify(result, null, 2)], { type: "model/gltf+json" });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = `${filenameStem}.${binary ? "glb" : "gltf"}`;
  a.click();
  URL.revokeObjectURL(url);
}
