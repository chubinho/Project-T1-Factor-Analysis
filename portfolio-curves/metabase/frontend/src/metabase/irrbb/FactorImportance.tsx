import { useState } from "react";
import { t } from "ttag";

import type {
  Comparison,
  PortfolioAnalysis,
} from "metabase-types/guards/factor-analysis";

import F from "./FactorAnalysisPage.module.css";
import { Bars, Explanation, Plot, download, money } from "./FactorCharts";

type Model = Extract<PortfolioAnalysis["history"], { status: "ok" }>;
function Diagnostics({
  history: h,
  names,
}: {
  history: Model;
  names: Record<string, string>;
}) {
  return (
    <>
      <details className={F.panel}>
        <summary>{t`Проверка моделей · MAE и RMSE`}</summary>
        <p>
          {t`Наблюдения для обучения`} · {h.train_n} · {t`для проверки`} ·{" "}
          {h.test_n}
        </p>
        <div className={F.scroll}>
          <table>
            <thead>
              <tr>
                <th>{t`Период`}</th>
                <th>{t`Модель`}</th>
                <th>MAE</th>
                <th>RMSE</th>
              </tr>
            </thead>
            <tbody>
              {[{ period: t`Все периоды`, ...h.fit }, ...h.per_period].flatMap(
                (p) =>
                  Object.entries(p).map(([key, v]) =>
                    typeof v === "object" ? (
                      <tr key={p.period + key}>
                        <td>{p.period}</td>
                        <td>
                          {key === "linear"
                            ? "Ridge"
                            : key === "nonlinear"
                              ? "Extra Trees"
                              : t`По графику`}
                        </td>
                        <td>{money(v.mae)}</td>
                        <td>{money(v.rmse)}</td>
                      </tr>
                    ) : null,
                  ),
              )}
            </tbody>
          </table>
        </div>
      </details>
      <details className={F.panel}>
        <summary>{t`Все признаки и разброс оценок`}</summary>
        {h.importance.map((item) => (
          <p key={item.feature}>
            {names[item.feature]} ·{" "}
            {item.reason ?? money(item.mean) + " ± " + money(item.std)}
          </p>
        ))}
      </details>
      <details className={F.panel}>
        <summary>
          {t`Нелинейные зависимости`} · {h.nonlinear.length}
        </summary>
        {h.nonlinear.map((item) => (
          <details key={item.feature}>
            <summary>
              {names[item.feature]} · {item.status}
            </summary>
            {item.responses.map((r) => (
              <div key={r.period}>
                <h3>{r.period}</h3>
                <Plot
                  name={names[item.feature]}
                  labels={r.points.map((p) =>
                    p.level.toLocaleString("ru-RU", {
                      maximumSignificantDigits: 3,
                    }),
                  )}
                  positions={r.points.map((p) => p.level)}
                  values={r.points.map((p) => p.mean)}
                  reference={r.points.map((p) => p.linear)}
                />
                <table>
                  <thead>
                    <tr>
                      <th>{t`Уровень`}</th>
                      <th>{t`Наблюдений`}</th>
                      <th>{t`Средняя ΔPV`}</th>
                      <th>{t`Прямая`}</th>
                    </tr>
                  </thead>
                  <tbody>
                    {r.points.map((p) => (
                      <tr key={p.level}>
                        <td>{p.level.toLocaleString("ru-RU")}</td>
                        <td>{p.n}</td>
                        <td>{money(p.mean)}</td>
                        <td>{money(p.linear)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            ))}
          </details>
        ))}
      </details>
      <details className={F.panel}>
        <summary>
          {t`Взаимодействия признаков`} · {h.interactions.length}
        </summary>
        {h.interactions.map((item) => (
          <details key={item.feature_a + item.feature_b}>
            <summary>
              {names[item.feature_a]} × {names[item.feature_b]} · {item.status}
            </summary>
            {item.responses.map((r) => (
              <div key={r.period}>
                <p>
                  {r.period} · {t`Разность эффектов`} ·{" "}
                  {money(r.interaction, 1, true)}
                </p>
                <table>
                  <thead>
                    <tr>
                      <th>{names[item.feature_a]}</th>
                      <th>{names[item.feature_b]}</th>
                      <th>{t`Наблюдений`}</th>
                      <th>{t`ΔPV`}</th>
                    </tr>
                  </thead>
                  <tbody>
                    {r.cells.map((p, i) => (
                      <tr key={i}>
                        <td>{p.a}</td>
                        <td>{p.b}</td>
                        <td>{p.n}</td>
                        <td>{money(p.mean)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            ))}
          </details>
        ))}
      </details>
    </>
  );
}

function ModelImportance({
  history: h,
  names,
}: {
  history: Model;
  names: Record<string, string>;
}) {
  const ranked = h.importance
    .flatMap((item) =>
      item.mean == null
        ? []
        : [{ id: item.feature, label: names[item.feature], value: item.mean }],
    )
    .sort((a, b) => Math.abs(b.value) - Math.abs(a.value));
  const [feature, setFeature] = useState(ranked[0]?.id);
  return (
    <>
      <div className={F.split}>
        <section className={F.panel}>
          <h3>{t`Что важно для модели`}</h3>
          <p>{t`Рост средней абсолютной ошибки при перемешивании признака внутри периода. Эти суммы не входят в разложение PV.`}</p>
          <Bars items={ranked} selected={feature} select={setFeature} />
        </section>
        <section className={F.panel}>
          <h3>{names[feature]}</h3>
          <small>{t`Рост ошибки по периодам проверки`}</small>
          {Object.entries(h.importance_per_period).map(([period, items]) => (
            <p className={F.row} key={period}>
              {period}
              <b>
                {money(items.find((i) => i.feature === feature)?.mean, 1, true)}
              </b>
            </p>
          ))}
        </section>
      </div>
      <Diagnostics history={h} names={names} />
    </>
  );
}

export function FactorImportance({
  report,
  comparison: c,
  openDeal,
}: {
  report: PortfolioAnalysis;
  comparison: Comparison;
  openDeal: (id: string) => void;
}) {
  const h = report.history;
  const ranking = c.ranking.map((r) => ({
    id: r.factor,
    value: r.amount,
    label: report.components[r.factor],
  }));
  const [factor, setFactor] = useState(ranking[0]?.id);
  const rows = c.deals
    .flatMap((d) => {
      const value = d.status === factor ? d.contribution : d.factors[factor];
      return value == null ? [] : [{ id: d.deal_id, label: d.deal_id, value }];
    })
    .sort((a, b) => Math.abs(b.value) - Math.abs(a.value));
  return (
    <>
      <div className={F.split}>
        <section className={F.panel}>
          <h3>{t`Вклады в изменение PV`}</h3>
          <small>{t`Выберите фактор для разбивки по сделкам`}</small>
          <Bars items={ranking} selected={factor} select={setFactor} />
        </section>
        <section className={F.panel}>
          <div className={F.row}>
            <h3>{report.components[factor]}</h3>
            <b>{money(c.components[factor], 1, true)}</b>
          </div>
          <div className={F.scroll}>
            {rows.length ? (
              <Bars items={rows} select={openDeal} />
            ) : (
              <p>{t`Нет оценённых сделок по этому фактору.`}</p>
            )}
          </div>
        </section>
      </div>
      {h.status === "ok" ? (
        <ModelImportance history={h} names={report.features} />
      ) : (
        <section className={F.panel}>
          <h3>{t`Истории недостаточно`}</h3>
          <p>{h.reason}</p>
        </section>
      )}
      <Explanation
        key={factor}
        enabled={report.assistant_available}
        source={c.date_a + " → " + c.date_b}
        lines={[
          c.explanation,
          ...rows
            .slice(0, 5)
            .map(
              (r) =>
                report.components[factor] +
                " · " +
                r.label +
                " · " +
                money(r.value, 1, true),
            ),
          ...(h.status === "ok"
            ? h.importance.map(
                (i) => report.features[i.feature] + " · ΔMAE " + money(i.mean),
              )
            : [h.reason]),
        ]}
      />
      <div>
        <button
          onClick={() =>
            download("history", {
              analysis: h,
              manifest: report.manifest,
              local_ranking: c.ranking,
              date_a: c.date_a,
              date_b: c.date_b,
            })
          }
        >{t`Важность факторов · JSON`}</button>
      </div>
    </>
  );
}
