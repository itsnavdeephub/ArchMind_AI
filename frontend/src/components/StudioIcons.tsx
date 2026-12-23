"use client";

import type { SVGProps } from "react";

type IconProps = SVGProps<SVGSVGElement> & { size?: number };

const base = (size = 20, props?: IconProps) => ({
  width: size,
  height: size,
  viewBox: "0 0 24 24",
  fill: "none",
  stroke: "currentColor",
  strokeWidth: 1.75,
  strokeLinecap: "round" as const,
  strokeLinejoin: "round" as const,
  "aria-hidden": true,
  ...props,
});

export function ArchMindLogo({ size = 28 }: { size?: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 32 24" fill="none" aria-hidden="true">
      <path d="M2 20L10.5 6L16.5 16L13 20H2Z" fill="#123C2D" />
      <path d="M14.5 11.5L19.5 4L30 20H23L19.5 14L16.8 18" stroke="#123C2D" strokeWidth="3.2" strokeLinecap="round" strokeLinejoin="round" />
      <path d="M22.5 20L19 14.5L15.8 20H22.5Z" fill="#E2EAD9" />
    </svg>
  );
}

export const BriefIcon = ({ size, ...p }: IconProps) => (
  <svg {...base(size, p)}>
    <rect x="6" y="5" width="12" height="16" rx="2" />
    <path d="M9 5V4a1 1 0 011-1h4a1 1 0 011 1v1" />
    <path d="M9.5 11h5M9.5 15h3.5" />
  </svg>
);

export const SiteIcon = ({ size, ...p }: IconProps) => (
  <svg {...base(size, p)}>
    <path d="M12 21s-6-5.3-6-10a6 6 0 1112 0c0 4.7-6 10-6 10z" />
    <circle cx="12" cy="11" r="2.2" />
  </svg>
);

export const PlanIcon = ({ size, ...p }: IconProps) => (
  <svg {...base(size, p)}>
    <rect x="4" y="4" width="16" height="16" rx="1.5" />
    <path d="M4 11h8V4M12 15v5M12 11h4" />
  </svg>
);

export const ExteriorIcon = ({ size, ...p }: IconProps) => (
  <svg {...base(size, p)}>
    <path d="M12 3l8 4.5v9L12 21l-8-4.5v-9L12 3z" />
    <path d="M12 12l8-4.5M12 12v9M12 12L4 7.5" />
  </svg>
);

export const InteriorIcon = ({ size, ...p }: IconProps) => (
  <svg {...base(size, p)}>
    <path d="M6 12V8a3 3 0 013-3h6a3 3 0 013 3v4" />
    <path d="M4 13a2 2 0 014 0v2h8v-2a2 2 0 114 0v5H4v-5z" />
    <path d="M6 18v2M18 18v2" />
  </svg>
);

export const CostsIcon = ({ size, ...p }: IconProps) => (
  <svg {...base(size, p)}>
    <rect x="5" y="3" width="14" height="18" rx="2" />
    <path d="M8.5 7h7" />
    <circle cx="9.5" cy="12" r="0.8" fill="currentColor" />
    <circle cx="14.5" cy="12" r="0.8" fill="currentColor" />
    <circle cx="9.5" cy="16" r="0.8" fill="currentColor" />
    <circle cx="14.5" cy="16" r="0.8" fill="currentColor" />
  </svg>
);

