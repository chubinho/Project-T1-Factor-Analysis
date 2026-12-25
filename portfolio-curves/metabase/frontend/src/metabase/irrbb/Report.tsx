import { useEffect, useState } from "react";
import { t } from "ttag";

import { Link, useLocation } from "metabase/router";
import { irrbbUrl } from "metabase/urls/irrbb";
import {
  type Page,
  type Report,
  type Run,
  errorMessage,
  isPage,
  isRecord,
  isReport,
} from "metabase-types/guards/irrbb";

import { save } from "./Market";
import { Deal, Picker, formatReportDate, useCards } from "./Portfolio";
import S from "./PortfolioPage.module.css";
import { portfolioUrl } from "./origin";

function scenarioLabels(): Record<string, string> {
  return {
    base: t`Базовый`,
    parallel_up: t`Параллельный ↑`,
    parallel_down: t`Параллельный ↓`,
    steepener: t`Рост наклона`,
    flattener: t`Снижение наклона`,
    short_up: t`Короткие ↑`,
    short_down: t`Короткие ↓`,
  };
}
const currency: Record<string, string> = {
  "643": "RUB",
  "840": "USD",
  "978": "EUR",
  "156": "CNY",
};
const money = (value: string) =>
  value ? value.replace(/(\d)(?=(\d{3})+\.)/g, "$1 ").replace(".", ",") : "—";
const unique = (values: string[]) => [...new Set(values)];
export function ReportPage({
  run,
  runs,
  change,
  problem,
}: {
  run: string;
  runs: Run[];
  change: (id: string) => void;
  problem: string;
}) {
  const selected = runs.find((r) => r[0] === run);
  return (
    <div className={S.work}>
      <h1>{t`Отчёт по портфелю`}</h1>
      <form className={S.selection} onSubmit={(e) => e.preventDefault()}>
        <Picker runs={runs} id={run} change={change} />
        {run && <Link to={irrbbUrl("tables", run)}>{t`К таблицам`}</Link>}
      </form>
      {problem && <p role="alert">{problem}</p>}
      {selected && (
        <p className={S.snapshot}>
          {selected[1]} {t`· Отчётная дата`} {formatReportDate(selected[4])}
        </p>
      )}
      <details className={S.lookup}>
        <summary>{t`Открыть по UUID`}</summary>
        <form
          className={S.search}
          key={run}
          onSubmit={(e) => {
            e.preventDefault();
            change(String(new FormData(e.currentTarget).get("run")).trim());
          }}
        >
          <label>
            {t`Идентификатор запуска`}
            <input
              name="run"
              required
              pattern="[0-9a-fA-F-]{36}"
              defaultValue={run}
            />
          </label>
          <button>{t`Открыть отчёт`}</button>
        </form>
      </details>
      {run ? (
        <Result key={run} id={run} />
      ) : (
        <p>{t`Выберите запуск для просмотра отчёта.`}</p>
      )}
    </div>
  );
}

