import { Suspense } from "react";
import { BuildingViewer3D } from "../../components/BuildingViewer3D";

export default function ViewerPage() {
  return (
    <Suspense fallback={<div style={{ padding: 24 }}>Loading 3D studio…</div>}>
      <BuildingViewer3D />
    </Suspense>
  );
}
