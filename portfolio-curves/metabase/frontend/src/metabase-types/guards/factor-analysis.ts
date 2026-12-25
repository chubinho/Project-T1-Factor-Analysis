import { isRecord } from "./irrbb";

type NullableNumber = number | null;
const numeric = (value: unknown): value is number =>
  typeof value === "number" && Number.isFinite(value);
const nullable = (value: unknown): value is NullableNumber =>
  value === null || numeric(value);
const strings = (value: unknown): value is string[] =>
  Array.isArray(value) &&
  value.every((item: unknown) => typeof item === "string");

type Profile = {
  count: number;
  outstanding: NullableNumber;
  weighted_rate: NullableNumber;
  weighted_years: NullableNumber;
};

type NewDeal = {
  deal_id: string;
  product: string;
  payment_type: string;
  rate_type: string;
  annual_rate: NullableNumber;
  outstanding: NullableNumber;
  maturity: string;
  contribution: number;
};

type NewGroup = Profile & {
  product: string;
  payment_type: string;
  rate_type: string;
  contribution: number;
};

type ScheduleDelta = {
  from: string;
  to: string;
  passed: Record<string, number>;
  passed_events: number;
  old_remaining_events: number;
  new_remaining_events: number;
  changed_keys: number;
  max_amount_difference: number;
};
function isSchedule(row: unknown): row is ScheduleDelta {
  return (
    isRecord(row) &&
    typeof row.from === "string" &&
    typeof row.to === "string" &&
    isRecord(row.passed) &&
    Object.values(row.passed).every(numeric) &&
    numeric(row.passed_events) &&
    numeric(row.old_remaining_events) &&
    numeric(row.new_remaining_events) &&
    numeric(row.changed_keys) &&
    numeric(row.max_amount_difference)
  );
}
type Deal = {
  schedule_comparison?: ScheduleDelta;
  deal_id: string;
  status: string;
  pv_a: NullableNumber;
  pv_b: NullableNumber;
  contribution: NullableNumber;
  reason: string | null;
  factors: Record<string, number>;
};

export type PortfolioAnalysis = {
  dates: string[];
  default_a: string;
  default_b: string;
  levels: number[];
  scenarios: Record<string, Scenario>;
  snapshots: Record<string, Snapshot>;
  comparisons: PortfolioAnalysis["comparison"][];
  components: Record<string, string>;
  features: Record<string, string>;
  manifest: {
    methods: Record<string, string>;
    currency: string;
    source: string;
  };
  assistant_available: boolean;
  comparison: {
    date_a: string;
    date_b: string;
    pv_a: NullableNumber;
    pv_b: NullableNumber;
    delta: NullableNumber;
    counts: { common: number; new: number; exited: number; excluded: number };
    components: Record<string, NullableNumber> & { residual: NullableNumber };
    node_effects?: number[];
    tolerance_rub: number;
    complete: boolean;
    explanation: string;
    ranking: { factor: string; amount: number }[];
    deals: Deal[];
    warnings: string[];
    composition: {
      a: Profile;
      b: Profile;
      complete: boolean;
      delta: Omit<Profile, "count">;
      new_deals_date: string;
      new_deals: NewDeal[];
      new_groups: NewGroup[];
      repayment: {
        scheduled_principal_pv: number;
        prepayment_pv: number;
        other_expired_pv: number;
        closure_pv: number;
        unconfirmed_closures: number;
        prepayment_observed: boolean;
      };
    };
  };
  history: History;
  parallel_shift: {
    date: string;
    market_bps: number;
    pv_base: NullableNumber;
    pv_stress: NullableNumber;
    delta: NullableNumber;
    complete: boolean;
    count: number;
  };
  provenance: {
    dataset_id: string;
    dashboard_revision: string;
    synthetic: boolean;
    curve_source: string;
    curves: { date: string; id: string; version: string }[];
    team_runs: {
      as_of: string;
      run_id: string;
      snapshot_id: string;
      revision: string;
    }[];
  };
};

function isProfileValues(value: unknown): value is Omit<Profile, "count"> {
  return (
    isRecord(value) &&
    nullable(value.outstanding) &&
    nullable(value.weighted_rate) &&
    nullable(value.weighted_years)
  );
}

function isProfile(value: unknown): value is Profile {
  return isRecord(value) && numeric(value.count) && isProfileValues(value);
}