export const GearIcon = ({ size, ...p }: IconProps) => (
  <svg {...base(size, p)}>
    <circle cx="12" cy="12" r="3" />
    <path d="M19.4 15a1.65 1.65 0 00.33 1.82l.06.06a2 2 0 01-2.83 2.83l-.06-.06a1.65 1.65 0 00-1.82-.33 1.65 1.65 0 00-1 1.51V21a2 2 0 01-4 0v-.09a1.65 1.65 0 00-1-1.51 1.65 1.65 0 00-1.82.33l-.06.06a2 2 0 01-2.83-2.83l.06-.06a1.65 1.65 0 00.33-1.82 1.65 1.65 0 00-1.51-1H3a2 2 0 010-4h.09a1.65 1.65 0 001.51-1 1.65 1.65 0 00-.33-1.82l-.06-.06a2 2 0 012.83-2.83l.06.06a1.65 1.65 0 001.82.33H9a1.65 1.65 0 001-1.51V3a2 2 0 014 0v.09a1.65 1.65 0 001 1.51 1.65 1.65 0 001.82-.33l.06-.06a2 2 0 012.83 2.83l-.06.06a1.65 1.65 0 00-.33 1.82V9c.26.6.85 1 1.51 1H21a2 2 0 010 4h-.09a1.65 1.65 0 00-1.51 1z" />
  </svg>
);

export const CloudCheckIcon = ({ size, ...p }: IconProps) => (
  <svg {...base(size, p)}>
    <path d="M6.5 18h11a4 4 0 00.7-7.9A5.5 5.5 0 007.4 8.7 3.8 3.8 0 006.5 18z" />
    <path d="M9.5 13l1.8 1.8 3.7-3.7" />
  </svg>
);

export const UndoIcon = ({ size, ...p }: IconProps) => (
  <svg {...base(size, p)}>
    <path d="M9 14L4 9l5-5" />
    <path d="M4 9h10.5a5.5 5.5 0 010 11H11" />
  </svg>
);

export const RedoIcon = ({ size, ...p }: IconProps) => (
  <svg {...base(size, p)}>
    <path d="M15 14l5-5-5-5" />
    <path d="M20 9H9.5a5.5 5.5 0 000 11H13" />
  </svg>
);

export const ExportArrowIcon = ({ size, ...p }: IconProps) => (
  <svg {...base(size, p)}>
    <path d="M7 17L17 7M9 7h8v8" />
  </svg>
);

export const ChevronDownIcon = ({ size = 16, ...p }: IconProps) => (
  <svg {...base(size, p)}>
    <path d="M6 9l6 6 6-6" />
  </svg>
);

export const ChevronRightIcon = ({ size = 16, ...p }: IconProps) => (
  <svg {...base(size, p)}>
    <path d="M9 6l6 6-6 6" />
  </svg>
);

export const SparkleIcon = ({ size = 18, ...p }: IconProps) => (
  <svg {...base(size, p)}>
    <path d="M12 3l1.8 5.2L19 10l-5.2 1.8L12 17l-1.8-5.2L5 10l5.2-1.8L12 3z" />
    <path d="M19 4v3M17.5 5.5h3" />
  </svg>
);

export const ArrowUpIcon = ({ size = 16, ...p }: IconProps) => (
  <svg {...base(size, p)}>
    <path d="M12 19V5M6 11l6-6 6 6" />
  </svg>
);

export const ArrowRightIcon = ({ size = 16, ...p }: IconProps) => (
  <svg {...base(size, p)}>
    <path d="M5 12h14M13 6l6 6-6 6" />
  </svg>
);

export const CheckIcon = ({ size = 15, ...p }: IconProps) => (
  <svg {...base(size, p)}>
    <path d="M5 12.5l4.2 4.2L19 7" />
  </svg>
);

export const ClockIcon = ({ size = 15, ...p }: IconProps) => (
  <svg {...base(size, p)}>
    <circle cx="12" cy="12" r="9" />
    <path d="M12 7v5l3 2" />
  </svg>
);

export const PlusIcon = ({ size = 16, ...p }: IconProps) => (
  <svg {...base(size, p)}>
    <path d="M12 5v14M5 12h14" />
  </svg>
);

export const MinusIcon = ({ size = 16, ...p }: IconProps) => (
  <svg {...base(size, p)}>
    <path d="M5 12h14" />
  </svg>
);

export const ExpandIcon = ({ size = 16, ...p }: IconProps) => (
  <svg {...base(size, p)}>
    <path d="M15 3h6v6M9 21H3v-6M21 3l-7 7M3 21l7-7" />
  </svg>
);

