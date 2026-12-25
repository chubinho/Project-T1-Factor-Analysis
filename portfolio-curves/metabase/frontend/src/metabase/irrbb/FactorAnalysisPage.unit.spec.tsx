import userEvent from "@testing-library/user-event";
import fetchMock from "fetch-mock";

import {
  setupFactorAnalysisAccessDenied,
  setupFactorReport,
  setupPendingPortfolioRuns,
  setupPublishedPortfolioRuns,
} from "__support__/server-mocks/factor-analysis";
import { setupIrrbbEndpoints } from "__support__/server-mocks/irrbb";
import { act, renderWithProviders, screen, waitFor } from "__support__/ui";
import { closeNavbar } from "metabase/redux/app";
import { RouterProviderMemory } from "metabase/router";
import { getIsNavbarOpen } from "metabase/selectors/app";
import { irrbbUrl } from "metabase/urls/irrbb";

import { stressPv } from "./DateComparison";
import { scenarioAmounts } from "./DealAnalysis";
import { irrbbRoutes } from "./routes";

describe("Factor analysis", () => {
  it("reopens the main sidebar during loading and after an error", async () => {
    const finish = setupPendingPortfolioRuns();
    setupFactorAnalysisAccessDenied();
    const { store } = renderWithProviders(
      <RouterProviderMemory
        loadingFallback={<div />}
        initialRoute={irrbbUrl("factor-analysis")}
        routes={irrbbRoutes}
      />,
    );
    const menu = { name: "Открыть меню разделов" };
    async function reopenMenu() {
      act(() => {
        store.dispatch(closeNavbar());
      });
      await userEvent.click(await screen.findByRole("button", menu));
      expect(getIsNavbarOpen(store.getState())).toBe(true);
      expect(screen.queryByRole("button", menu)).not.toBeInTheDocument();
    }
    await reopenMenu();
    await waitFor(() => {
      expect(
        fetchMock.callHistory.lastCall("path:/api/factor-analysis/report")
          ?.options.body,
      ).toBe(JSON.stringify({ mode: "demo" }));
    });
    finish();
    expect(await screen.findByRole("alert")).toBeVisible();
    await reopenMenu();
  });

  it("never substitutes a demo for a requested run", async () => {
    setupIrrbbEndpoints();
    renderWithProviders(
      <RouterProviderMemory
        loadingFallback={<div />}
        initialRoute={irrbbUrl("factor-analysis") + "?run=abc"}
        routes={irrbbRoutes}
      />,
    );
    expect(await screen.findByRole("alert")).toBeVisible();
    expect(
      fetchMock.callHistory.calls("path:/api/factor-analysis/report"),
    ).toHaveLength(0);
  });

  it("loads the dashboard directly and reports missing privileges", async () => {
    setupIrrbbEndpoints();
    setupFactorAnalysisAccessDenied();
    renderWithProviders(
      <RouterProviderMemory
        loadingFallback={<div />}
        initialRoute={irrbbUrl("factor-analysis")}
        routes={irrbbRoutes}
      />,
    );
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "нужны права администратора",
    );
    expect(
      fetchMock.callHistory.lastCall("path:/api/factor-analysis/report")
        ?.options.body,
    ).toBe(JSON.stringify({ mode: "demo" }));
    expect(screen.queryByText("Альтернативное демо")).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Повторить" }));
    expect(await screen.findByRole("alert")).toBeVisible();
    expect(
      fetchMock.callHistory.calls("path:/api/factor-analysis/report"),
    ).toHaveLength(2);
  });
});

type SetupOpts = NonNullable<Parameters<typeof setupFactorReport>[0]>;

function openPublishedRun(options: SetupOpts = {}) {
  setupPublishedPortfolioRuns();
  const request = setupFactorReport(options);
  const selected = request.dataset.runs[0].run_id;
  renderWithProviders(
    <RouterProviderMemory
      loadingFallback={<div />}
      initialRoute={irrbbUrl("factor-analysis", selected)}
      routes={irrbbRoutes}
    />,
  );
  return request;
}

