"use client";

import L from "leaflet";
import "leaflet/dist/leaflet.css";
import { useEffect, useRef, useState } from "react";
import { formatLength, formatMeters, haversineMeters, type PlotLengthUnit } from "../lib/plotUnits";
import type { SiteContextDto } from "../lib/studioApi";

export type MapLayerKind = "map" | "satellite" | "terrain";
export type MapToolKind = "pin" | "plot" | "facing";

interface LeafletSiteMapProps {
  lat: number;
  lon: number;
  layer: MapLayerKind;
  tool: MapToolKind;
  drawnPoints: Array<[number, number]>;
  siteContext: SiteContextDto | null;
  plotWidthMm: number;
  plotDepthMm: number;
  unit?: PlotLengthUnit;
  onPinMove: (lat: number, lon: number) => void;
  onAddPolygonPoint: (lat: number, lon: number) => void;
  onMapReady?: (zoomIn: () => void, zoomOut: () => void) => void;
}

const TILE_LAYERS: Record<
  MapLayerKind,
  { url: string; attribution: string; maxNativeZoom: number; maxZoom: number }
> = {
  map: {
    url: "https://tile.openstreetmap.org/{z}/{x}/{y}.png",
    attribution: "© OpenStreetMap contributors · Reference only",
    maxNativeZoom: 19,
    maxZoom: 21,
  },
  satellite: {
    url: "https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}",
    attribution: "Imagery © Esri, Maxar, Earthstar Geographics · Reference only",
    maxNativeZoom: 17,
    maxZoom: 21,
  },
  terrain: {
    url: "https://{s}.tile.opentopomap.org/{z}/{x}/{y}.png",
    attribution: "Terrain © OpenTopoMap (CC-BY-SA) · Reference only",
    maxNativeZoom: 15,
    maxZoom: 21,
  },
};

const pinIcon = L.divIcon({
  className: "",
  html: `<div style="width:26px;height:26px;border-radius:999px;background:#b45f2d;border:3px solid #fff;box-shadow:0 3px 10px rgba(0,0,0,0.35);"></div>`,
  iconSize: [26, 26],
  iconAnchor: [13, 13],
});

