import { useState } from "react";
import { t } from "ttag";

import { useAskFactorDashboardMutation } from "metabase/api/factor-analysis";
import type { Flow } from "metabase-types/guards/factor-analysis";

import F from "./FactorAnalysisPage.module.css";
import { save } from "./Market";
import { formatReportDate } from "./Portfolio";

const format = new Intl.NumberFormat("ru-RU", {
  minimumFractionDigits: 2,
  maximumFractionDigits: 2,
});
const axis = new Intl.NumberFormat("ru-RU", {
  maximumSignificantDigits: 4,
  notation: "compact",
});
export const signed = (v: number) => (v > 0 ? "+" + v : String(v));
export function money(
  value: number | null | undefined,
  scale = 1,
  sign = false,
) {
  if (value == null) {
    return "—";
  }
  const amount = Math.abs(value) < 0.005 ? 0 : value;
  const shown =
    amount !== 0 && Math.abs(amount / scale) < 0.005
      ? (amount < 0 ? "−" : "") + "<0,01"
      : format.format(amount / scale);
  return (
    (amount > 0 && sign ? "+" : "") +
    shown +
    " " +
    (scale === 1 ? "₽" : t`тыс. ₽`)
  );
}
export const percent = (value: number | null | undefined) =>
  value == null ? "—" : format.format(value * 100) + "%";
export function download(name: string, data: unknown) {
  save(
    new Blob([JSON.stringify(data, null, 2)], { type: "application/json" }),
    name + ".json",
  );
}

export function Kpi({
  label,
  value,
  note,
  values,
  active = 0,
}: {
  label: string;
  value: string;
  note: string;
  values?: number[];
  active?: number;
}) {
  const min = Math.min(...(values ?? [0])),
    range = Math.max(...(values ?? [0])) - min;
  const points = values?.map((v, i) => [
    2 + (52 * i) / (values.length - 1 || 1),
    range ? 20 - (18 * (v - min)) / range : 11,
  ]);
  return (
    <div className={F.kpi}>
      <div className={F.row}>
        <b>{label}</b>
        {points && (
          <svg viewBox="0 0 56 22" width="56" height="22" aria-hidden="true">
            <polygon
              points={["2,22", ...points, "54,22"].join(" ")}
              fill="currentColor"
              opacity=".1"
            />
            <polyline
              points={points.join(" ")}
              fill="none"
              stroke="currentColor"
              strokeWidth="1.6"
            />
            {points[active] && (
              <circle
                cx={points[active][0]}
                cy={points[active][1]}
                r="2.6"
                fill="currentColor"
              />
            )}
          </svg>
        )}
      </div>
      <strong>{value}</strong>
      <small>{note}</small>
    </div>
  );
}

export function Plot({
  labels,
  values,
  reference,
  active,
  name,
  scale = 1,
  bars = false,
  onSelect,
  positions,
}: {
  labels: string[];
  values: number[];
  reference?: number[];
  active?: number;
  name: string;
  scale?: number;
  bars?: boolean;
  onSelect?: (index: number) => void;
  positions?: number[];
}) {
  const all = values.concat(reference ?? [], bars ? [0] : []);
  if (!all.length) {
    return <p>{t`Нет данных`}</p>;
  }
  const min = Math.min(...all),
    max = Math.max(...all);
  const pad = (max - min) * 0.08 || Math.max(Math.abs(min) * 0.05, 1);
  const low = bars && min === 0 ? 0 : min - pad,
    high = bars && max === 0 && min < 0 ? 0 : max + pad;
  const x = (i: number) =>
    positions && positions.length > 1
      ? 65 +
        (302 * (positions[i] - positions[0])) /
          (positions[positions.length - 1] - positions[0] || 1)
      : 65 +
        (bars ? (i + 0.5) / values.length : i / (values.length - 1 || 1)) * 302;
  const y = (v: number) => 138 - (125 * (v - low)) / (high - low);
  const coords = (series: number[]) =>
    series.map((v, i) => [x(i), y(v)]).join(" ");
  return (
    <svg className={F.plot} viewBox="0 0 396 170" role="img" aria-label={name}>
      {[0, 0.25, 0.5, 0.75, 1].map((f) => (
        <g key={f}>
          <path
            d={`M65 ${138 - 125 * f}H367`}
            stroke="var(--mb-color-border-neutral)"
          />
          <text x="59" y={142 - 125 * f} textAnchor="end">
            {axis.format((low + (high - low) * f) / scale)}
          </text>
        </g>
      ))}
      {active != null && (
        <path
          d={`M${x(active)} 10V140`}
          stroke="currentColor"
          strokeDasharray="2 3"
        />
      )}
      {bars ? (
        <path d={`M65 ${y(0)}H367`} stroke="currentColor" />
      ) : (
        <polyline
          points={coords(values)}
          fill="none"
          stroke="currentColor"
          strokeWidth="2"
        />
      )}
      {reference && (
        <polyline
          points={coords(reference)}
          stroke="var(--fa-orange)"
          strokeWidth="2"
          strokeDasharray="5 3"
          fill="none"
        />
      )}
      {values.map((v, i) => (
        <g key={labels[i] + i}>
          {bars ? (
            <rect
              x={x(i) - 90 / values.length}
              width={180 / values.length}
              y={Math.min(y(v), y(0))}
              height={Math.abs(y(v) - y(0))}
              rx="2"
              fill={v < 0 ? "var(--fa-orange)" : "var(--fa-teal)"}
            />
          ) : (
            <circle
              cx={x(i)}
              cy={y(v)}
              r={active === i ? 4 : 2.8}
              fill="currentColor"
            />
          )}
          {i % Math.ceil(labels.length / 6) === 0 && (
            <text x={x(i)} y="158" textAnchor="middle">
              {labels[i]}
            </text>
          )}
          <rect
            x={x(i) - Math.min(14, 150 / labels.length)}
            width={Math.min(28, 300 / labels.length)}
            y="5"
            height="138"
            fill="transparent"
            onClick={onSelect ? () => onSelect(i) : undefined}
            style={{ cursor: onSelect ? "pointer" : "default" }}
          >
            <title>
              {labels[i]} · {format.format(v / scale)}
              {reference && " / " + format.format(reference[i] / scale)}
            </title>
          </rect>
        </g>
      ))}
    </svg>
  );
}