export const WalkIcon = ({ size = 18, ...p }: IconProps) => (
  <svg {...base(size, p)}>
    <circle cx="13" cy="5" r="1.8" />
    <path d="M10 10l3-1 3 3-2.5 2 1 6M10 10l-2 4M11 14l-3 6" />
  </svg>
);

export const SunIcon = ({ size = 18, ...p }: IconProps) => (
  <svg {...base(size, p)}>
    <circle cx="12" cy="12" r="4" />
    <path d="M12 2v2M12 20v2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M2 12h2M20 12h2M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4" />
  </svg>
);

export const PanIcon = ({ size = 17, ...p }: IconProps) => (
  <svg {...base(size, p)}>
    <path d="M12 3v18M3 12h18M9 6l3-3 3 3M9 18l3 3 3-3M6 9l-3 3 3 3M18 9l3 3-3 3" />
  </svg>
);

export const OrbitIcon = ({ size = 17, ...p }: IconProps) => (
  <svg {...base(size, p)}>
    <path d="M21 12a9 9 0 00-15.5-6.2L3 8" />
    <path d="M3 3v5h5" />
    <path d="M3 12a9 9 0 0015.5 6.2L21 16" />
    <path d="M21 21v-5h-5" />
  </svg>
);

export const ZoomIcon = ({ size = 17, ...p }: IconProps) => (
  <svg {...base(size, p)}>
    <circle cx="11" cy="11" r="6.5" />
    <path d="M16 16l5 5M11 8.5v5M8.5 11h5" />
  </svg>
);

export const CameraIcon = ({ size = 17, ...p }: IconProps) => (
  <svg {...base(size, p)}>
    <path d="M4 8h3l2-2h6l2 2h3v10a2 2 0 01-2 2H6a2 2 0 01-2-2V8z" />
    <circle cx="12" cy="13" r="3" />
  </svg>
);

export const UploadIcon = ({ size = 16, ...p }: IconProps) => (
  <svg {...base(size, p)}>
    <path d="M12 16V4M7 9l5-5 5 5M4 20h16" />
  </svg>
);

export const PencilIcon = ({ size = 15, ...p }: IconProps) => (
  <svg {...base(size, p)}>
    <path d="M4 20h4l10.5-10.5a2.1 2.1 0 00-3-3L5 17v3z" />
  </svg>
);

export const CrosshairIcon = ({ size = 16, ...p }: IconProps) => (
  <svg {...base(size, p)}>
    <circle cx="12" cy="12" r="6" />
    <path d="M12 2v4M12 18v4M2 12h4M18 12h4" />
  </svg>
);

export const SearchIcon = ({ size = 16, ...p }: IconProps) => (
  <svg {...base(size, p)}>
    <circle cx="11" cy="11" r="7" />
    <path d="M16.5 16.5L21 21" />
  </svg>
);

export const FacingIcon = ({ size = 16, ...p }: IconProps) => (
  <svg {...base(size, p)}>
    <path d="M20 4L3 11l7 3 3 7 7-17z" />
  </svg>
);

export const PolygonIcon = ({ size = 16, ...p }: IconProps) => (
  <svg {...base(size, p)}>
    <rect x="6" y="6" width="12" height="12" rx="1" strokeDasharray="3 2" />
    <circle cx="6" cy="6" r="1.5" fill="currentColor" />
    <circle cx="18" cy="6" r="1.5" fill="currentColor" />
    <circle cx="6" cy="18" r="1.5" fill="currentColor" />
    <circle cx="18" cy="18" r="1.5" fill="currentColor" />
  </svg>
);

export const LayersIcon = ({ size = 16, ...p }: IconProps) => (
  <svg {...base(size, p)}>
    <path d="M12 3l9 5-9 5-9-5 9-5z" />
    <path d="M3 13l9 5 9-5" />
  </svg>
);