export function LeafletSiteMap({
  lat,
  lon,
  layer,
  tool,
  drawnPoints,
  siteContext,
  plotWidthMm,
  plotDepthMm,
  unit = "ft",
  onPinMove,
  onAddPolygonPoint,
  onMapReady,
}: LeafletSiteMapProps) {
  const hostRef = useRef<HTMLDivElement | null>(null);
  const mapRef = useRef<L.Map | null>(null);
  const tileRef = useRef<L.TileLayer | null>(null);
  const markerRef = useRef<L.Marker | null>(null);
  const polyGroupRef = useRef<L.LayerGroup | null>(null);
  const contextGroupRef = useRef<L.LayerGroup | null>(null);
  const toolRef = useRef<MapToolKind>(tool);
  const addPtRef = useRef(onAddPolygonPoint);
  const pinMoveRef = useRef(onPinMove);
  const [currentZoom, setCurrentZoom] = useState(17);

  toolRef.current = tool;
  addPtRef.current = onAddPolygonPoint;
  pinMoveRef.current = onPinMove;

  // Initialize Leaflet map once.
  useEffect(() => {
    const el = hostRef.current;
    if (!el || mapRef.current) return;

    const cfg = TILE_LAYERS[layer];
    const startZoom = Math.min(17, cfg.maxNativeZoom);
    const map = L.map(el, {
      center: [lat, lon],
      zoom: startZoom,
      maxZoom: 21,
      zoomControl: false,
      attributionControl: true,
    });
    setCurrentZoom(startZoom);
    map.on("zoomend", () => setCurrentZoom(map.getZoom()));

    tileRef.current = L.tileLayer(cfg.url, {
      attribution: cfg.attribution,
      maxNativeZoom: cfg.maxNativeZoom,
      maxZoom: cfg.maxZoom,
    }).addTo(map);

    contextGroupRef.current = L.layerGroup().addTo(map);
    polyGroupRef.current = L.layerGroup().addTo(map);

    const marker = L.marker([lat, lon], { draggable: true, icon: pinIcon }).addTo(map);
    marker.on("dragend", () => {
      const p = marker.getLatLng();
      pinMoveRef.current(Number(p.lat.toFixed(6)), Number(p.lng.toFixed(6)));
    });
    markerRef.current = marker;

    map.on("click", (ev: L.LeafletMouseEvent) => {
      if (toolRef.current === "plot") {
        addPtRef.current(Number(ev.latlng.lat.toFixed(6)), Number(ev.latlng.lng.toFixed(6)));
      } else if (toolRef.current === "pin") {
        marker.setLatLng(ev.latlng);
        pinMoveRef.current(Number(ev.latlng.lat.toFixed(6)), Number(ev.latlng.lng.toFixed(6)));
      }
    });

    mapRef.current = map;
    onMapReady?.(
      () => map.zoomIn(),
      () => map.zoomOut(),
    );

    return () => {
      map.remove();
      mapRef.current = null;
      tileRef.current = null;
      markerRef.current = null;
      polyGroupRef.current = null;
      contextGroupRef.current = null;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // Swap tile provider cleanly (real OSM / Esri Satellite / OpenTopoMap Terrain!).
  // Using maxNativeZoom prevents Esri "Map data not yet available" grey placeholder tiles
  // when zooming closely to trace plot corners — Leaflet smoothly overzooms the sharpest real tile.
  useEffect(() => {
    const map = mapRef.current;
    if (!map) return;
    if (tileRef.current) {
      map.removeLayer(tileRef.current);
    }
    const cfg = TILE_LAYERS[layer];
    tileRef.current = L.tileLayer(cfg.url, {
      attribution: cfg.attribution,
      maxNativeZoom: cfg.maxNativeZoom,
      maxZoom: cfg.maxZoom,
    }).addTo(map);
  }, [layer]);

  // Pan map & move draggable pin when geocoded/edited lat/lon change.
  useEffect(() => {
    const map = mapRef.current;
    const marker = markerRef.current;
    if (!map || !marker) return;
    const cur = marker.getLatLng();
    if (Math.abs(cur.lat - lat) > 1e-5 || Math.abs(cur.lng - lon) > 1e-5) {
      marker.setLatLng([lat, lon]);
      map.setView([lat, lon], Math.min(Math.max(map.getZoom(), 16), 17), { animate: true });
    }
  }, [lat, lon]);

  // Render drawn plot boundary polygon OR exact metre-scaled surveyed reference box.
  useEffect(() => {
    const grp = polyGroupRef.current;
    if (!grp) return;
    grp.clearLayers();

    if (drawnPoints.length >= 2) {
      if (drawnPoints.length >= 3) {
        L.polygon(drawnPoints, {
          color: "#123c2d",
          weight: 3,
          fillColor: "#8cb369",
          fillOpacity: 0.28,
        }).addTo(grp);
      } else {
        L.polyline(drawnPoints, { color: "#123c2d", weight: 2.5, dashArray: "6 4" }).addTo(grp);
      }
      drawnPoints.forEach((pt, idx) => {
        L.circleMarker(pt, {
          radius: 5,
          color: "#123c2d",
          weight: 2,
          fillColor: "#fff",
          fillOpacity: 1,
        })
          .bindTooltip(`P${idx + 1}`, { direction: "top" })
          .addTo(grp);
      });

      // Live permanent edge-length labels in the user's selected unit (ft / m / yd / mm)
      const edgeCount = drawnPoints.length >= 3 ? drawnPoints.length : drawnPoints.length - 1;
      for (let i = 0; i < edgeCount; i++) {
        const a = drawnPoints[i];
        const b = drawnPoints[(i + 1) % drawnPoints.length];
        const distM = haversineMeters(a, b);
        if (distM < 0.2) continue;
        const mid: [number, number] = [(a[0] + b[0]) / 2, (a[1] + b[1]) / 2];
        L.marker(mid, {
          interactive: false,
          icon: L.divIcon({
            className: "",
            html: `<div style="background:rgba(255,255,255,0.92);border:1px solid #123c2d;color:#123c2d;font-size:11px;font-weight:700;padding:1px 5px;border-radius:999px;white-space:nowrap;transform:translate(-50%,-50%);box-shadow:0 1px 4px rgba(0,0,0,0.18);">${formatMeters(distM, unit)}</div>`,
            iconSize: [0, 0],
          }),
        }).addTo(grp);
      }
    } else {
      // Reference surveyed footprint rectangle centered at pin (NOT a legal boundary)
      const halfH = (plotDepthMm / 1000) / 2;
      const halfW = (plotWidthMm / 1000) / 2;
      const dLat = halfH / 111_320;
      const dLon = halfW / (111_320 * Math.max(0.1, Math.cos((lat * Math.PI) / 180)));
      L.rectangle(
        [
          [lat - dLat, lon - dLon],
          [lat + dLat, lon + dLon],
        ],
        {
          color: "#123c2d",
          weight: 2.5,
          dashArray: "6 4",
          fillColor: "#8cb369",
          fillOpacity: 0.22,
        },
      )
        .bindTooltip(`Ref: ${formatLength(plotWidthMm, unit)} × ${formatLength(plotDepthMm, unit)}`, { permanent: false })
        .addTo(grp);
      // Permanent frontage & depth edge badges in selected unit
      const makeBadge = (pt: [number, number], text: string) =>
        L.marker(pt, {
          interactive: false,
          icon: L.divIcon({
            className: "",
            html: `<div style="background:rgba(255,255,255,0.9);border:1px dashed #123c2d;color:#123c2d;font-size:10px;font-weight:700;padding:1px 5px;border-radius:999px;white-space:nowrap;transform:translate(-50%,-50%);">${text}</div>`,
            iconSize: [0, 0],
          }),
        }).addTo(grp);
      makeBadge([lat - dLat, lon], formatLength(plotWidthMm, unit));
      makeBadge([lat, lon + dLon], formatLength(plotDepthMm, unit));
    }
  }, [drawnPoints, lat, lon, plotWidthMm, plotDepthMm, unit]);

  // Render surrounding buildings & roads from real OpenStreetMap Overpass API.
  useEffect(() => {
    const grp = contextGroupRef.current;
    if (!grp) return;
    grp.clearLayers();
    if (!siteContext) return;

    for (const r of siteContext.roads) {
      L.polyline(r.coords, {
        color: "#434d47",
        weight: 4,
        opacity: 0.72,
        dashArray: "7 5",
      })
        .bindTooltip(`${r.name || r.highway || "Road"} (${r.side.toUpperCase()}, ${r.distance_m} m)`)
        .addTo(grp);
    }
    for (const b of siteContext.buildings) {
      L.polygon(b.coords, {
        color: "#b45f2d",
        weight: 1.8,
        fillColor: "#d9895b",
        fillOpacity: 0.35,
      })
        .bindTooltip(`${b.name || "Building"} (${b.side.toUpperCase()}, ${b.distance_m} m)`)
        .addTo(grp);
    }
  }, [siteContext]);

  const activeMaxNative = TILE_LAYERS[layer].maxNativeZoom;

  return (
    <div style={{ position: "absolute", inset: 0 }}>
      <div
        ref={hostRef}
        style={{
          position: "absolute",
          inset: 0,
          cursor: tool === "plot" ? "crosshair" : "grab",
          zIndex: 1,
        }}
      />
      <div
        style={{
          position: "absolute",
          bottom: 8,
          left: 10,
          zIndex: 440,
          background: "rgba(255,255,255,0.88)",
          border: "1px solid rgba(0,0,0,0.12)",
          borderRadius: 999,
          padding: "2px 8px",
          fontSize: "0.68rem",
          color: "#334155",
          pointerEvents: "none",
        }}
      >
        Zoom {currentZoom}×
        {currentZoom > activeMaxNative
          ? ` (enlarged from ${activeMaxNative}× native imagery)`
          : ` (native up to ${activeMaxNative}×)`}
      </div>
    </div>
  );
}