function isComposition(
  value: unknown,
): value is PortfolioAnalysis["comparison"]["composition"] {
  if (
    !isRecord(value) ||
    !isProfile(value.a) ||
    !isProfile(value.b) ||
    !isProfileValues(value.delta) ||
    typeof value.complete !== "boolean" ||
    typeof value.new_deals_date !== "string" ||
    !Array.isArray(value.new_deals) ||
    !Array.isArray(value.new_groups) ||
    !isRecord(value.repayment)
  ) {
    return false;
  }
  const repayment = value.repayment;
  return (
    numeric(repayment.scheduled_principal_pv) &&
    numeric(repayment.prepayment_pv) &&
    numeric(repayment.other_expired_pv) &&
    numeric(repayment.closure_pv) &&
    numeric(repayment.unconfirmed_closures) &&
    Number.isInteger(repayment.unconfirmed_closures) &&
    repayment.unconfirmed_closures >= 0 &&
    typeof repayment.prepayment_observed === "boolean" &&
    value.new_deals.every(
      (row: unknown) =>
        isRecord(row) &&
        typeof row.deal_id === "string" &&
        typeof row.maturity === "string" &&
        typeof row.product === "string" &&
        typeof row.payment_type === "string" &&
        typeof row.rate_type === "string" &&
        nullable(row.annual_rate) &&
        nullable(row.outstanding) &&
        numeric(row.contribution),
    ) &&
    value.new_groups.every(
      (row: unknown) =>
        isRecord(row) &&
        typeof row.product === "string" &&
        typeof row.payment_type === "string" &&
        typeof row.rate_type === "string" &&
        numeric(row.contribution) &&
        isProfile(row),
    )
  );
}

function isComparison(
  value: unknown,
): value is PortfolioAnalysis["comparison"] {
  return (
    isRecord(value) &&
    typeof value.date_a === "string" &&
    typeof value.date_b === "string" &&
    nullable(value.pv_a) &&
    nullable(value.pv_b) &&
    nullable(value.delta) &&
    typeof value.complete === "boolean" &&
    typeof value.explanation === "string" &&
    numeric(value.tolerance_rub) &&
    strings(value.warnings) &&
    isRecord(value.components) &&
    nullable(value.components.residual) &&
    Object.values(value.components).every(nullable) &&
    (value.node_effects === undefined || numbers(value.node_effects)) &&
    isRecord(value.counts) &&
    numeric(value.counts.common) &&
    numeric(value.counts.new) &&
    numeric(value.counts.exited) &&
    numeric(value.counts.excluded) &&
    Array.isArray(value.ranking) &&
    value.ranking.every(
      (row: unknown) =>
        isRecord(row) && typeof row.factor === "string" && numeric(row.amount),
    ) &&
    Array.isArray(value.deals) &&
    value.deals.every(
      (row: unknown) =>
        isRecord(row) &&
        typeof row.deal_id === "string" &&
        typeof row.status === "string" &&
        nullable(row.pv_a) &&
        nullable(row.pv_b) &&
        nullable(row.contribution) &&
        (row.reason === null || typeof row.reason === "string") &&
        (row.schedule_comparison === undefined ||
          isSchedule(row.schedule_comparison)) &&
        isRecord(row.factors) &&
        Object.values(row.factors).every(numeric),
    ) &&
    isComposition(value.composition)
  );
}