it("displays the calculator response for two comparable runs across all three tabs", async () => {
  const request = openPublishedRun();
  expect(
    await screen.findByRole("heading", { name: "Сделка 101" }),
  ).toBeVisible();
  expect(screen.getByText("Команды 1 и 2")).toBeVisible();
  expect(screen.getByLabelText("Прогон команды 1")).toHaveValue(
    request.dataset.runs[0].run_id,
  );
  const raw = fetchMock.callHistory.lastCall("path:/api/factor-analysis/report")
    ?.options.body;
  if (typeof raw !== "string") {
    throw new Error("Missing calculator payload");
  }
  expect(JSON.parse(raw)).toEqual(request);
  await userEvent.click(screen.getByRole("button", { name: "Сравнение дат" }));
  const shift = screen.getByRole("spinbutton", { name: /Сдвиг вверх/ });
  expect(shift).toHaveValue(100);
  await userEvent.clear(shift);
  await userEvent.type(shift, "75");
  expect(shift).toHaveValue(75);
  await userEvent.click(
    screen.getByRole("button", { name: "Поменять даты местами" }),
  );
  expect(screen.getByLabelText("Дата B")).toHaveValue(
    request.dataset.runs[1].as_of,
  );
  await userEvent.click(
    screen.getByRole("button", { name: "Важность факторов" }),
  );
  expect(screen.getByText("Истории недостаточно")).toBeVisible();
  await userEvent.click(screen.getByRole("button", { name: "Анализ сделок" }));
  expect(screen.getByRole("heading", { name: "Сделка 101" })).toBeVisible();
  expect(
    fetchMock.callHistory.calls("path:/api/factor-analysis/report"),
  ).toHaveLength(1);
});

async function changeSource(name: string) {
  await userEvent.click(screen.getByText("Источники и методика"));
  await userEvent.click(screen.getByRole("button", { name }));
}

it("keeps local preview diagnostics out of the dashboard and exposes the switch first in sources", async () => {
  const failGateway = setupPendingPortfolioRuns();
  setupFactorReport();
  renderWithProviders(
    <RouterProviderMemory
      loadingFallback={<div />}
      initialRoute={irrbbUrl("factor-analysis")}
      routes={irrbbRoutes}
    />,
  );
  await screen.findByRole("status");
  failGateway();
  const sources = await screen.findByText("Источники и методика");
  expect(
    screen.queryByText(
      /шлюзом команды 1|Показаны синтетические|Синтетическое демо/,
    ),
  ).not.toBeInTheDocument();
  expect(screen.getByText("Синтетические данные")).not.toBeVisible();
  const refresh = screen.getByText("Обновить данные");
  expect(refresh).not.toBeVisible();
  await userEvent.click(sources);
  expect(refresh).toBeVisible();
  expect(screen.getByText("Синтетические данные")).toBeVisible();
  await userEvent.click(
    screen.getByRole("button", { name: "Синтетический пример на две даты" }),
  );
  expect(await screen.findByText("Вернуться к портфелю")).not.toBeVisible();
  await changeSource("Вернуться к портфелю");
  expect(
    await screen.findByText("Синтетический пример на две даты"),
  ).not.toBeVisible();
});

