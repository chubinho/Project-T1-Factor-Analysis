import { useEffect, useRef, useState } from "react";
import { t } from "ttag";

import type {
  Comparison,
  PortfolioAnalysis,
  Snapshot,
} from "metabase-types/guards/factor-analysis";

import { Composition } from "./Composition";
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
} from "./FactorCharts";
import { save } from "./Market";
import { formatReportDate } from "./Portfolio";

function exportCsv(report: PortfolioAnalysis, c: Comparison, byDeal: boolean) {
  const fields = byDeal
    ? [
        "deal_id",
        "status",
        "pv_a",
        "pv_b",
        "contribution",
        "payments",
        "time",
        "curve",
        "flows",
        "reason",
      ]
    : ["component", "amount"];
  const prefix = {
    dataset_id: report.provenance.dataset_id,
    currency: report.manifest.currency,
    source: report.manifest.source,
    date_a: c.date_a,
    date_b: c.date_b,
    curve_a: report.snapshots[c.date_a].curve.curve_version,
    curve_b: report.snapshots[c.date_b].curve.curve_version,
    method: report.manifest.methods.comparison,
    complete: c.complete,
  };
  const values: Record<string, unknown>[] = byDeal
    ? c.deals.map((d) => ({ ...d, ...d.factors }))
    : Object.entries({
        pv_a: c.pv_a,
        pv_b: c.pv_b,
        delta: c.delta,
        ...c.components,
      }).map(([component, amount]) => ({ component, amount }));
  function cell(v: unknown) {
    const text =
      typeof v === "string" && /^[=+@\-\t\r\n]/.test(v)
        ? "'" + v
        : String(v ?? "");
    return '"' + text.replaceAll('"', '""') + '"';
  }
  const rows = [
    [...Object.keys(prefix), ...fields],
    ...values.map((row) => [
      ...Object.values(prefix),
      ...fields.map((k) => row[k]),
    ]),
  ];
  save(
    new Blob(
      ["\uFEFF" + rows.map((row) => row.map(cell).join(",")).join("\r\n")],
      { type: "text/csv;charset=utf-8" },
    ),
    byDeal ? "deals.csv" : "comparison.csv",
  );
}
export function stressPv(book: Snapshot, day: string, bps: number) {
  const { tenors, rates, discount_factors } = book.curve;
  const deals = Object.values(book.deals).filter(
    (d) => d.status === "active" && d.pv != null,
  );
  if (!deals.length) {
    return null;
  }
  const base = deals.reduce((total, d) => total + (d.pv ?? 0), 0);
  const move = bps / 10000;
  const nodes =
    discount_factors?.map((df, i) => df * Math.exp(-move * tenors[i])) ?? rates;
  const pv = deals.reduce(
    (sum, d) =>
      sum +
      d.flows.reduce((acc, f) => {
        const term =
          (Date.parse(f.payment_date) - Date.parse(day)) / 86400000 / 365;
        const right = tenors.findIndex((n) => n >= term);
        const left = right - 1;
        const factor =
          right < 0
            ? nodes[nodes.length - 1]
            : right === 0
              ? nodes[0]
              : nodes[left] +
                ((nodes[right] - nodes[left]) * (term - tenors[left])) /
                  (tenors[right] - tenors[left]);
        return (
          acc +
          f.amount *
            (discount_factors ? factor : Math.exp(-(factor + move) * term))
        );
      }, 0),
    0,
  );
  return { base, pv: bps ? pv : base };
}
function ParallelShift({ book, day }: { book: Snapshot; day: string }) {
  const [value, setValue] = useState("100");
  const bps = Number(value);
  const result =
    value !== "" && bps >= 0 && bps <= 10000 ? stressPv(book, day, bps) : null;
  return (
    <section className={F.panel}>
      <h3>{t`Параллельный сдвиг кривой на дату B`}</h3>
      <div className={F.actions}>
        <label>
          {t`Сдвиг вверх, б.п.`}{" "}
          <input
            type="number"
            step="any"
            min={0}
            max={10000}
            required
            value={value}
            onChange={(event) => setValue(event.currentTarget.value)}
          />
        </label>
        <output>
          {result
            ? t`Базовый PV` +
              " " +
              money(result.base) +
              " · " +
              t`PV со сдвигом` +
              " " +
              money(result.pv) +
              " · ΔPV " +
              money(result.pv - result.base, 1, true)
            : t`Нужны активные сделки и сдвиг от 0 до 10 000 б.п.`}
        </output>
      </div>
      {Object.values(book.deals).some((d) => d.error || d.warning) && (
        <small>{t`Расчёт по доступным активным сделкам среза B.`}</small>
      )}
    </section>
  );
}