export function isPortfolioAnalysis(
  value: unknown,
): value is PortfolioAnalysis {
  if (
    !isRecord(value) ||
    !strings(value.dates) ||
    !value.dates.length ||
    typeof value.default_a !== "string" ||
    !value.dates.includes(value.default_a) ||
    typeof value.default_b !== "string" ||
    !value.dates.includes(value.default_b) ||
    !numbers(value.levels) ||
    !value.levels.includes(0) ||
    !stringMap(value.components) ||
    !stringMap(value.features) ||
    !isRecord(value.manifest) ||
    !stringMap(value.manifest.methods) ||
    typeof value.manifest.currency !== "string" ||
    typeof value.manifest.source !== "string" ||
    !Array.isArray(value.comparisons) ||
    !value.comparisons.every(isComparison) ||
    !isHistory(value.history) ||
    !checkDates(value.dates, value.scenarios, value.snapshots, value.levels) ||
    typeof value.assistant_available !== "boolean" ||
    !isComparison(value.comparison) ||
    !isRecord(value.parallel_shift) ||
    !isRecord(value.provenance)
  ) {
    return false;
  }
  const { parallel_shift: shift, provenance } = value;
  return (
    typeof shift.date === "string" &&
    numeric(shift.market_bps) &&
    nullable(shift.pv_base) &&
    nullable(shift.pv_stress) &&
    nullable(shift.delta) &&
    numeric(shift.count) &&
    typeof shift.complete === "boolean" &&
    typeof provenance.dataset_id === "string" &&
    typeof provenance.dashboard_revision === "string" &&
    typeof provenance.curve_source === "string" &&
    typeof provenance.synthetic === "boolean" &&
    Array.isArray(provenance.curves) &&
    provenance.curves.every(
      (row: unknown) =>
        isRecord(row) &&
        typeof row.date === "string" &&
        typeof row.id === "string" &&
        typeof row.version === "string",
    ) &&
    Array.isArray(provenance.team_runs) &&
    provenance.team_runs.every(
      (row: unknown) =>
        isRecord(row) &&
        typeof row.as_of === "string" &&
        typeof row.run_id === "string" &&
        typeof row.revision === "string" &&
        typeof row.snapshot_id === "string",
    )
  );
}

export type Comparison = PortfolioAnalysis["comparison"];
export type Scope = {
  values: Record<number, Record<number, number>>;
  eligible: boolean;
  reason: string | null;
};
export type Scenario = {
  portfolio: Scope | null;
  scopes: Record<string, Scope>;
  warnings: string[];
  excluded: Record<string, string>;
  coverage_complete: boolean;
};
export type Flow = {
  payment_date: string;
  amount: number;
  flow_type: string;
  source_type?: string;
};
export type Contract = {
  status: string;
  outstanding: NullableNumber;
  annual_rate: NullableNumber;
  maturity: string;
  rate_type: string;
  payment_type: string;
  flows: Flow[];
  pv: NullableNumber;
  error: string | null;
  warning: string | null;
};
export type Snapshot = {
  deals: Record<string, Contract>;
  curve: {
    curve_id: string;
    curve_version: string;
    tenors: number[];
    rates: number[];
    discount_factors?: number[];
  };
};
type Score = { mae: number; rmse: number };
type Importance = {
  feature: string;
  mean: NullableNumber;
  std: NullableNumber;
  reason: string | null;
};
type History =
  | { status: "insufficient"; reason: string }
  | {
      status: "ok";
      train_n: number;
      test_n: number;
      fit: Record<string, Score>;
      per_period: {
        period: string;
        n: number;
        linear: Score;
        nonlinear: Score;
      }[];
      importance: Importance[];
      importance_per_period: Record<string, Importance[]>;
      nonlinear: {
        feature: string;
        status: string;
        responses: {
          period: string;
          points: { level: number; mean: number; linear: number; n: number }[];
        }[];
      }[];
      interactions: {
        feature_a: string;
        feature_b: string;
        status: string;
        responses: {
          period: string;
          interaction: number;
          cells: {
            a: string | number;
            b: string | number;
            n: number;
            mean: number;
          }[];
        }[];
      }[];
    };
const str = (v: unknown) => typeof v === "string";
const maybeText = (v: unknown) => v === null || str(v);
const list = (v: unknown, test: (row: unknown) => boolean) =>
  Array.isArray(v) && v.every(test);
const numbers = (v: unknown): v is number[] => list(v, numeric);
const dict = (v: unknown, test: (row: unknown) => boolean) =>
  isRecord(v) && Object.values(v).every(test);
const stringMap = (v: unknown) => dict(v, str);
const score = (v: unknown) => isRecord(v) && numeric(v.mae) && numeric(v.rmse);
const importance = (v: unknown) =>
  list(
    v,
    (i) =>
      isRecord(i) &&
      str(i.feature) &&
      nullable(i.mean) &&
      nullable(i.std) &&
      maybeText(i.reason),
  );
