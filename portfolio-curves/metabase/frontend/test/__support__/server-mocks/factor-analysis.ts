import fetchMock from "fetch-mock";

import { isPortfolioAnalysis } from "metabase-types/guards/factor-analysis";

import contract from "./factor-report.json";

type SetupOpts = {
  stale?: boolean;
  missingClosure?: boolean;
  wrongSample?: boolean;
};

export function setupFactorReport({
  stale = false,
  missingClosure = false,
  wrongSample = false,
}: SetupOpts = {}) {
  const { response, request } = contract;
  if (!isPortfolioAnalysis(response)) {
    throw new Error("Invalid factor report fixture");
  }
  const sample = {
    ...response,
    manifest: { ...response.manifest, source: "synthetic" },
    provenance: {
      ...response.provenance,
      dataset_id: "t1-alternative-two-snapshots",
      curve_source: "Синтетические кривые",
      synthetic: true,
      team_runs: [],
    },
  };
  fetchMock.post(
    "path:/api/factor-analysis/report",
    wrongSample ? response : sample,
    { body: { mode: "alternative" } },
  );
  fetchMock.post(
    "path:/api/factor-analysis/report",
    {
      ...sample,
      provenance: { ...sample.provenance, dataset_id: "t1-portfolio-demo-v1" },
    },
    { body: { mode: "demo" } },
  );
  const published = missingClosure
    ? {
        ...response,
        comparisons: response.comparisons.map((row) => ({
          ...row,
          complete: false,
          counts: { ...row.counts, excluded: 1 },
          composition: {
            ...row.composition,
            repayment: {
              ...row.composition.repayment,
              unconfirmed_closures: 1,
            },
          },
        })),
      }
    : response;
  fetchMock.post(
    "path:/api/factor-analysis/report",
    stale
      ? { ...response, provenance: { ...response.provenance, team_runs: [] } }
      : published,
  );
  return request;
}

export function setupPendingPortfolioRuns() {
  let finish: () => void = () => {};
  const pending = new Promise<number>((resolve) => {
    finish = () => resolve(502);
  });
  fetchMock.get("path:/dashboard/runs", () => pending);
  return finish;
}

export function setupFactorAnalysisAccessDenied() {
  fetchMock.post("path:/api/factor-analysis/report", {
    status: 403,
    body: { message: "Forbidden" },
  });
}

export function setupPublishedPortfolioRuns() {
  const runs = [
    [
      "10000000-0000-0000-0000-000000000002",
      "snap-b",
      "succeeded",
      "1",
      "2026-02-02",
      "2026-02-03",
    ],
    [
      "10000000-0000-0000-0000-000000000003",
      "another",
      "succeeded",
      "1",
      "2026-01-03",
      "2026-01-04",
    ],
    [
      "10000000-0000-0000-0000-000000000001",
      "snap-a",
      "succeeded",
      "1",
      "2026-01-02",
      "2026-01-03",
    ],
  ];
  fetchMock.get("path:/dashboard/runs", {
    runs,
    limits: {},
    tables: ["public.cp_runs"],
    date: "2026-02-02",
    storage: { free: 100, reserve: 20, cost: {} },
  });
  for (const [id, snapshot, state, , day] of runs) {
    const revision = "revision-" + day;
    const metadata = {
      run_id: id,
      state,
      results_ready: true,
      report_revision: revision,
      report_dttm: day,
      portfolio_id: snapshot === "another" ? "other" : "loans",
      snapshot_id: snapshot,
    };
    fetchMock.get(
      "path:/dashboard/table",
      { columns: ["body"], rows: [[metadata]], more: false },
      { query: { name: "public.cp_runs", run: id } },
    );
    if (snapshot === "another") {
      continue;
    }
    fetchMock.get("path:/v1/runs/" + id + "/summary", {
      revision,
      summary: { deals: 1, rows: 1, totals: [] },
    });
    fetchMock.get(
      "path:/v1/runs/" + id + "/details",
      {
        revision,
        rows: [
          {
            deal: "101",
            sequence: 0,
            date: "2026-12-31",
            event: "principal",
            amount: "100",
            currency: "643",
            scenario: "base",
          },
        ],
        next: "",
      },
      { query: { scenario: "base", revision, limit: "500" } },
    );
    fetchMock.get(
      "path:/dashboard/deals",
      {
        "101": {
          deal_id: "101",
          current_principal_amt: 100,
          interest_rate: 0.1,
          currency_id: 643,
          discriminator: 2,
          rate_type_cd: 1,
          deal_dttm: "2025-01-01",
          maturity_dttm: "2026-12-31",
          product: "loan",
        },
      },
      { query: { run: id, ids: "101" } },
    );
  }
}