it("only opens the two-date sample on request and restores the selected team run", async () => {
  const request = openPublishedRun();
  expect(await screen.findByText("Команды 1 и 2")).toBeVisible();
  await userEvent.click(screen.getByRole("button", { name: "Сравнение дат" }));
  const sample = "Синтетический пример на две даты";
  expect(screen.getByText(sample)).not.toBeVisible();
  expect(
    fetchMock.callHistory.calls("path:/api/factor-analysis/report"),
  ).toHaveLength(1);
  await changeSource(sample);
  expect(await screen.findByText("Синтетические данные")).not.toBeVisible();
  expect(screen.getByText("Вернуться к портфелю")).not.toBeVisible();
  await userEvent.click(screen.getByText("Источники и методика"));
  expect(screen.getByText("Синтетические данные")).toBeVisible();
  expect(screen.getByText("Профиль портфеля")).toBeVisible();
  expect(screen.queryByLabelText("Прогон команды 1")).not.toBeInTheDocument();
  expect(
    fetchMock.callHistory.lastCall("path:/api/factor-analysis/report")?.options
      .body,
  ).toBe(JSON.stringify({ mode: "alternative" }));
  await userEvent.click(
    screen.getByRole("button", { name: "Обновить данные" }),
  );
  await waitFor(() => {
    expect(
      fetchMock.callHistory.calls("path:/api/factor-analysis/report"),
    ).toHaveLength(3);
  });
  expect(
    fetchMock.callHistory.lastCall("path:/api/factor-analysis/report")?.options
      .body,
  ).toBe(JSON.stringify({ mode: "alternative" }));
  await userEvent.click(
    screen.getByRole("button", { name: "Вернуться к портфелю" }),
  );
  expect(await screen.findByText("Команды 1 и 2")).toBeVisible();
  expect(screen.getByLabelText("Прогон команды 1")).toHaveValue(
    request.dataset.runs[0].run_id,
  );
  expect(screen.getByText("Профиль портфеля")).toBeVisible();
  expect(screen.queryByText("Синтетические данные")).not.toBeInTheDocument();
});

it("rejects a published report returned for the synthetic example and lets the user go back", async () => {
  openPublishedRun({ wrongSample: true });
  expect(await screen.findByText("Команды 1 и 2")).toBeVisible();
  await changeSource("Синтетический пример на две даты");
  expect(await screen.findByRole("alert")).toHaveTextContent(
    "другой набор данных",
  );
  await changeSource("Вернуться к портфелю");
  expect(await screen.findByText("Команды 1 и 2")).toBeVisible();
});

it("distinguishes unconfirmed closures and missing repayments from zero", async () => {
  openPublishedRun({ missingClosure: true });
  await userEvent.click(
    await screen.findByRole("button", { name: "Сравнение дат" }),
  );
  expect(screen.getByText("Не подтверждено")).toBeVisible();
  expect(
    screen.getByText(/Сделок без подтверждения закрытия — 1/),
  ).toBeVisible();
  expect(screen.getAllByText("Нет данных")).toHaveLength(3);
});

it("rejects a response that does not contain the requested run revisions", async () => {
  openPublishedRun({ stale: true });
  expect(await screen.findByRole("alert")).toHaveTextContent("другие срезы");
  expect(screen.queryByText("Синтетические данные")).not.toBeInTheDocument();
});

it("separates joint shocks without counting the interaction twice", () => {
  const values = { 0: { 0: 200, 200: 212 }, 100: { 0: 195, 200: 206 } };
  const result = scenarioAmounts(
    { values, eligible: true, reason: null },
    100,
    200,
  );
  expect(result).toEqual({
    base: 200,
    pv: 206,
    delta: 6,
    curve: -5,
    rate: 12,
    interaction: -1,
  });
});
it("shifts Team 2 discount nodes before interpolation for fractional bps", () => {
  const result = stressPv(
    {
      curve: {
        curve_id: "RUB",
        curve_version: "1",
        tenors: [0.5, 1.5],
        rates: [0.1, 0.11],
        discount_factors: [0.95, 0.85],
      },
      deals: {
        "101": {
          status: "active",
          maturity: "2027-01-01",
          payment_type: "SIMPLE",
          rate_type: "fixed",
          annual_rate: 0.1,
          outstanding: 100,
          error: null,
          warning: null,
          pv: 90,
          flows: [
            { payment_date: "2027-01-01", amount: 100, flow_type: "principal" },
          ],
        },
      },
    },
    "2026-01-01",
    37.5,
  );
  expect(result?.base).toBe(90);
  expect(result?.pv).toBeCloseTo(
    50 * (0.95 * Math.exp(-0.00375 * 0.5) + 0.85 * Math.exp(-0.00375 * 1.5)),
    8,
  );
});