function isHistory(h: unknown): h is History {
  if (!isRecord(h)) {
    return false;
  }
  if (h.status === "insufficient") {
    return str(h.reason);
  }
  return (
    h.status === "ok" &&
    numeric(h.train_n) &&
    numeric(h.test_n) &&
    dict(h.fit, score) &&
    list(
      h.per_period,
      (p) =>
        isRecord(p) &&
        str(p.period) &&
        numeric(p.n) &&
        score(p.linear) &&
        score(p.nonlinear),
    ) &&
    importance(h.importance) &&
    dict(h.importance_per_period, importance) &&
    list(
      h.nonlinear,
      (x) =>
        isRecord(x) &&
        str(x.feature) &&
        str(x.status) &&
        list(
          x.responses,
          (r) =>
            isRecord(r) &&
            str(r.period) &&
            list(
              r.points,
              (p) =>
                isRecord(p) &&
                numeric(p.level) &&
                numeric(p.mean) &&
                numeric(p.linear) &&
                numeric(p.n),
            ),
        ),
    ) &&
    list(
      h.interactions,
      (x) =>
        isRecord(x) &&
        str(x.feature_a) &&
        str(x.feature_b) &&
        str(x.status) &&
        list(
          x.responses,
          (r) =>
            isRecord(r) &&
            str(r.period) &&
            numeric(r.interaction) &&
            list(
              r.cells,
              (c) =>
                isRecord(c) &&
                (str(c.a) || numeric(c.a)) &&
                (str(c.b) || numeric(c.b)) &&
                numeric(c.mean) &&
                numeric(c.n),
            ),
        ),
    )
  );
}
function isContract(d: unknown) {
  return (
    isRecord(d) &&
    str(d.status) &&
    nullable(d.outstanding) &&
    nullable(d.annual_rate) &&
    str(d.maturity) &&
    str(d.rate_type) &&
    str(d.payment_type) &&
    nullable(d.pv) &&
    maybeText(d.error) &&
    maybeText(d.warning) &&
    list(
      d.flows,
      (f) =>
        isRecord(f) &&
        str(f.payment_date) &&
        numeric(f.amount) &&
        str(f.flow_type) &&
        (f.source_type === undefined || str(f.source_type)),
    )
  );
}
function checkDates(
  dates: string[],
  scenarios: unknown,
  snapshots: unknown,
  levels: unknown,
) {
  if (!isRecord(scenarios) || !isRecord(snapshots) || !Array.isArray(levels)) {
    return false;
  }
  function validScope(scope: unknown) {
    if (
      !isRecord(scope) ||
      typeof scope.eligible !== "boolean" ||
      !maybeText(scope.reason)
    ) {
      return false;
    }
    const grid = scope.values;
    if (!isRecord(grid) || !isRecord(grid[0]) || !numeric(grid[0][0])) {
      return false;
    }
    const shifts = Object.keys(grid[0]);
    return (
      Array.isArray(levels) &&
      levels.every((m: unknown) => {
        if (!numeric(m)) {
          return false;
        }
        const row = grid[m];
        return isRecord(row) && shifts.every((k) => numeric(row[k]));
      })
    );
  }
  return dates.every((day) => {
    const s = scenarios[day],
      snap = snapshots[day];
    if (
      !isRecord(s) ||
      !isRecord(snap) ||
      !isRecord(snap.curve) ||
      !isRecord(snap.deals) ||
      !isRecord(s.scopes)
    ) {
      return false;
    }
    const { curve, deals } = snap;
    return (
      str(curve.curve_id) &&
      str(curve.curve_version) &&
      Array.isArray(curve.tenors) &&
      curve.tenors.length > 0 &&
      numbers(curve.tenors) &&
      Array.isArray(curve.rates) &&
      curve.rates.length === curve.tenors.length &&
      numbers(curve.rates) &&
      (curve.discount_factors === undefined ||
        (Array.isArray(curve.discount_factors) &&
          curve.discount_factors.length === curve.tenors.length &&
          numbers(curve.discount_factors))) &&
      dict(deals, isContract) &&
      Object.keys(s.scopes).every((id) => Object.hasOwn(deals, id)) &&
      dict(s.scopes, validScope) &&
      (s.portfolio === null || validScope(s.portfolio)) &&
      strings(s.warnings) &&
      stringMap(s.excluded) &&
      typeof s.coverage_complete === "boolean"
    );
  });
}

export type Answer = { blocks: { text: string; refs: string[] }[] };
export function isAnswer(value: unknown): value is Answer {
  return (
    isRecord(value) &&
    list(value.blocks, (b) => isRecord(b) && str(b.text) && strings(b.refs))
  );
}
