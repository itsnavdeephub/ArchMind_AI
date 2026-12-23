/**
 * Camera controller helpers for Orbit and mobile-friendly First-Person Walkthrough modes.
 */

import * as THREE from "three";

export interface WalkthroughInput {
  forward: number; // -1..+1
  right: number;   // -1..+1
}

export class FirstPersonController {
  private yaw = 0;
  private pitch = 0;
  private readonly euler = new THREE.Euler(0, 0, 0, "YXZ");
  private readonly forwardVec = new THREE.Vector3();
  private readonly rightVec = new THREE.Vector3();
  private readonly keys = new Set<string>();
  public readonly virtualInput: WalkthroughInput = { forward: 0, right: 0 };

  private dragging = false;
  private lastX = 0;
  private lastY = 0;
  private domElement: HTMLElement | null = null;
  private camera: THREE.PerspectiveCamera;
  private readonly speedMps = 3.2;
  private readonly lookSensitivity = 0.0045;

  constructor(camera: THREE.PerspectiveCamera) {
    this.camera = camera;
  }

  enter(startPos: THREE.Vector3, lookAtPos: THREE.Vector3): void {
    this.camera.position.copy(startPos);
    const dir = new THREE.Vector3().subVectors(lookAtPos, startPos).normalize();
    this.pitch = Math.asin(Math.max(-0.9, Math.min(0.9, dir.y)));
    this.yaw = Math.atan2(-dir.x, -dir.z);
    this.applyRotation();
  }

  attach(domElement: HTMLElement): void {
    this.detach();
    this.domElement = domElement;
    domElement.addEventListener("pointerdown", this.onPointerDown);
    window.addEventListener("pointermove", this.onPointerMove);
    window.addEventListener("pointerup", this.onPointerUp);
    window.addEventListener("keydown", this.onKeyDown);
    window.addEventListener("keyup", this.onKeyUp);
  }

  detach(): void {
    if (this.domElement) {
      this.domElement.removeEventListener("pointerdown", this.onPointerDown);
      this.domElement = null;
    }
    window.removeEventListener("pointermove", this.onPointerMove);
    window.removeEventListener("pointerup", this.onPointerUp);
    window.removeEventListener("keydown", this.onKeyDown);
    window.removeEventListener("keyup", this.onKeyUp);
    this.dragging = false;
    this.keys.clear();
  }

  update(dtSeconds: number): void {
    const dt = Math.min(0.05, Math.max(0, dtSeconds));
    let fwd = this.virtualInput.forward;
    let right = this.virtualInput.right;
    if (this.keys.has("KeyW") || this.keys.has("ArrowUp")) fwd += 1;
    if (this.keys.has("KeyS") || this.keys.has("ArrowDown")) fwd -= 1;
    if (this.keys.has("KeyD") || this.keys.has("ArrowRight")) right += 1;
    if (this.keys.has("KeyA") || this.keys.has("ArrowLeft")) right -= 1;

    if (fwd === 0 && right === 0) return;

    this.forwardVec.set(-Math.sin(this.yaw), 0, -Math.cos(this.yaw));
    this.rightVec.set(Math.cos(this.yaw), 0, -Math.sin(this.yaw));
    const step = this.speedMps * dt;
    this.camera.position.addScaledVector(this.forwardVec, fwd * step);
    this.camera.position.addScaledVector(this.rightVec, right * step);
  }

  setEyeElevationM(elevationM: number): void {
    this.camera.position.y = elevationM + 1.65;
  }

  private applyRotation(): void {
    this.euler.set(this.pitch, this.yaw, 0, "YXZ");
    this.camera.quaternion.setFromEuler(this.euler);
  }

  private readonly onPointerDown = (e: PointerEvent) => {
    this.dragging = true;
    this.lastX = e.clientX;
    this.lastY = e.clientY;
  };

  private readonly onPointerMove = (e: PointerEvent) => {
    if (!this.dragging) return;
    const dx = e.clientX - this.lastX;
    const dy = e.clientY - this.lastY;
    this.lastX = e.clientX;
    this.lastY = e.clientY;
    this.yaw -= dx * this.lookSensitivity;
    this.pitch = Math.max(-1.2, Math.min(1.2, this.pitch - dy * this.lookSensitivity));
    this.applyRotation();
  };

  private readonly onPointerUp = () => {
    this.dragging = false;
  };

  private readonly onKeyDown = (e: KeyboardEvent) => {
    this.keys.add(e.code);
  };

  private readonly onKeyUp = (e: KeyboardEvent) => {
    this.keys.delete(e.code);
  };
}