function Result({ id }: { id: string }) {
  const root = portfolioUrl("/v1/runs/" + encodeURIComponent(id));
  const importLabels: Record<string, string> = {
    active: t`импорт завершён`,
    pending: t`идёт импорт`,
    failed: t`импорт не удался, повтор запланирован`,
    disabled: t`отключён`,
    unavailable: t`статус недоступен`,
  };
  const labels = scenarioLabels();
  const [report, setReport] = useState<Report>();
  const [message, setMessage] = useState(t`Загрузка отчёта…`);
  const [retry, refresh] = useState(0);
  const [failed, setFailed] = useState(false);
  const [bucket, setBucket] = useState("all");
  useEffect(() => {
    const controller = new AbortController();
    let timer: number;
    async function load() {
      try {
        const response = await fetch(root + "/summary", {
          signal: controller.signal,
        });
        const data: unknown = await response.json().catch(() => null);
        const state =
          isRecord(data) && typeof data.state === "string" ? data.state : "";
        if (controller.signal.aborted) {
          return;
        }
        if (response.status === 202) {
          setMessage(
            state === "reporting"
              ? t`Публикуем отчёт…`
              : t`Идёт расчёт:` + " " + state,
          );
          timer = window.setTimeout(load, 1500);
        } else if (response.ok && isReport(data)) {
          setReport(data);
          if (
            ["pending", "failed", "unavailable"].includes(data.import_status)
          ) {
            timer = window.setTimeout(
              load,
              data.import_status === "pending" ? 4000 : 30000,
            );
          }
        } else {
          throw new Error(errorMessage(data) || state || t`Отчёт недоступен`);
        }
      } catch (error) {
        if (!controller.signal.aborted) {
          setFailed(true);
          setMessage(String(error));
        }
      }
    }
    setFailed(false);
    load();
    return () => {
      controller.abort();
      clearTimeout(timer);
    };
  }, [root, retry]);
  if (!report) {
    return (
      <section role="status">
        {message}{" "}
        {failed && (
          <button onClick={() => refresh(retry + 1)}>{t`Повторить`}</button>
        )}
      </section>
    );
  }
  const { summary, revision } = report;
  const currencies = unique(summary.totals.map((item) => item.currency));
  return (
    <>
      <section>
        <div className={S.heading}>
          <h2>{t`Стоимость портфеля`}</h2>
          <span role="status">
            {t`Готово ·`} {summary.deals} {t`сделок ·`}{" "}
            {summary.rows.toLocaleString("ru")} {t`строк`}
          </span>
        </div>
        <div className={S.heading}>
          <label>
            {t`Срок`}
            <select
              value={bucket}
              onChange={(event) => setBucket(event.target.value)}
            >
              {unique(summary.totals.map((item) => item.bucket))
                .sort((left, right) =>
                  left === "all"
                    ? -1
                    : right === "all"
                      ? 1
                      : left === "1d"
                        ? -1
                        : right === "1d"
                          ? 1
                          : parseInt(left) - parseInt(right),
                )
                .map((value) => (
                  <option key={value} value={value}>
                    {value === "all" ? t`Все сроки` : value}
                  </option>
                ))}
            </select>
          </label>
          <small>
            {t`Версия`} {revision.slice(0, 12)} {t`· ClickHouse ·`}{" "}
            {importLabels[report.import_status] || report.import_status}
          </small>
        </div>
        <div className={S.scroll}>
          <table>
            <thead>
              <tr>
                <th>{t`Валюта`}</th>
                <th>{t`Сценарий`}</th>
                <th>{t`NPV`}</th>
                <th>{t`Δ NPV к базе`}</th>
              </tr>
            </thead>
            <tbody>
              {summary.totals
                .filter((item) => item.bucket === bucket)
                .map((item) => (
                  <tr key={item.currency + item.scenario}>
                    <td>{currency[item.currency] || item.currency}</td>
                    <td>{labels[item.scenario] || item.scenario}</td>
                    <td>{money(item.npv)}</td>
                    <td
                      className={
                        item.delta.startsWith("-") ? S.loss : undefined
                      }
                    >
                      {money(item.delta)}
                    </td>
                  </tr>
                ))}
            </tbody>
          </table>
        </div>
      </section>
      <Link to={irrbbUrl("factor-analysis", id)}>
        {t`Открыть в факторном анализе →`}
      </Link>
      <Details
        key={revision}
        root={root}
        revision={revision}
        currencies={currencies}
      />
    </>
  );
}

function Trace({
  run,
  deal,
  scenario,
}: {
  run: string;
  deal: string;
  scenario: string;
}) {
  const [pending, set] = useState(false);
  const [error, fail] = useState("");
  return (
    <>
      <button
        className={S.trace}
        type="button"
        disabled={pending}
        title={t`Все начисления и платежи сделки в выбранном сценарии`}
        onClick={async () => {
          set(true);
          fail("");
          try {
            const res = await fetch(
              portfolioUrl("/dashboard/deal_tracer.csv?") +
                new URLSearchParams({ run, deal, scenario }),
            );
            if (!res.ok) {
              throw Error(
                errorMessage(await res.json()) || t`Не удалось получить журнал`,
              );
            }
            save(await res.blob(), "deal_tracer.csv");
          } catch (e) {
            fail(String(e));
          } finally {
            set(false);
          }
        }}
      >
        {pending ? t`Сверяем…` : "↓ deal_tracer.csv"}
      </button>
      {error && <div role="alert">{error}</div>}
    </>
  );
}

