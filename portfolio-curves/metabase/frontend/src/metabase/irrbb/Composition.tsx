import { t } from "ttag";

import type { PortfolioAnalysis } from "metabase-types/guards/factor-analysis";

import F from "./FactorAnalysisPage.module.css";
import { formatReportDate } from "./Portfolio";

const formatMoney = new Intl.NumberFormat("ru-RU", {
  style: "currency",
  currency: "RUB",
  maximumFractionDigits: 2,
});
const formatNumber = new Intl.NumberFormat("ru-RU", {
  maximumFractionDigits: 2,
});
const money = (value: number | null) =>
  value === null ? "—" : formatMoney.format(value);
const number = (value: number | null, unit: string, scale = 1) =>
  value === null ? "—" : formatNumber.format(value * scale) + " " + unit;
function rateType(type: string) {
  switch (type) {
    case "fixed":
      return t`Фиксированная`;
    case "floating":
      return t`Плавающая`;
    default:
      return type;
  }
}

export function Composition({
  comparison,
}: {
  comparison: PortfolioAnalysis["comparison"];
}) {
  const { composition } = comparison;
  const {
    a,
    b,
    delta,
    new_deals: deals,
    new_groups: groups,
    repayment,
  } = composition;
  const incomplete = !composition.complete || comparison.counts.excluded > 0;
  const uncertainClosure =
    !composition.complete || repayment.unconfirmed_closures > 0;
  const payment = (value: number) =>
    incomplete && value === 0 ? t`Нет данных` : money(value);
  const metrics = [
    {
      label: t`Активные сделки`,
      a: a.count,
      b: b.count,
      delta: b.count - a.count,
      format: formatNumber.format,
    },
    {
      label: t`Остаток основного долга`,
      a: a.outstanding,
      b: b.outstanding,
      delta: delta.outstanding,
      format: money,
    },
    {
      label: t`Средневзвешенная ставка`,
      a: a.weighted_rate,
      b: b.weighted_rate,
      delta: delta.weighted_rate,
      format: (value: number | null) => number(value, "%", 100),
      deltaFormat: (value: number | null) => number(value, t`п.п.`, 100),
    },
    {
      label: t`Средневзвешенный оставшийся срок`,
      a: a.weighted_years,
      b: b.weighted_years,
      delta: delta.weighted_years,
      format: (value: number | null) => number(value, t`г.`),
    },
  ];
  return (
    <>
      <section className={F.panel}>
        <h2>{t`Профиль портфеля`}</h2>
        <div className={F.scroll}>
          <table>
            <thead>
              <tr>
                <th>{t`Показатель`}</th>
                <th>{formatReportDate(comparison.date_a)}</th>
                <th>{formatReportDate(comparison.date_b)}</th>
                <th>{t`Изменение`}</th>
              </tr>
            </thead>
            <tbody>
              {metrics.map((metric) => (
                <tr key={metric.label}>
                  <th scope="row">{metric.label}</th>
                  <td>{metric.a === null ? "—" : metric.format(metric.a)}</td>
                  <td>{metric.b === null ? "—" : metric.format(metric.b)}</td>
                  <td>
                    {metric.delta === null
                      ? "—"
                      : (metric.deltaFormat ?? metric.format)(metric.delta)}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <p>{t`Веса — остатки основного долга активных сделок. Прочерк означает, что исходных данных или положительного остатка долга недостаточно.`}</p>
      </section>

      <section className={F.panel}>
        <div className={F.row}>
          <h2>{t`Новые сделки`}</h2>
          <span>
            {formatReportDate(composition.new_deals_date)} · {deals.length}
          </span>
        </div>
        {groups.length ? (
          <>
            <div className={F.scroll}>
              <table>
                <thead>
                  <tr>
                    <th>{t`Продукт`}</th>
                    <th>{t`График`}</th>
                    <th>{t`Тип ставки`}</th>
                    <th>{t`Сделок`}</th>
                    <th>{t`Основной долг`}</th>
                    <th>{t`Средняя ставка`}</th>
                    <th>{t`Оставшийся срок`}</th>
                    <th>{t`Вклад в PV`}</th>
                  </tr>
                </thead>
                <tbody>
                  {groups.map((group) => (
                    <tr
                      key={JSON.stringify([
                        group.product,
                        group.payment_type,
                        group.rate_type,
                      ])}
                    >
                      <td>{group.product}</td>
                      <td>{group.payment_type}</td>
                      <td>{rateType(group.rate_type)}</td>
                      <td>{group.count}</td>
                      <td>{money(group.outstanding)}</td>
                      <td>{number(group.weighted_rate, "%", 100)}</td>
                      <td>{number(group.weighted_years, t`г.`)}</td>
                      <td>{money(group.contribution)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <details>
              <summary>{t`Список новых сделок`}</summary>
              <div className={F.scroll}>
                <table>
                  <thead>
                    <tr>
                      <th>ID</th>
                      <th>{t`Продукт`}</th>
                      <th>{t`Основной долг`}</th>
                      <th>{t`Ставка`}</th>
                      <th>{t`Дата погашения`}</th>
                      <th>{t`Вклад в PV`}</th>
                    </tr>
                  </thead>
                  <tbody>
                    {deals.map((deal) => (
                      <tr key={deal.deal_id}>
                        <td>{deal.deal_id}</td>
                        <td>{deal.product}</td>
                        <td>{money(deal.outstanding)}</td>
                        <td>{number(deal.annual_rate, "%", 100)}</td>
                        <td>{formatReportDate(deal.maturity)}</td>
                        <td>{money(deal.contribution)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </details>
          </>
        ) : (
          <p>
            {composition.complete
              ? t`Новых оценённых сделок нет.`
              : t`По неполным срезам появление новых сделок не подтверждено.`}
          </p>
        )}
      </section>

      <section className={F.panel}>
        <h2>{t`Погашение и закрытие`}</h2>
        <dl className={F.kpis}>
          <div>
            <dt>{t`Плановое погашение тела`}</dt>
            <dd>{payment(repayment.scheduled_principal_pv)}</dd>
          </div>
          <div>
            <dt>{t`Досрочное погашение`}</dt>
            <dd>
              {repayment.prepayment_observed
                ? money(repayment.prepayment_pv)
                : t`Нет данных`}
            </dd>
          </div>
          <div>
            <dt>{t`Полное закрытие`}</dt>
            <dd>
              {uncertainClosure && repayment.closure_pv === 0
                ? t`Не подтверждено`
                : money(repayment.closure_pv)}
            </dd>
          </div>
          <div>
            <dt>{t`Прочие платежи`}</dt>
            <dd>{payment(repayment.other_expired_pv)}</dd>
          </div>
        </dl>
        {repayment.unconfirmed_closures > 0 && (
          <p>{t`Сделок без подтверждения закрытия — ${repayment.unconfirmed_closures}. Их вклад исключён из расчёта.`}</p>
        )}
        {incomplete && (
          <p>{t`Данные неполные. Суммы показаны только по оценённым сделкам.`}</p>
        )}
        <p>{t`Платежи по общим сделкам берутся из графика более раннего среза. Вклад закрытой сделки уже учтён в закрытии, её платежи повторно не прибавляются.`}</p>
      </section>
    </>
  );
}