function Detail({
  report,
  c,
  id,
}: {
  report: PortfolioAnalysis;
  c: Comparison;
  id: string;
}) {
  const a = report.snapshots[c.date_a].deals[id],
    b = report.snapshots[c.date_b].deals[id];
  const row = c.deals.find((item) => item.deal_id === id);
  const [side, setSide] = useState(
    b?.flows.length || !a?.flows.length ? "b" : "a",
  );
  const deal = side === "a" ? a : b;
  const heading = useRef<HTMLHeadingElement>(null);
  useEffect(() => {
    heading.current?.focus();
  }, [id]);
  const changes = row?.schedule_comparison;
  if (!row) {
    return null;
  }
  return (
    <section className={F.panel}>
      <div className={F.row}>
        <h3 ref={heading} tabIndex={-1}>
          {t`Сделка`} {id}
        </h3>
        <label>
          {t`Срез потоков`}{" "}
          <select value={side} onChange={(e) => setSide(e.target.value)}>
            <option value="a">
              {t`A`} · {formatReportDate(c.date_a)}
            </option>
            <option value="b">
              {t`B`} · {formatReportDate(c.date_b)}
            </option>
          </select>
        </label>
      </div>
      <p>
        {t`Остаток долга`} · {money(a?.outstanding)} → {money(b?.outstanding)} ·{" "}
        {t`Ставка`} · {percent(a?.annual_rate)} → {percent(b?.annual_rate)}
      </p>
      <p>
        {t`Погашение`} · {formatReportDate(a?.maturity) || "—"} →{" "}
        {formatReportDate(b?.maturity) || "—"}
      </p>
      {Object.entries(row.factors).map(([id, value]) => (
        <p key={id}>
          {report.components[id]} · {money(value, 1, true)}
        </p>
      ))}
      {changes && (
        <details>
          <summary>
            {t`Проверка графика`} · {formatReportDate(changes.from)} →{" "}
            {formatReportDate(changes.to)}
          </summary>
          <p>
            {t`События по исходному прогнозу`} · {changes.passed_events} ·{" "}
            {t`Основной долг`} {money(changes.passed.principal)} · {t`Проценты`}{" "}
            {money(changes.passed.interest)} · {t`Досрочное погашение`}{" "}
            {money(changes.passed.prepayment)}
          </p>
          <p>
            {t`Оставшиеся события`} · {changes.old_remaining_events} →{" "}
            {changes.new_remaining_events} · {t`Изменений по дате и типу`} ·{" "}
            {changes.changed_keys} · {t`Наибольшая разница`} ·{" "}
            {money(changes.max_amount_difference)}
          </p>
        </details>
      )}
      {row.reason && <p>{row.reason}</p>}
      {deal ? (
        <>
          <p>{deal.error ?? deal.warning}</p>
          <Schedule flows={deal.flows} />
        </>
      ) : (
        <p>{t`Сделка отсутствует в срезе.`}</p>
      )}
    </section>
  );
}
type Props = {
  report: PortfolioAnalysis;
  comparison: Comparison;
  deal: string;
  selectDeal: (id: string) => void;
  changeDate: (date: string) => void;
};
export function DateComparison({
  report,
  comparison: c,
  deal,
  selectDeal,
  changeDate,
}: Props) {
  const a = report.snapshots[c.date_a],
    b = report.snapshots[c.date_b];
  const names: Record<string, string> = {
    common: t`Общая`,
    new: t`Новая`,
    exited: t`Выбывшая`,
    excluded: t`Исключена`,
  };
  const factors = c.ranking.map((r) => ({
    id: r.factor,
    label: report.components[r.factor],
    value: r.amount,
  }));
  const timeline = report.dates.filter(
    (day) => report.scenarios[day].portfolio,
  );
  const residual = c.components.residual;
  const reconciled = residual != null && Math.abs(residual) <= c.tolerance_rub;
  return (
    <>
      <div className={F.kpis}>
        <Kpi
          label={t`PV будущих потоков · A`}
          value={money(c.pv_a)}
          note={formatReportDate(c.date_a)}
        />
        <Kpi
          label={t`PV будущих потоков · B`}
          value={money(c.pv_b)}
          note={formatReportDate(c.date_b)}
        />
        <Kpi
          label={
            c.complete
              ? t`Изменение между датами`
              : t`Разница на оценённой части`
          }
          value={money(c.delta, 1, true)}
          note={
            c.pv_a && c.delta != null
              ? percent(c.delta / Math.abs(c.pv_a))
              : t`Нет базы`
          }
        />
        <Kpi
          label={t`Остаток`}
          value={money(residual)}
          note={reconciled ? t`Вклады сходятся до копейки` : t`Нет сверки`}
        />
      </div>
      {c.warnings.map((w) => (
        <p key={w}>{w}</p>
      ))}
      {residual !== null && !reconciled && (
        <p role="alert">{t`Остаток превышает допуск 0,01 ₽.`}</p>
      )}
      <div className={F.split}>
        <section className={F.panel}>
          <h3>{t`Вклады в изменение PV`}</h3>
          <Bars items={factors} />
          <small>{c.explanation}</small>
        </section>
        <section className={F.panel}>
          <h3>{t`Стоимость портфеля, ₽`}</h3>
          <Plot
            name={t`PV на каждую дату`}
            labels={timeline.map((day) => formatReportDate(day).slice(0, 5))}
            values={timeline.map(
              (day) => report.scenarios[day].portfolio?.values[0][0] ?? 0,
            )}
            onSelect={(index) => changeDate(timeline[index])}
          />
          <h3>{t`Состав портфеля`}</h3>
          {Object.entries(c.counts).map(([id, n]) => (
            <p key={id} className={F.row}>
              {names[id]}
              <b>{n}</b>
            </p>
          ))}
        </section>
      </div>
      <ParallelShift book={b} day={c.date_b} />
      <Composition comparison={c} />
      <details className={F.panel}>
        <summary>{t`Кривые и вклад по срокам`}</summary>
        {a.curve.tenors.join() === b.curve.tenors.join() && (
          <>
            <div className={F.legend}>
              <b>
                {t`A`} · {a.curve.curve_id}
              </b>{" "}
              <b>
                {t`B`} · {b.curve.curve_id}
              </b>
            </div>
            <Plot
              name={t`Кривые, % годовых`}
              labels={a.curve.tenors.map(String)}
              values={a.curve.rates.map((v) => v * 100)}
              reference={b.curve.rates.map((v) => v * 100)}
            />
          </>
        )}
        {c.node_effects ? (
          <Bars
            items={c.node_effects.map((value, i) => ({
              id: String(i),
              label: a.curve.tenors[i] + " " + t`г.`,
              value,
            }))}
          />
        ) : (
          <p>{t`Для вклада по узлам нужны сопоставимые дисконт-факторы.`}</p>
        )}
      </details>
      <section className={F.panel}>
        <h3>{t`Изменения по сделкам`}</h3>
        <div className={F.scroll}>
          <table>
            <thead>
              <tr>
                <th>{t`Сделка`}</th>
                <th>{t`Группа`}</th>
                <th>{t`График`}</th>
                <th>{t`PV · A`}</th>
                <th>{t`PV · B`}</th>
                <th>{t`Вклад`}</th>
                <th>{t`Ограничения`}</th>
              </tr>
            </thead>
            <tbody>
              {c.deals.map((d) => (
                <tr key={d.deal_id}>
                  <td>
                    <button
                      className={F.link}
                      aria-pressed={deal === d.deal_id}
                      onClick={() => selectDeal(d.deal_id)}
                    >
                      {d.deal_id}
                    </button>
                  </td>
                  <td>{names[d.status]}</td>
                  <td>
                    {(b.deals[d.deal_id] ?? a.deals[d.deal_id])?.payment_type}
                  </td>
                  <td>{money(d.pv_a)}</td>
                  <td>{money(d.pv_b)}</td>
                  <td>{money(d.contribution, 1, true)}</td>
                  <td>
                    {d.reason ??
                      a.deals[d.deal_id]?.warning ??
                      b.deals[d.deal_id]?.warning}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>
      {deal && (
        <Detail
          key={deal + c.date_a + c.date_b}
          report={report}
          c={c}
          id={deal}
        />
      )}
      <Explanation
        key={c.date_a + c.date_b + deal}
        enabled={report.assistant_available}
        source={c.date_a + " → " + c.date_b}
        lines={[
          c.explanation,
          "PV " +
            money(c.pv_a) +
            " → " +
            money(c.pv_b) +
            " · ΔPV " +
            money(c.delta, 1, true),
          ...factors.map((f) => f.label + " · " + money(f.value, 1, true)),
          ...c.deals
            .filter((d) => d.deal_id === deal)
            .map((d) => d.deal_id + " · ΔPV " + money(d.contribution, 1, true)),
        ]}
      />
      <div className={F.actions}>
        <button
          onClick={() => exportCsv(report, c, false)}
        >{t`Разложение · CSV`}</button>
        <button
          onClick={() => exportCsv(report, c, true)}
        >{t`Сделки · CSV`}</button>
        <button
          onClick={() =>
            download("comparison", { manifest: report.manifest, comparison: c })
          }
        >{t`Сравнение · JSON`}</button>
      </div>
    </>
  );
}