function Details({
  root,
  revision,
  currencies,
}: {
  root: string;
  revision: string;
  currencies: string[];
}) {
  const operations: Record<string, string> = {
    interest: t`Выплата процентов`,
    principal: t`Погашение или изменение основного долга`,
    prepayment: t`Досрочное погашение`,
    close: t`Закрытие сделки`,
    repricing: t`Пересмотр ставки`,
    subsidy: t`Выплата субсидии`,
    subsidy_repricing: t`Пересмотр ставки субсидии`,
    time_bucket_end: t`Граница временного интервала`,
  };
  const labels = scenarioLabels();
  const run = root.split("/").pop() ?? "";
  const initialDeal =
    new URLSearchParams(useLocation().search).get("deal") || "";
  const [query, setQuery] = useState(
    "revision=" +
      revision +
      (initialDeal ? "&deal=" + encodeURIComponent(initialDeal) : ""),
  );
  const [pages, setPages] = useState([""]);
  const [page, setPage] = useState<Page>();
  const cards = useCards(page?.rows.map((row) => [run, row.deal]) || []);
  const [error, setError] = useState(false);
  const [attempt, retry] = useState(0);
  const cursor = pages[pages.length - 1];
  useEffect(() => {
    const controller = new AbortController();
    setPage(undefined);
    setError(false);
    fetch(
      root +
        "/details?" +
        query +
        "&limit=50&cursor=" +
        encodeURIComponent(cursor),
      {
        signal: controller.signal,
      },
    )
      .then((response) => response.json())
      .then((data: unknown) => {
        if (controller.signal.aborted) {
          return;
        }
        if (!isPage(data) || data.revision !== revision) {
          throw new Error();
        }
        setPage(data);
      })
      .catch(() => {
        if (!controller.signal.aborted) {
          setError(true);
        }
      });
    return () => controller.abort();
  }, [root, revision, query, cursor, attempt]);
  return (
    <section>
      <div className={S.heading}>
        <h2>{t`Денежные потоки и события`}</h2>
        <nav>
          {["csv", "xlsx"].map((format) => (
            <a
              key={format}
              href={root + "/export?" + query + "&format=" + format}
            >
              ↓ {format.toUpperCase()}
            </a>
          ))}
        </nav>
      </div>
      <p className={S.journalNote}>
        {t`Для сверки списаний выберите сделку и один сценарий. Сумма потока повторяется для каждого сценария. Пересмотр ставки — техническое событие, значение указано в долях. Выгрузка учитывает применённые фильтры.`}
      </p>
      <form
        onSubmit={(event) => {
          event.preventDefault();
          const params = new URLSearchParams({ revision });
          new FormData(event.currentTarget).forEach((value, key) => {
            if (value) {
              params.set(key, String(value));
            }
          });
          setPages([""]);
          setQuery(params.toString());
        }}
      >
        <label>
          {t`Сделка`}
          <input
            defaultValue={initialDeal}
            name="deal"
            inputMode="numeric"
            pattern="[0-9]+"
            placeholder={t`Все`}
          />
        </label>
        <label>
          {t`Валюта`}
          <select name="currency">
            <option value="">{t`Все`}</option>
            {currencies.map((code) => (
              <option key={code} value={code}>
                {currency[code] || code}
              </option>
            ))}
          </select>
        </label>
        <label>
          {t`Сценарий`}
          <select name="scenario">
            <option value="">{t`Все`}</option>
            {Object.entries(labels).map(([code, text]) => (
              <option key={code} value={code}>
                {text}
              </option>
            ))}
          </select>
        </label>
        <label>
          {t`Дата`}
          <input type="date" name="date" />
        </label>
        <label>
          {t`Событие`}
          <input name="event" placeholder={t`Например, interest`} />
        </label>
        <button>{t`Применить`}</button>
      </form>
      {error ? (
        <p role="alert">
          {t`Данные недоступны.`}{" "}
          <button onClick={() => retry(attempt + 1)}>{t`Повторить`}</button>
        </p>
      ) : !page ? (
        <p role="status">{t`Загрузка платежей…`}</p>
      ) : !page.rows.length ? (
        <p>{t`Нет платежей по выбранным условиям.`}</p>
      ) : (
        <>
          <div className={S.scroll}>
            <table className={S.journal}>
              <thead>
                <tr>
                  {[
                    t`Сделка`,
                    t`Сценарий`,
                    t`Дата`,
                    t`Операция`,
                    t`Сумма / ставка`,
                    t`Остаток на конец дня`,
                    "PV",
                    t`Валюта`,
                    t`Условия сделки`,
                    t`№ события`,
                    t`Дней`,
                    t`Срок`,
                    t`Событие`,
                  ].map((text) => (
                    <th key={text}>{text}</th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {page.rows.map((row) => (
                  <tr key={[row.deal, row.sequence, row.scenario].join(":")}>
                    <td>
                      <strong>{t`№ ${row.deal}`}</strong>
                      <br />
                      <Trace
                        run={run}
                        deal={row.deal}
                        scenario={row.scenario}
                      />
                    </td>
                    <td>{labels[row.scenario] || row.scenario}</td>
                    <td>{row.date}</td>
                    <td>{operations[row.event] || "—"}</td>
                    <td>
                      {money(row.amount)}
                      {row.event.includes("repricing") ? " " + t`(доля)` : ""}
                    </td>
                    <td>{money(row.balance)}</td>
                    <td>{money(row.pv)}</td>
                    <td>{currency[row.currency] || row.currency}</td>
                    <td>
                      {cards ? (
                        <Deal card={cards[run + "/" + row.deal]} />
                      ) : (
                        "…"
                      )}
                    </td>
                    <td>{row.sequence}</td>
                    <td>{row.days}</td>
                    <td>{row.bucket}</td>
                    <td>{row.event}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <footer>
            <button
              disabled={pages.length === 1}
              onClick={() => setPages(pages.slice(0, -1))}
            >
              {t`Назад`}
            </button>{" "}
            {t`Страница`} {pages.length}{" "}
            <button
              disabled={!page.next}
              onClick={() => setPages([...pages, page.next])}
            >
              {t`Далее`}
            </button>
          </footer>
        </>
      )}
    </section>
  );
}