export type Contribution = { id: string; label: string; value: number };
export function Bars({
  items,
  scale = 1,
  select,
  selected,
}: {
  items: Contribution[];
  scale?: number;
  select?: (key: string) => void;
  selected?: string;
}) {
  const max = Math.max(0.005, ...items.map((x) => Math.abs(x.value)));
  return (
    <div className={F.bars}>
      {items.map(({ id, value, label }) => {
        const content = (
          <>
            <span className={F.row}>
              <span>{label}</span>
              <b
                className={
                  value < -0.005
                    ? F.negative
                    : value > 0.005
                      ? F.positive
                      : undefined
                }
              >
                {money(value, scale, true)}
              </b>
            </span>
            <span className={F.track}>
              <i
                style={{
                  width: (50 * Math.abs(value)) / max + "%",
                  [value < 0 ? "right" : "left"]: "50%",
                  background: value < 0 ? "var(--fa-orange)" : "var(--fa-teal)",
                }}
              />
            </span>
          </>
        );
        return select ? (
          <button
            key={id}
            aria-pressed={selected === id}
            onClick={() => select(id)}
          >
            {content}
          </button>
        ) : (
          <div key={id}>{content}</div>
        );
      })}
    </div>
  );
}

export function Schedule({ flows }: { flows: Flow[] }) {
  const types: Record<string, string> = {
    interest: t`Проценты`,
    principal: t`Основной долг`,
    prepayment: t`Досрочное погашение`,
    subsidy: t`Субсидия`,
    close: t`Закрытие`,
  };
  if (!flows.length) {
    return <p>{t`Будущих платежей нет.`}</p>;
  }
  return (
    <div className={F.scroll}>
      <table>
        <thead>
          <tr>
            <th>{t`Дата выплаты`}</th>
            <th>{t`Тип`}</th>
            <th>{t`Сумма`}</th>
          </tr>
        </thead>
        <tbody>
          {flows.map((f, i) => (
            <tr key={i}>
              <td>{formatReportDate(f.payment_date)}</td>
              <td>
                {types[f.source_type ?? ""] ??
                  types[f.flow_type] ??
                  f.flow_type}
              </td>
              <td>{money(f.amount)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export function Explanation({
  enabled,
  source,
  lines,
}: {
  enabled: boolean;
  source: string;
  lines: string[];
}) {
  const [question, setQuestion] = useState("");
  const [history, setHistory] = useState<string[]>([]);
  const [ask, { isLoading, error, data }] = useAskFactorDashboardMutation();
  const facts = lines
    .slice(0, 80)
    .map((text, index) => ({ id: String(index), source, text }));
  return (
    <details className={F.panel}>
      <summary>
        {enabled ? t`Вопрос по расчёту · МАИ` : t`Пояснение к расчёту`}
      </summary>
      {lines.map((line, i) => (
        <p key={i}>{line}</p>
      ))}
      {enabled && (
        <form
          className={F.actions}
          onSubmit={async (e) => {
            e.preventDefault();
            const result = await ask({ question, facts, history });
            if (result.data) {
              setHistory([...history, question].slice(-3));
              setQuestion("");
            }
          }}
        >
          <input
            aria-label={t`Вопрос о расчёте`}
            placeholder={t`Почему изменился PV?`}
            value={question}
            maxLength={500}
            required
            onChange={(e) => setQuestion(e.target.value)}
          />
          <button disabled={isLoading || !question.trim()}>
            {isLoading ? t`Проверяем ответ…` : t`Спросить`}
          </button>
        </form>
      )}
      {error != null && (
        <p role="alert">{t`Не удалось подтвердить ответ по данным расчёта.`}</p>
      )}
      {data && (
        <div>
          {!data.blocks.length && t`Недостаточно данных для ответа.`}
          {data.blocks.map((block, i) => (
            <p key={i}>
              {block.text}
              <br />
              <small>
                {block.refs
                  .map((id) => facts.find((f) => f.id === id)?.text)
                  .join(" · ")}
              </small>
            </p>
          ))}
        </div>
      )}
    </details>
  );
}
