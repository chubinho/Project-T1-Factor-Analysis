import { type ReactNode, useState } from "react";
import { t } from "ttag";

import type {
  PortfolioAnalysis,
  Scenario,
  Scope,
  Snapshot,
} from "metabase-types/guards/factor-analysis";

import F from "./FactorAnalysisPage.module.css";
import {
  Bars,
  Explanation,
  Kpi,
  Plot,
  Schedule,
  download,
  money,
  percent,
  signed,
} from "./FactorCharts";
import { formatReportDate } from "./Portfolio";

function sortedIds(data: Scenario) {
  return Object.keys(data.scopes).sort((a, b) =>
    a.localeCompare(b, "ru", { numeric: true }),
  );
}
function firstId(data: Scenario) {
  const ids = sortedIds(data);
  return ids.find((id) => data.scopes[id].eligible) ?? ids[0] ?? "";
}
function Steps({
  name,
  levels,
  active,
  change,
}: {
  name: string;
  levels: number[];
  active: number;
  change: (n: number) => void;
}) {
  return (
    <fieldset>
      <legend>{name}</legend>
      {levels.length < 2 ? (
        <small>{t`Фиксированные потоки`}</small>
      ) : (
        <div className={F.steps}>
          {levels.map((n) => (
            <button
              key={n}
              aria-pressed={n === active}
              onClick={() => change(n)}
            >
              {signed(n)}
            </button>
          ))}
        </div>
      )}
    </fieldset>
  );
}

export function DealAnalysis({
  report,
  initial,
  children,
}: {
  children: ReactNode;
  report: PortfolioAnalysis;
  initial: string;
}) {
  const [day, setDay] = useState(initial);
  const [id, setId] = useState(() => firstId(report.scenarios[initial]));
  const [search, setSearch] = useState("");
  const [market, setMarket] = useState(0);
  const [shift, setShift] = useState(200);
  const [scale, setScale] = useState(1);
  const data = report.scenarios[day],
    book = report.snapshots[day];
  const ids = sortedIds(data).filter((key) =>
    key.toLowerCase().includes(search.trim().toLowerCase()),
  );
  const scope = id ? data.scopes[id] : data.portfolio;
  const deal = id ? book.deals[id] : undefined;
  const levels = Object.keys(scope?.values[0] ?? {})
    .map(Number)
    .sort((a, b) => a - b);
  const contract = levels.includes(shift) ? shift : 0;
  const choose = (key: string) => {
    setId(key);
    setSearch("");
  };
  const types: Record<string, string> = {
    ANN: t`Аннуитетный`,
    RGM: t`Дифференцированный`,
    SIMPLE: t`Тело в конце срока`,
  };
  return (
    <div className={F.workspace}>
      <aside className={F.sidebar}>
        <label>
          {t`Дата оценки`}
          <select
            value={day}
            onChange={(e) => {
              const next = e.currentTarget.value;
              setDay(next);
              choose(
                !id || Object.hasOwn(report.scenarios[next].scopes, id)
                  ? id
                  : firstId(report.scenarios[next]),
              );
            }}
          >
            {report.dates.map((date) => (
              <option key={date} value={date}>
                {formatReportDate(date)}
              </option>
            ))}
          </select>
        </label>
        <hr />
        <div className={F.row}>
          <b>{t`Сдвиги, б.п.`}</b>
          <button
            className={F.link}
            onClick={() => {
              setMarket(0);
              setShift(0);
            }}
          >{t`Сбросить`}</button>
        </div>
        <Steps
          name={t`Рыночная кривая`}
          levels={report.levels}
          active={market}
          change={setMarket}
        />
        <Steps
          name={t`Ставка договора`}
          levels={levels}
          active={contract}
          change={setShift}
        />
        <hr />
        <div className={F.row}>
          <b>{t`Сделки`}</b>
          <small>{ids.length}</small>
        </div>
        <input
          type="search"
          aria-label={t`Поиск по ID`}
          placeholder={t`Поиск по ID`}
          value={search}
          onChange={(event) => setSearch(event.target.value)}
        />
        <div className={F.list}>
          {!search && (
            <button aria-pressed={!id} onClick={() => choose("")}>
              {t`Весь портфель`}
              <small>Σ</small>
            </button>
          )}
          {ids.map((key) => (
            <button
              key={key}
              aria-pressed={key === id}
              onClick={() => choose(key)}
            >
              {key}
              <small>{book.deals[key].payment_type}</small>
            </button>
          ))}
          {!ids.length && <p>{t`Сделка не найдена`}</p>}
        </div>
      </aside>
      <div className={F.stack}>
        <div className={F.row}>
          <div className={F.actions}>
            <h2>{id ? t`Сделка ${id}` : t`Весь портфель`}</h2>
            <span>
              {deal
                ? [
                    types[deal.payment_type] ?? deal.payment_type,
                    deal.annual_rate != null
                      ? percent(deal.annual_rate) + " " + t`годовых`
                      : "",
                    t`до` + " " + formatReportDate(deal.maturity),
                  ]
                    .filter(Boolean)
                    .join(" · ")
                : t`Сделок в оценке` + " · " + Object.keys(data.scopes).length}
            </span>
          </div>
          <label>
            {t`Суммы`}{" "}
            <select
              value={scale}
              onChange={(event) => setScale(Number(event.target.value))}
            >
              <option value={1}>{t`₽`}</option>
              <option value={1000}>{t`тыс. ₽`}</option>
            </select>
          </label>
        </div>
        {!data.coverage_complete && (
          <p role="status">
            {t`Неполный охват`} · {data.warnings.join(" ")}{" "}
            {Object.entries(data.excluded)
              .map(([key, v]) => key + " · " + v)
              .join(" ")}
          </p>
        )}
        {scope ? (
          <ScenarioView
            {...{
              id,
              scope,
              data,
              book,
              market,
              contract,
              levels,
              scale,
              day,
              choose,
            }}
            markets={report.levels}
            enabled={report.assistant_available}
            change={(m, k) => {
              setMarket(m);
              setShift(k);
            }}
          />
        ) : (
          <p>{t`Нет сделок для сценарного расчёта.`}</p>
        )}
        {children}
      </div>
    </div>
  );
}

