/**
 * CSV rate parser helper for UI status feedback only.
 * Authoritative material quantities, formulas, assumptions, and cost totals
 * come exclusively from the backend FastAPI engine (`POST /api/studio/cost`
 * and `POST /api/studio/cost/upload-csv`).
 */

export interface ImportedRate {
  itemKey: string;
  label: string;
  unit: string;
  rateLow: number | null;
  rateExpected: number | null;
  rateHigh: number | null;
  currency: string;
  source: string;
  effectiveDate: string;
  status: "VERIFIED" | "UNVERIFIED";
  notes: string;
}

function parseCsvLine(line: string): string[] {
  const out: string[] = [];
  let cur = "";
  let inQuotes = false;
  for (let i = 0; i < line.length; i++) {
    const ch = line[i];
    if (ch === '"') {
      if (inQuotes && line[i + 1] === '"') {
        cur += '"';
        i++;
      } else {
        inQuotes = !inQuotes;
      }
    } else if (ch === "," && !inQuotes) {
      out.push(cur.trim());
      cur = "";
    } else {
      cur += ch;
    }
  }
  out.push(cur.trim());
  return out;
}

const toNumOrNull = (val: string | undefined): number | null => {
  if (!val) return null;
  const n = Number(val.replace(/,/g, ""));
  return Number.isFinite(n) && n >= 0 ? n : null;
};

export function parseRatesCsv(csvText: string): Record<string, ImportedRate> {
  const lines = csvText
    .split(/\r?\n/)
    .map((l) => l.trim())
    .filter(Boolean);
  if (lines.length < 2) return {};
  const headers = parseCsvLine(lines[0]).map((h) => h.toLowerCase());
  const idx = (name: string) => headers.indexOf(name);
  const result: Record<string, ImportedRate> = {};

  for (let i = 1; i < lines.length; i++) {
    const cols = parseCsvLine(lines[i]);
    const itemKey = cols[idx("item_key")] ?? "";
    if (!itemKey) continue;
    const rateLow = toNumOrNull(cols[idx("rate_low")]);
    const rateExpected = toNumOrNull(cols[idx("rate_expected")]);
    const rateHigh = toNumOrNull(cols[idx("rate_high")]);
    const rawStatus = (cols[idx("status")] ?? "UNVERIFIED").toUpperCase();
    const effectiveDate = cols[idx("effective_date")] ?? "";
    const isVerified =
      rawStatus === "VERIFIED" &&
      rateExpected !== null &&
      effectiveDate.length > 0;
    result[itemKey] = {
      itemKey,
      label: cols[idx("label")] ?? itemKey,
      unit: cols[idx("unit")] ?? "",
      rateLow,
      rateExpected,
      rateHigh,
      currency: cols[idx("currency")] || "INR",
      source: cols[idx("source")] || "Imported CSV",
      effectiveDate,
      status: isVerified ? "VERIFIED" : "UNVERIFIED",
      notes: cols[idx("notes")] ?? "",
    };
  }
  return result;
}
