import { type ReactNode, useEffect, useState } from "react";
import { t } from "ttag";

import { useGetFactorDashboardQuery } from "metabase/api/factor-analysis";
import { getErrorMessage } from "metabase/api/utils/errors";
import { useDispatch, useSelector } from "metabase/redux";
import { openNavbar } from "metabase/redux/app";
import { useSearchParams } from "metabase/router";
import { getIsNavbarOpen } from "metabase/selectors/app";
import { Icon } from "metabase/ui";
import type { PortfolioAnalysis } from "metabase-types/guards/factor-analysis";
import type { Run } from "metabase-types/guards/irrbb";

import { DateComparison } from "./DateComparison";
import { DealAnalysis } from "./DealAnalysis";
import F from "./FactorAnalysisPage.module.css";
import { FactorImportance } from "./FactorImportance";
import { formatReportDate } from "./Portfolio";

function MenuButton() {
  const dispatch = useDispatch();
  const open = useSelector(getIsNavbarOpen);
  if (open) {
    return null;
  }
  return (
    <button
      type="button"
      className={F.menuButton}
      aria-label={t`Открыть меню разделов`}
      onClick={() => dispatch(openNavbar())}
    >
      <Icon name="burger" size={16} />
      {t`Меню`}
    </button>
  );
}

// Only preview demo data on loopback. A slow gateway must never replace a
// requested run or a published dashboard with a synthetic portfolio.
function useLocalPreview(enabled: boolean, waiting: boolean) {
  const [delayed, setDelayed] = useState(false);
  useEffect(() => {
    if (!enabled || !waiting) {
      setDelayed(false);
      return;
    }
    const timer = setTimeout(() => setDelayed(true), 300);
    return () => clearTimeout(timer);
  }, [enabled, waiting]);
  return useGetFactorDashboardQuery(
    { sample: "demo" },
    {
      skip: !enabled || (waiting && !delayed),
    },
  );
}

export function FactorAnalysisPage() {
  const [params, setParams] = useSearchParams();
  const selected = params.get("run");
  return (
    <FactorSource
      key={selected}
      selected={selected}
      select={(id) => setParams(id ? { run: id } : {})}
    />
  );
}

type Selection = {
  selected: string | null;
  select: (id: string) => void;
};

function FactorSource({ selected, select }: Selection) {
  const [alternative, setAlternative] = useState(false);
  const [tab, setTab] = useState(0);
  const live = useGetFactorDashboardQuery(
    alternative ? { sample: "alternative" } : { run: selected },
  );
  const result = live.currentData;
  const local = ["127.0.0.1", "localhost", "[::1]"].includes(
    window.location.hostname,
  );
  const allowDemo =
    !alternative && local && !selected && !result?.report && !live.error;
  const demo = useLocalPreview(allowDemo, !result);
  const report =
    result?.report ?? (allowDemo ? demo.currentData?.report : null);
  const error =
    live.error ??
    (result?.notice ? (local ? demo.error : result.notice) : null);
  const switchSource = (
    <button
      className={F.sample}
      type="button"
      onClick={() => setAlternative(!alternative)}
    >
      {alternative
        ? t`Вернуться к портфелю`
        : t`Синтетический пример на две даты`}
    </button>
  );
  const reload = () => {
    live.refetch();
    if (allowDemo && demo.error) {
      demo.refetch();
    }
  };

  return (
    <main className={F.page}>
      {!report && <MenuButton />}
      {error != null && report && (
        <p role="alert">{t`Обновить данные не удалось. Показан предыдущий расчёт.`}</p>
      )}
      {report ? (
        <Dashboard
          key={JSON.stringify([selected, report.provenance])}
          report={report}
          runs={result?.runs ?? []}
          selected={selected}
          select={select}
          tab={tab}
          setTab={setTab}
          switchSource={switchSource}
          busy={live.isFetching || demo.isFetching}
          reload={reload}
        />
      ) : error ? (
        <div className={F.panel}>
          <p role="alert">
            {getErrorMessage(error, t`Не удалось загрузить факторный анализ.`)}
          </p>
          <button onClick={reload}>{t`Повторить`}</button>
          {selected && !alternative && (
            <button
              onClick={() => select("")}
            >{t`К последнему портфелю`}</button>
          )}
          <details className={F.meta}>
            <summary>{t`Источники и методика`}</summary>
            {switchSource}
          </details>
        </div>
      ) : (
        <p role="status">{t`Загружаем сделки и кривые…`}</p>
      )}
    </main>
  );
}

