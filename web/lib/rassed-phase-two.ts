import { HEADING_KEYS, type AppliedFilters, type Heading, type HeadingKey } from "@/lib/rassed-dashboard";

/**
 * Mirror of the phase 2 payload of the insights contract (platform/modules/insights/contract.py, #77).
 * Every figure comes from the platform: Decimal values arrive as strings and are turned into numbers
 * to be drawn, nothing is added, capped or recomputed here. Dates stay ISO strings.
 */

export type ChartBasis = "sample" | "simulated" | "tracking";
export type LoadPlan = "optimised" | "current_practice";
export type CommitteeStatus = "computed" | "restricted" | "unavailable";

export type CommitteeLoadPoint = {
  kind: "commission" | "board";
  date: string;
  used: number;
  capacity: number;
  full: boolean;
};
export type CommitteeLoad = {
  optimised: CommitteeLoadPoint[];
  current_practice: CommitteeLoadPoint[];
  full_sessions: number;
  basis: "simulated";
  label: "simulé";
  filters_apply: false;
  assumption: string;
  heading: Heading;
};

export type PenaltyBar = {
  ref: string;
  state: string;
  days_late: number;
  /** Shares of the contract value, in percent, computed by the platform. */
  penalty_pct: number;
  uncapped_pct: number;
  /** The cap of THIS contract, as a share of its value. */
  cap_pct: number;
  capped: boolean;
  flags: string[];
};
export type PenaltyExposure = {
  as_of: string;
  bars: PenaltyBar[];
  contracts: number;
  late_contracts: number;
  capped_contracts: number;
  not_computable: number;
  basis: "sample";
  label: "simulé";
  filters_apply: false;
  heading: Heading;
};

export type BudgetPoint = { month: string; committed_cum: number; paid_cum: number };
export type BudgetSeries = {
  as_of: string;
  points: BudgetPoint[];
  committed_total: number;
  paid_total: number;
  undated: number;
  basis: "sample";
  label: "simulé";
  filters_apply: false;
  heading: Heading;
};

export type ZoneCounts = {
  lots: number;
  signed: number;
  open: number;
  expired: number;
  unsuccessful: number;
  validated: number;
  proposed: number;
};
export type ZoneProgress = ZoneCounts & { zone: string };
export type GovernorateProgress = ZoneCounts & { governorate: string | null; zones: ZoneProgress[] };
export type ZoneMapData = {
  as_of: string;
  governorates: GovernorateProgress[];
  unlocated: number;
  validated: number;
  proposed: number;
  applied: AppliedFilters;
  basis: "tracking";
  heading: Heading;
};

export type PhaseTwoCharts = {
  as_of: string;
  committee_load: CommitteeLoad | null;
  committee_load_status: CommitteeStatus;
  penalties: PenaltyExposure;
  budget: BudgetSeries;
  zones: ZoneMapData;
};

class Malformed extends Error {}

type Obj = Record<string, unknown>;

function obj(value: unknown, what: string): Obj {
  if (typeof value !== "object" || value === null || Array.isArray(value)) throw new Malformed(what);
  return value as Obj;
}
function list(value: unknown, what: string): unknown[] {
  if (!Array.isArray(value)) throw new Malformed(what);
  return value;
}
function str(value: unknown, what: string): string {
  if (typeof value !== "string") throw new Malformed(what);
  return value;
}
function int(value: unknown, what: string): number {
  if (typeof value !== "number" || !Number.isInteger(value)) throw new Malformed(what);
  return value;
}
function bool(value: unknown, what: string): boolean {
  if (typeof value !== "boolean") throw new Malformed(what);
  return value;
}
/** A Decimal: a number, or the string the API serialises it as ("9000.000"). */
function decimal(value: unknown, what: string): number {
  const n = typeof value === "string" && value.trim() !== "" ? Number(value) : value;
  if (typeof n !== "number" || !Number.isFinite(n)) throw new Malformed(what);
  return n;
}
function basis<T extends ChartBasis>(value: unknown, expected: T, what: string): T {
  if (value !== expected) throw new Malformed(`${what}.basis`);
  return expected;
}

function heading(value: unknown, what: string): Heading {
  const h = obj(value, what);
  const key = str(h.key, `${what}.key`);
  if (!(HEADING_KEYS as readonly string[]).includes(key)) throw new Malformed(`${what}.key`);
  const params = obj(h.params ?? {}, `${what}.params`) as Heading["params"];
  return { key: key as HeadingKey, params };
}

function loadPoint(value: unknown): CommitteeLoadPoint {
  const p = obj(value, "load point");
  const kind = str(p.kind, "load.kind");
  if (kind !== "commission" && kind !== "board") throw new Malformed("load.kind");
  return { kind, date: str(p.date, "load.date"), used: int(p.used, "load.used"), capacity: int(p.capacity, "load.capacity"), full: bool(p.full, "load.full") };
}

