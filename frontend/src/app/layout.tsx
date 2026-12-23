import type { Metadata } from "next";
import { StudioProvider } from "../components/StudioProvider";
import "./globals.css";

export const metadata: Metadata = {
  title: "ArchMind — Architectural Concept Studio",
  description:
    "Turn a plot and family brief into rule-checked, costed concept house designs derived from one canonical BuildingModel JSON.",
};

export default function RootLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  return (
    <html lang="en">
      <body>
        <StudioProvider>{children}</StudioProvider>
      </body>
    </html>
  );
}