function Dashboard({
  report,
  runs,
  busy,
  reload,
  selected,
  select,
  tab,
  setTab,
  switchSource,
}: Selection & {
  report: PortfolioAnalysis;
  runs: Run[];
  busy: boolean;
  reload: () => void;
  tab: number;
  setTab: (tab: number) => void;
  switchSource: ReactNode;
}) {
  const sources = report.provenance;
  const initial =
    sources.team_runs.find((r) => r.run_id === selected)?.as_of ??
    report.default_b;
  const [a, setA] = useState(
    initial === report.default_a ? report.default_b : report.default_a,
  );
  const [b, setB] = useState(initial);
  const [deal, setDeal] = useState("");
  const comparison = report.comparisons.find(
    (c) => c.date_a === a && c.date_b === b,
  );
  const tabs = [t`Анализ сделок`, t`Сравнение дат`, t`Важность факторов`];
  const sourceLabel =
    sources.team_runs.length === 0
      ? t`Синтетические данные`
      : sources.synthetic
        ? t`Синтетические сделки · команды 1 и 2`
        : t`Команды 1 и 2`;
  const refresh = (
    <button
      type="button"
      onClick={reload}
      disabled={busy}
      aria-label={t`Обновить данные`}
      title={t`Обновить данные`}
    >
      {sources.synthetic ? t`Обновить данные` : t`↻`}
    </button>
  );
  const metadata = (
    <details className={F.meta}>
      <summary>{t`Источники и методика`}</summary>
      <div className={F.sourceActions}>
        {switchSource}
        {sources.synthetic && refresh}
      </div>
      {sources.synthetic && <p>{sourceLabel}</p>}
      <p>
        {sources.dataset_id} · {sources.curve_source}
      </p>
      {sources.team_runs.map((run) => (
        <p key={run.run_id}>
          {formatReportDate(run.as_of)} · {run.snapshot_id} · {run.run_id} ·{" "}
          {run.revision}
        </p>
      ))}
      {sources.curves.map((curve) => (
        <p key={curve.date}>
          {formatReportDate(curve.date)} · {curve.id} · {curve.version}
        </p>
      ))}
      {Object.values(report.manifest.methods).map((method) => (
        <p key={method}>{method}</p>
      ))}
    </details>
  );
  return (
    <div className={tab === 0 ? F.dealPage : undefined}>
      <header className={F.header}>
        <div className={F.actions}>
          <MenuButton />
          <h1>
            <span className={F.logo} aria-hidden="true">
              <i />
              <i />
              <i />
            </span>
            {t`Факторный анализ`}
          </h1>
        </div>
        <nav aria-label={t`Разделы анализа`}>
          {tabs.map((name, index) => (
            <button
              key={name}
              aria-pressed={tab === index}
              onClick={() => setTab(index)}
            >
              {name}
            </button>
          ))}
        </nav>
        <div className={F.source}>
          {runs.length > 0 && (
            <select
              aria-label={t`Прогон команды 1`}
              value={selected ?? ""}
              onChange={(event) => select(event.currentTarget.value)}
            >
              <option value="">{t`Последний портфель`}</option>
              {runs.map((run) => (
                <option key={run[0]} value={run[0]}>
                  {formatReportDate(run[4])} · {run[1]}
                </option>
              ))}
            </select>
          )}
          {!sources.synthetic && (
            <>
              <span title={sources.curve_source}>{sourceLabel}</span>
              {refresh}
            </>
          )}
        </div>
      </header>
      <div className={F.body}>
        {busy && !sources.synthetic && (
          <div role="status">{t`Обновляем данные…`}</div>
        )}
        <div className={F.dealArea} hidden={tab !== 0}>
          <DealAnalysis report={report} initial={initial}>
            {tab === 0 && metadata}
          </DealAnalysis>
        </div>
        {tab !== 0 && (
          <div className={F.stack}>
            <div className={F.row}>
              <h2>{tabs[tab]}</h2>
              <div className={F.actions}>
                {[a, b].map((date, i) => (
                  <label key={i}>
                    {i ? t`Дата B` : t`Дата A`}{" "}
                    <select
                      value={date}
                      onChange={(event) => {
                        (i ? setB : setA)(event.target.value);
                        setDeal("");
                      }}
                    >
                      {report.dates.map((day) => (
                        <option key={day} value={day}>
                          {formatReportDate(day)}
                        </option>
                      ))}
                    </select>
                  </label>
                ))}
                <button
                  aria-label={t`Поменять даты местами`}
                  onClick={() => {
                    setA(b);
                    setB(a);
                  }}
                >
                  {t`⇄`}
                </button>
              </div>
            </div>
            {report.dates.length < 2 ? (
              <p
                className={F.panel}
              >{t`Для сравнения нужен второй срез этого же портфеля на другую дату. Доступен анализ сделок за одну дату.`}</p>
            ) : !comparison ? (
              <p role="alert">{t`Нет сравнения на эти даты.`}</p>
            ) : tab === 1 ? (
              <DateComparison
                report={report}
                comparison={comparison}
                deal={deal}
                selectDeal={setDeal}
                changeDate={setB}
              />
            ) : (
              <FactorImportance
                key={a + b}
                report={report}
                comparison={comparison}
                openDeal={(id) => {
                  setDeal(id);
                  setTab(1);
                }}
              />
            )}
          </div>
        )}
        {tab !== 0 && metadata}
      </div>
    </div>
  );
}