function committeeLoad(value: unknown): CommitteeLoad {
  const c = obj(value, "committee_load");
  basis(c.basis, "simulated", "committee_load");
  return {
    optimised: list(c.optimised, "optimised").map(loadPoint),
    current_practice: list(c.current_practice, "current_practice").map(loadPoint),
    full_sessions: int(c.full_sessions, "full_sessions"),
    basis: "simulated",
    label: "simulé",
    filters_apply: false,
    assumption: str(c.assumption, "assumption"),
    heading: heading(c.heading, "committee heading"),
  };
}

function penalties(value: unknown): PenaltyExposure {
  const p = obj(value, "penalties");
  basis(p.basis, "sample", "penalties");
  return {
    as_of: str(p.as_of, "penalties.as_of"),
    bars: list(p.bars, "bars").map((raw) => {
      const b = obj(raw, "bar");
      return {
        ref: str(b.ref, "bar.ref"),
        state: str(b.state, "bar.state"),
        days_late: int(b.days_late, "bar.days_late"),
        penalty_pct: decimal(b.penalty_pct, "bar.penalty_pct"),
        uncapped_pct: decimal(b.uncapped_pct, "bar.uncapped_pct"),
        cap_pct: decimal(b.cap_pct, "bar.cap_pct"),
        capped: bool(b.capped, "bar.capped"),
        flags: list(b.flags ?? [], "bar.flags").map((f) => str(f, "bar.flag")),
      };
    }),
    contracts: int(p.contracts, "penalties.contracts"),
    late_contracts: int(p.late_contracts, "penalties.late_contracts"),
    capped_contracts: int(p.capped_contracts, "capped_contracts"),
    not_computable: int(p.not_computable, "penalties.not_computable"),
    basis: "sample",
    label: "simulé",
    filters_apply: false,
    heading: heading(p.heading, "penalties heading"),
  };
}

function budget(value: unknown): BudgetSeries {
  const b = obj(value, "budget");
  basis(b.basis, "sample", "budget");
  return {
    as_of: str(b.as_of, "budget.as_of"),
    points: list(b.points, "points").map((raw) => {
      const p = obj(raw, "point");
      return { month: str(p.month, "point.month"), committed_cum: decimal(p.committed_cum, "committed_cum"), paid_cum: decimal(p.paid_cum, "paid_cum") };
    }),
    committed_total: decimal(b.committed_total, "committed_total"),
    paid_total: decimal(b.paid_total, "paid_total"),
    undated: int(b.undated, "undated"),
    basis: "sample",
    label: "simulé",
    filters_apply: false,
    heading: heading(b.heading, "budget heading"),
  };
}

function counts(o: Obj): ZoneCounts {
  return {
    lots: int(o.lots, "lots"),
    signed: int(o.signed, "signed"),
    open: int(o.open, "open"),
    expired: int(o.expired, "expired"),
    unsuccessful: int(o.unsuccessful, "unsuccessful"),
    validated: int(o.validated, "validated"),
    proposed: int(o.proposed, "proposed"),
  };
}

function zones(value: unknown): ZoneMapData {
  const z = obj(value, "zones");
  basis(z.basis, "tracking", "zones");
  return {
    as_of: str(z.as_of, "zones.as_of"),
    governorates: list(z.governorates, "governorates").map((raw) => {
      const g = obj(raw, "governorate");
      if (g.governorate !== null && typeof g.governorate !== "string") throw new Malformed("governorate.name");
      return {
        governorate: g.governorate as string | null,
        ...counts(g),
        zones: list(g.zones, "governorate.zones").map((rawZone) => {
          const zone = obj(rawZone, "zone");
          return { zone: str(zone.zone, "zone.name"), ...counts(zone) };
        }),
      };
    }),
    unlocated: int(z.unlocated, "unlocated"),
    validated: int(z.validated, "zones.validated"),
    proposed: int(z.proposed, "zones.proposed"),
    applied: obj(z.applied, "applied") as unknown as AppliedFilters,
    basis: "tracking",
    heading: heading(z.heading, "zones heading"),
  };
}

/**
 * The phase 2 payload, or null when it is not the shape the contract promises: the screen then says the data is
 * unavailable instead of drawing a wrong chart. `committee_load` may be null (restricted role or no solve).
 */
export function parsePhaseTwo(json: unknown): PhaseTwoCharts | null {
  try {
    const root = obj(json, "payload");
    const status = str(root.committee_load_status, "committee_load_status");
    if (status !== "computed" && status !== "restricted" && status !== "unavailable") throw new Malformed("status");
    return {
      as_of: str(root.as_of, "as_of"),
      committee_load: root.committee_load === null ? null : committeeLoad(root.committee_load),
      committee_load_status: status,
      penalties: penalties(root.penalties),
      budget: budget(root.budget),
      zones: zones(root.zones),
    };
  } catch (error) {
    if (error instanceof Malformed) return null;
    throw error;
  }
}

/** The committee chart plan chosen in the page's search parameters; anything else is the optimised plan. */
export function parseLoadPlan(value: string | string[] | undefined): LoadPlan {
  const first = Array.isArray(value) ? value[0] : value;
  return first === "current_practice" ? "current_practice" : "optimised";
}
