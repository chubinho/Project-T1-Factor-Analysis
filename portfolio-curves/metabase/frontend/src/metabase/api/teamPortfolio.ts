import { t } from "ttag";

import {
  type Run,
  isGrid,
  isInfo,
  isPage,
  isRecord,
  isReport,
} from "metabase-types/guards/irrbb";

import { portfolioUrl } from "./portfolio-origin";

const MAX_DEALS = 300;
const MAX_PAYMENTS = 4_000;
const PAGE_SIZE = 500;
const CARD_BATCH = 50;
const PAYMENT_COLUMNS = [
  "deal",
  "sequence",
  "date",
  "event",
  "amount",
  "currency",
  "scenario",
];
const CARD_COLUMNS = [
  "deal_id",
  "discriminator",
  "product",
  "currency_id",
  "current_principal_amt",
  "deal_dttm",
  "maturity_dttm",
  "rate_type_cd",
  "interest_rate",
];

function gatewayMessage(status: number, body: unknown) {
  if (status === 401 || status === 403) {
    return t`Нет доступа к прогонам команды 1. Проверьте права доступа.`;
  }
  const code = isRecord(body) ? body.code : null;
  switch (code) {
    case "gateway-configuration":
      return t`Не настроен адрес шлюза команды 1.`;
    case "tls":
      return t`Не удалось установить защищённое соединение со шлюзом команды 1.`;
    case "dns":
      return t`Не удалось определить адрес шлюза команды 1.`;
    case "connection":
      return t`Не удалось соединиться со шлюзом команды 1.`;
    case "timeout":
      return t`Шлюз команды 1 не ответил вовремя.`;
    default:
      return t`Не удалось получить завершённый отчёт команды 1 (HTTP ${status}).`;
  }
}

async function load(path: string, signal: AbortSignal) {
  const response = await fetch(portfolioUrl(path), { signal });
  const data: unknown = await response.json().catch(() => null);
  if (!response.ok || response.status === 202) {
    throw new Error(gatewayMessage(response.status, data));
  }
  return data;
}

export async function listPortfolioRuns(signal: AbortSignal): Promise<Run[]> {
  const controller = new AbortController();
  const cancel = () => controller.abort();
  signal.addEventListener("abort", cancel, { once: true });
  const timer = setTimeout(cancel, 5500);
  let data: unknown;
  try {
    data = await load("/dashboard/runs", controller.signal);
  } catch (error) {
    if (controller.signal.aborted) {
      throw new Error(t`Шлюз команды 1 не ответил вовремя.`);
    }
    if (error instanceof TypeError) {
      throw new Error(t`Прогоны команды 1 недоступны.`);
    }
    throw error;
  } finally {
    clearTimeout(timer);
    signal.removeEventListener("abort", cancel);
  }
  if (!isInfo(data)) {
    throw new Error(t`Прогоны команды 1 недоступны.`);
  }
  return data.runs.filter(
    (run) =>
      typeof run[4] === "string" &&
      run[2] === "succeeded" &&
      /^\d{4}-\d{2}-\d{2}$/.test(run[4]),
  );
}

async function runIdentity(runId: string, signal: AbortSignal) {
  const query = new URLSearchParams({ name: "public.cp_runs", run: runId });
  const result = await load("/dashboard/table?" + query, signal);
  if (!isGrid(result) || result.rows.length !== 1) {
    throw new Error(t`Не найдены метаданные прогона команды 1.`);
  }
  const index = result.columns.indexOf("body");
  const raw = result.rows[0][index];
  const body: unknown = typeof raw === "string" ? JSON.parse(raw) : raw;
  if (
    !isRecord(body) ||
    body.run_id !== runId ||
    body.state !== "succeeded" ||
    body.results_ready !== true ||
    typeof body.portfolio_id !== "string" ||
    typeof body.snapshot_id !== "string" ||
    typeof body.report_dttm !== "string" ||
    typeof body.report_revision !== "string"
  ) {
    throw new Error(
      t`В метаданных нет идентификатора портфеля, даты или ревизии отчёта.`,
    );
  }
  return {
    run_id: runId,
    portfolio_id: body.portfolio_id,
    snapshot_id: body.snapshot_id,
    as_of: body.report_dttm,
    revision: body.report_revision,
  };
}

function selectFields(record: Record<string, unknown>, fields: string[]) {
  return Object.fromEntries(fields.map((field) => [field, record[field]]));
}