function Ranking({
  data,
  market,
  contract,
  id,
  choose,
  scale,
}: {
  data: Scenario;
  market: number;
  contract: number;
  id: string;
  choose: (id: string) => void;
  scale: number;
}) {
  const scopes = Object.entries(data.scopes);
  const rows = scopes
    .filter(([, scope]) => scope.values[market][contract] != null)
    .map(([key, s]) => ({
      key,
      v: s.values[market][contract] - s.values[0][0],
    }))
    .sort((a, b) => Math.abs(b.v) - Math.abs(a.v));
  const max = Math.max(0.005, Math.abs(rows[0]?.v ?? 0));
  return (
    <section className={F.panel + " " + F.ranking}>
      <h3>{t`Влияние по сделкам`}</h3>
      <small>
        {t`По модулю ΔPV`} · {rows.length} {t`из`} {scopes.length}
      </small>
      <div>
        {rows.map(({ key, v }) => (
          <button
            key={key}
            onClick={() => choose(key)}
            aria-pressed={key === id}
          >
            <span className={F.row}>
              <span>{key}</span>
              <b>{money(v, scale, true)}</b>
            </span>
            <span className={F.track}>
              <i style={{ width: (100 * Math.abs(v)) / max + "%" }} />
            </span>
          </button>
        ))}
      </div>
    </section>
  );
}

function Payments({
  book,
  ids,
  scale,
}: {
  book: Snapshot;
  ids: string[];
  scale: number;
}) {
  const groups = new Map<string, number>();
  ids.forEach((key) =>
    book.deals[key].flows.forEach((f) => {
      const month = f.payment_date.slice(0, 7);
      groups.set(month, (groups.get(month) ?? 0) + f.amount);
    }),
  );
  const months = [...groups.keys()].sort().slice(0, 12);
  const values = months.map((key) => groups.get(key) ?? 0);
  return (
    <section className={F.panel}>
      <h3>{t`Базовые платежи`}</h3>
      <small>
        {t`По месяцам`} · {scale === 1 ? "₽" : t`тыс. ₽`}
        {groups.size > 12 && t` · первые 12`}
      </small>
      <Plot
        name={t`Базовые платежи по месяцам`}
        bars
        labels={months.map((m) => m.slice(5) + "." + m.slice(2, 4))}
        values={values}
        scale={scale}
      />
      <small>
        {t`Итого за показанные месяцы`} ·{" "}
        {money(
          values.reduce((sum, v) => sum + v, 0),
          scale,
        )}
      </small>
    </section>
  );
}

