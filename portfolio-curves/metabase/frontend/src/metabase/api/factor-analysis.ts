import { t } from "ttag";

import {
  type Answer,
  type PortfolioAnalysis,
  isAnswer,
  isPortfolioAnalysis,
} from "metabase-types/guards/factor-analysis";
import { type Run, isRecord } from "metabase-types/guards/irrbb";

import { Api } from "./api";
import { listPortfolioRuns, loadPortfolioHistory } from "./teamPortfolio";
import { getErrorMessage } from "./utils/errors";

type Source = { run: string | null } | { sample: "demo" | "alternative" };
type Bundle = { report: PortfolioAnalysis | null; notice: string; runs: Run[] };
export type Fact = { id: string; text: string; source: string };
function matchesRuns(
  report: PortfolioAnalysis,
  dataset: Awaited<ReturnType<typeof loadPortfolioHistory>>,
) {
  const { team_runs, dataset_id } = report.provenance;
  return (
    team_runs.length === dataset.runs.length &&
    dataset.runs.every(
      (run) =>
        run.portfolio_id === dataset_id &&
        report.dates.includes(run.as_of) &&
        team_runs.some(
          (source) =>
            source.run_id === run.run_id &&
            source.snapshot_id === run.snapshot_id &&
            source.as_of === run.as_of &&
            source.revision === run.revision,
        ),
    )
  );
}

const endpoints = Api.injectEndpoints({
  endpoints: (builder) => ({
    getFactorDashboard: builder.query<Bundle, Source>({
      keepUnusedDataFor: 30,
      async queryFn(source, { signal }, _options, request) {
        let runs: Run[] = [];
        let dataset;
        if ("run" in source) {
          try {
            runs = await listPortfolioRuns(signal);
            dataset = await loadPortfolioHistory(runs, source.run, signal);
          } catch (error) {
            if (signal.aborted || source.run) {
              return { error };
            }
            const notice = getErrorMessage(
              error,
              t`Прогоны команды 1 недоступны.`,
            );
            return { data: { report: null, runs, notice } };
          }
          if (
            new Blob([JSON.stringify(dataset)]).size >
            4 * 1024 * 1024 - 100
          ) {
            return { error: { message: t`Данные превышают 4 МБ.` } };
          }
        }
        const result = await request({
          method: "POST",
          url: "/api/factor-analysis/report",
          body:
            "sample" in source
              ? { mode: source.sample }
              : { mode: "team-runs", dataset },
        });
        if (result.error) {
          const error = result.error;
          if (
            isRecord(error) &&
            (error.status === 403 || error.status === 401)
          ) {
            return {
              error: {
                message: t`Для запуска факторного анализа нужны права администратора.`,
              },
            };
          }
          return { error };
        }
        if (!isPortfolioAnalysis(result.data)) {
          return {
            error: { message: t`Некорректный ответ расчётного сервиса.` },
          };
        }
        if ("sample" in source) {
          const { provenance, dates } = result.data;
          const expected =
            source.sample === "alternative"
              ? "t1-alternative-two-snapshots"
              : "t1-portfolio-demo-v1";
          if (
            !provenance.synthetic ||
            provenance.dataset_id !== expected ||
            provenance.team_runs.length ||
            (source.sample === "alternative" && new Set(dates).size !== 2)
          ) {
            return {
              error: { message: t`Сервис вернул другой набор данных.` },
            };
          }
        }
        if (dataset && !matchesRuns(result.data, dataset)) {
          return {
            error: {
              message: t`Расчётный сервис вернул другие срезы или ревизии. Обновите данные.`,
            },
          };
        }
        return { data: { report: result.data, runs, notice: "" } };
      },
    }),
    askFactorDashboard: builder.mutation<
      Answer,
      { question: string; facts: Fact[]; history: string[] }
    >({
      query: (body) => ({
        url: "/api/factor-analysis/ask",
        method: "POST",
        body,
      }),
      transformResponse: (result: unknown) => {
        if (!isAnswer(result)) {
          throw new Error(t`Некорректный ответ ассистента.`);
        }
        return result;
      },
    }),
  }),
});
export const { useGetFactorDashboardQuery, useAskFactorDashboardMutation } =
  endpoints;