async function loadRun(
  identity: Awaited<ReturnType<typeof runIdentity>>,
  signal: AbortSignal,
) {
  const root = "/v1/runs/" + encodeURIComponent(identity.run_id);
  const summary = await load(root + "/summary", signal);
  if (!isReport(summary) || summary.revision !== identity.revision) {
    throw new Error(
      t`Ревизия сводки расходится с метаданными. Выберите прогон повторно.`,
    );
  }
  const dealCount = summary.summary.deals;
  if (!Number.isInteger(dealCount) || dealCount < 1 || dealCount > MAX_DEALS) {
    throw new Error(t`Веб-анализ поддерживает от 1 до 300 сделок на срез.`);
  }
  const payments: Record<string, unknown>[] = [];
  const dealIds = new Set<string>();
  const cursors = new Set<string>();
  let cursor = "";
  do {
    const query = new URLSearchParams({
      scenario: "base",
      revision: identity.revision,
      limit: String(PAGE_SIZE),
    });
    if (cursor) {
      query.set("cursor", cursor);
    }
    const page = await load(root + "/details?" + query, signal);
    if (
      !isPage(page) ||
      page.revision !== identity.revision ||
      typeof page.next !== "string"
    ) {
      throw new Error(t`Не удалось прочитать платежи опубликованной ревизии.`);
    }
    for (const row of page.rows) {
      if (
        typeof row.deal !== "string" ||
        !/^\d{1,20}$/.test(row.deal) ||
        row.currency !== "643" ||
        row.scenario !== "base"
      ) {
        throw new Error(
          t`Для сравнения поддерживаются базовые потоки рублёвых сделок.`,
        );
      }
      dealIds.add(row.deal);
      payments.push(selectFields(row, PAYMENT_COLUMNS));
    }
    cursor = page.next;
    if (
      payments.length > MAX_PAYMENTS ||
      (cursor && payments.length === MAX_PAYMENTS)
    ) {
      throw new Error(t`Веб-анализ поддерживает до 4 000 платежей на срез.`);
    }
    if (cursor && (!page.rows.length || cursors.has(cursor))) {
      throw new Error(t`Список платежей команды 1 неполный.`);
    }
    cursors.add(cursor);
  } while (cursor);

  if (dealIds.size !== dealCount) {
    throw new Error(
      t`Количество сделок в потоках расходится со сводкой команды 1.`,
    );
  }
  const ids = [...dealIds];
  const cards: Record<string, Record<string, unknown>> = {};
  for (let offset = 0; offset < ids.length; offset += CARD_BATCH) {
    const batch = ids.slice(offset, offset + CARD_BATCH);
    const query = new URLSearchParams({
      run: identity.run_id,
      ids: batch.join(","),
    });
    const data = await load("/dashboard/deals?" + query, signal);
    if (!isRecord(data)) {
      throw new Error(
        t`Команда 1 вернула карточки сделок в неизвестном формате.`,
      );
    }
    for (const id of batch) {
      const card = data[id];
      if (!isRecord(card) || card.deal_id !== id) {
        throw new Error(t`Команда 1 вернула неполный список карточек сделок.`);
      }
      cards[id] = selectFields(card, CARD_COLUMNS);
    }
  }
  return { ...identity, deal_count: dealCount, payments, cards };
}

export async function loadPortfolioHistory(
  runs: Run[],
  selected: string | null,
  signal: AbortSignal,
) {
  const usable = runs.filter(
    (r) => Number(r[3]) > 0 && Number(r[3]) <= MAX_DEALS,
  );
  const anchor = selected ? runs.find((r) => r[0] === selected) : usable[0];
  if (!anchor) {
    throw new Error(
      runs.length
        ? t`Нет подходящих завершённых прогонов до 300 сделок.`
        : t`Нет завершённых прогонов команды 1.`,
    );
  }
  const latest = await runIdentity(anchor[0], signal);
  if (latest.as_of !== anchor[4] || latest.snapshot_id !== anchor[1]) {
    throw new Error(t`Метаданные прогона изменились. Обновите отчёт.`);
  }
  const identities = [latest];
  const candidates = usable.filter((r) => r[4] !== latest.as_of).slice(0, 40);
  for (
    let start = 0;
    start < candidates.length && identities.length < 9;
    start += 4
  ) {
    const group = candidates.slice(start, start + 4);
    const results = await Promise.allSettled(
      group.map((r) => runIdentity(r[0], signal)),
    );
    signal.throwIfAborted();
    results.forEach((result, index) => {
      if (result.status !== "fulfilled" || identities.length === 9) {
        return;
      }
      const item = result.value;
      if (
        item.portfolio_id === latest.portfolio_id &&
        item.as_of === group[index][4] &&
        item.snapshot_id === group[index][1] &&
        !identities.some(
          (other) =>
            other.as_of === item.as_of ||
            other.snapshot_id === item.snapshot_id,
        )
      ) {
        identities.push(item);
      }
    });
  }
  const snapshots = await Promise.all(
    identities.map((identity) => loadRun(identity, signal)),
  );
  return { runs: snapshots };
}