type ScenarioProps = {
  id: string;
  scope: Scope;
  data: Scenario;
  book: Snapshot;
  market: number;
  contract: number;
  markets: number[];
  levels: number[];
  scale: number;
  day: string;
  choose: (id: string) => void;
  enabled: boolean;
  change: (market: number, contract: number) => void;
};
export function scenarioAmounts(
  scope: Scope,
  market: number,
  contract: number,
) {
  const g = scope.values,
    base = g[0][0],
    pv = g[market][contract],
    delta = pv - base;
  const curve = g[market][0] - base,
    rate = g[0][contract] - base;
  return {
    base,
    pv,
    delta,
    curve,
    rate,
    interaction: pv - g[market][0] - rate,
  };
}
function ScenarioView({
  id,
  scope,
  data,
  book,
  market,
  contract,
  markets,
  levels,
  scale,
  day,
  choose,
  enabled,
  change,
}: ScenarioProps) {
  const [response, setResponse] = useState("market");
  const locked = levels.length <= 1;
  const byRate = !locked && response === "contract";
  const grid = scope.values;
  const result = scenarioAmounts(scope, market, contract);
  const { base, pv, delta, curve, rate, interaction } = result;
  const factors = [{ id: "curve", label: t`Рыночная кривая`, value: curve }];
  if (!locked) {
    factors.push(
      { id: "rate", label: t`Ставка договора`, value: rate },
      { id: "joint", label: t`Взаимодействие`, value: interaction },
    );
  }
  factors.sort((a, b) => Math.abs(b.value) - Math.abs(a.value));
  const residual = factors.reduce((rest, f) => rest - f.value, delta);
  const ticks = byRate ? levels : markets;
  const points = ticks.map((n) =>
    byRate
      ? grid[market][n] - grid[market][0]
      : grid[n][contract] - grid[0][contract],
  );
  const last = ticks.length - 1;
  const straight = ticks.map(
    (n) =>
      points[0] +
      ((points[last] - points[0]) * (n - ticks[0])) /
        (ticks[last] - ticks[0] || 1),
  );
  const deviations = points.map((v, i) => v - straight[i]);
  const slopes = points
    .slice(1)
    .map((v, i) => ((v - points[i]) * 100) / (ticks[i + 1] - ticks[i]));
  const spread = Math.max(...slopes) - Math.min(...slopes);
  const shape =
    Math.max(...points.map(Math.abs)) <= 0.01
      ? t`До 1 копейки`
      : points.length < 3
        ? t`Мало точек`
        : spread <= 0.01
          ? t`Линейный`
          : t`Нелинейный`;
  const plot = {
    labels: ticks.map(signed),
    scale,
    active: ticks.indexOf(byRate ? contract : market),
  };
  const selected = markets.indexOf(market);
  const ids = id ? [id] : Object.keys(data.scopes);
  const debt = ids.every((key) => book.deals[key].outstanding != null)
    ? ids.reduce((sum, key) => sum + (book.deals[key].outstanding ?? 0), 0)
    : null;
  const unit = scale === 1 ? "₽" : t`тыс. ₽`;
  const eligible = ids.filter((key) => data.scopes[key].eligible).length;
  return (
    <>
      {scope.reason && <p role="status">{scope.reason}</p>}
      <small>{t`Мини-графики показывают сдвиг рыночной кривой от −200 до +200 б.п. на одну дату`}</small>
      <div className={F.kpis}>
        <Kpi
          label={t`Базовый PV`}
          value={money(base, scale)}
          note={t`Долг` + " " + money(debt, scale)}
          values={markets.map((m) => grid[m][0])}
          active={selected}
        />
        <Kpi
          label={t`PV по сценарию`}
          value={money(pv, scale)}
          note={contract ? t`Пересчёт платежей` : t`Потоки без изменений`}
          values={markets.map((m) => grid[m][contract])}
          active={selected}
        />
        <Kpi
          label={t`Изменение PV`}
          value={money(delta, scale, true)}
          note={
            base
              ? (delta > 0.005 ? "+" : "") +
                percent(delta / Math.abs(base)) +
                " " +
                t`к базе`
              : t`Нет базы`
          }
          values={markets.map((m) => grid[m][contract] - base)}
          active={selected}
        />
        <Kpi
          label={t`Взаимодействие`}
          value={money(locked ? null : interaction, scale, true)}
          note={locked ? t`Фиксированные потоки` : t`Сверх суммы вкладов`}
          values={
            locked
              ? undefined
              : markets.map((m) => grid[m][contract] - grid[m][0] - rate)
          }
          active={selected}
        />
      </div>
      <div className={F.grid}>
        <section className={F.panel}>
          <div className={F.row}>
            <h3>{t`Отклик PV`}</h3>
            <select
              aria-label={t`Фактор отклика`}
              value={byRate ? "contract" : "market"}
              onChange={(e) => setResponse(e.target.value)}
            >
              <option value="market">{t`Кривая`}</option>
              {!locked && (
                <option value="contract">{t`Ставка договора`}</option>
              )}
            </select>
          </div>
          <small>
            <b className={F.blue}>{shape}</b> · {unit} · {t`сдвиг в б.п.`}
          </small>
          <div className={F.legend}>
            <b>{t`● Отклик`}</b> <b>{t`● Прямая`}</b>
          </div>
          <Plot
            {...plot}
            name={t`Отклик PV`}
            values={points}
            reference={straight}
          />
        </section>
        <section className={F.panel}>
          <h3>{t`Вклад факторов`}</h3>
          <Bars items={factors} scale={scale} />
          <hr />
          <div className={F.row}>
            <small>{t`Остаток`}</small>
            <small>{money(residual, scale, true)}</small>
          </div>
          {Math.abs(residual) > 0.01 && (
            <p role="alert">{t`Расхождение превышает 0,01 ₽`}</p>
          )}
        </section>
        <Ranking {...{ data, market, contract, id, choose, scale }} />
        <section className={F.panel + " " + F.deviation}>
          <h3>{t`Отклонение от прямой`}</h3>
          <small>
            {t`Максимум`} {money(Math.max(...deviations.map(Math.abs)), scale)}{" "}
            · {t`сдвиг в б.п.`}
          </small>
          <Plot {...plot} name={t`Отклонение от прямой`} values={deviations} />
        </section>
        <Payments book={book} ids={ids} scale={scale} />
      </div>
      <details className={F.panel}>
        <summary>{t`Значения и проверка линейности`}</summary>
        <p>
          {shape} · {t`Разброс наклонов на 100 б.п.`} {money(spread)}
        </p>
        <table>
          <thead>
            <tr>
              <th>{t`Сдвиг, б.п.`}</th>
              <th>{t`ΔPV`}</th>
              <th>{t`Отклонение`}</th>
            </tr>
          </thead>
          <tbody>
            {ticks.map((n, i) => (
              <tr key={n}>
                <td>{signed(n)}</td>
                <td>{money(points[i], scale, true)}</td>
                <td>{money(deviations[i], scale, true)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </details>
      {!locked && (
        <details className={F.panel}>
          <summary>
            {t`Карта сценариев`} · {markets.length * levels.length}
          </summary>
          <div className={F.scroll}>
            <table>
              <thead>
                <tr>
                  <th>{t`Кривая / договор`}</th>
                  {levels.map((k) => (
                    <th key={k}>{signed(k)}</th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {markets.map((m) => (
                  <tr key={m}>
                    <th>{signed(m)}</th>
                    {levels.map((k) => (
                      <td key={k}>
                        <button
                          className={
                            grid[m][k] < base ? F.negative : F.positive
                          }
                          aria-pressed={market === m && contract === k}
                          onClick={() => change(m, k)}
                        >
                          {money(grid[m][k] - base, scale, true)}
                        </button>
                      </td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </details>
      )}
      {id && (
        <details className={F.panel}>
          <summary>
            {t`Базовый график платежей`} · {id}
          </summary>
          <Schedule flows={book.deals[id].flows} />
        </details>
      )}
      <details className={F.panel}>
        <summary>{t`Расчёт и допущения`}</summary>
        <p>
          {book.curve.curve_id} · {book.curve.curve_version} ·{" "}
          {t`100 б.п. = 1 п.п.`}
        </p>
        <p>
          {t`Договорный сдвиг доступен для сделок`} · {eligible} / {ids.length}.{" "}
          {t`Остальные потоки фиксированы. Взаимодействие уже входит в изменение PV.`}
        </p>
        <p>
          {t`Только сдвиг кривой`} · {money(grid[market][0])} ·{" "}
          {t`Только сдвиг договора`} · {money(grid[0][contract])}
        </p>
      </details>
      <Explanation
        key={[day, id, market, contract].join("/")}
        enabled={enabled}
        source={day + " · " + (id || t`Портфель`)}
        lines={[
          formatReportDate(day) +
            " · " +
            (id || t`Весь портфель`) +
            " · PV " +
            money(base) +
            " → " +
            money(pv) +
            " · ΔPV " +
            money(delta, 1, true),
          t`Сдвиги кривой и договора, б.п.` +
            " · " +
            signed(market) +
            " / " +
            signed(contract),
          ...factors.map((f) => f.label + " · " + money(f.value, 1, true)),
          shape + " · " + (byRate ? t`Ставка договора` : t`Кривая`),
        ]}
      />
      <div>
        <button
          onClick={() =>
            download("scenario", {
              day,
              deal_id: id || null,
              market_bps: market,
              contract_bps: contract,
              ...result,
              values: grid,
              curve: book.curve,
              coverage_complete: data.coverage_complete,
            })
          }
        >{t`Сценарий · JSON`}</button>
      </div>
    </>
  );
}