export const CursorIcon = ({ size = 17, ...p }: IconProps) => (
  <svg {...base(size, p)}>
    <path d="M6 4l13 7-6 2-2 6-5-15z" />
  </svg>
);

export const WallToolIcon = ({ size = 17, ...p }: IconProps) => (
  <svg {...base(size, p)}>
    <path d="M5 19V7h10M15 7v8h4" />
  </svg>
);

export const DoorToolIcon = ({ size = 17, ...p }: IconProps) => (
  <svg {...base(size, p)}>
    <path d="M7 20V5a11 11 0 0111 11v4H7z" />
  </svg>
);

export const WindowToolIcon = ({ size = 17, ...p }: IconProps) => (
  <svg {...base(size, p)}>
    <rect x="4" y="4" width="16" height="16" rx="1" />
    <path d="M12 4v16M4 12h16" />
  </svg>
);

export const MeasureToolIcon = ({ size = 17, ...p }: IconProps) => (
  <svg {...base(size, p)}>
    <path d="M4 17L17 4l3 3L7 20l-3-3z" />
    <path d="M9 12l2 2M12 9l2 2" />
  </svg>
);

export const SofaIcon = ({ size = 17, ...p }: IconProps) => (
  <svg {...base(size, p)}>
    <path d="M5 12V9a2 2 0 012-2h10a2 2 0 012 2v3" />
    <path d="M3 13a2 2 0 014 0v2h10v-2a2 2 0 114 0v4H3v-4z" />
  </svg>
);

export const DiningIcon = ({ size = 17, ...p }: IconProps) => (
  <svg {...base(size, p)}>
    <path d="M4 10h16M7 10v8M17 10v8M2 13v5M22 13v5" />
  </svg>
);

export const KitchenIcon = ({ size = 17, ...p }: IconProps) => (
  <svg {...base(size, p)}>
    <path d="M5 10h14v7a3 3 0 01-3 3H8a3 3 0 01-3-3v-7z" />
    <path d="M3 10h18M9 6h6" />
  </svg>
);

export const BedIcon = ({ size = 17, ...p }: IconProps) => (
  <svg {...base(size, p)}>
    <path d="M3 18V7M21 18v-5a2 2 0 00-2-2H3M3 15h18" />
    <path d="M7 11V9a1 1 0 011-1h3a1 1 0 011 1v2" />
  </svg>
);

export const CourtyardIcon = ({ size = 17, ...p }: IconProps) => (
  <svg {...base(size, p)}>
    <path d="M12 21V9" />
    <path d="M12 13c-3 0-5-2.5-5-5.5 3 0 5 2 5 5.5zM12 11c3 0 5-2.5 5-5.5-3 0-5 2-5 5.5z" />
  </svg>
);

export const CoffeeTableIcon = ({ size = 17, ...p }: IconProps) => (
  <svg {...base(size, p)}>
    <rect x="4" y="9" width="16" height="3" rx="1" />
    <path d="M7 12v6M17 12v6" />
  </svg>
);

export const CampusIcon = ({ size = 20, ...p }: IconProps) => (
  <svg {...base(size, p)}>
    <rect x="3" y="8" width="7" height="13" rx="1" />
    <rect x="14" y="3" width="7" height="18" rx="1" />
    <path d="M6 12h1M6 16h1M17 7h1M17 11h1M17 15h1" />
  </svg>
);

export function roomIconFor(roomType: string) {
  switch (roomType) {
    case "living":
    case "foyer":
      return <SofaIcon size={17} />;
    case "dining":
      return <DiningIcon size={17} />;
    case "kitchen":
    case "utility":
      return <KitchenIcon size={17} />;
    case "bedroom":
    case "master_bedroom":
      return <BedIcon size={17} />;
    case "courtyard":
    case "balcony":
      return <CourtyardIcon size={17} />;
    default:
      return <PlanIcon size={17} />;
  }
}
