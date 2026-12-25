import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import fetchMock from "fetch-mock";

import {
  setupCsvImportEndpoint,
  setupIrrbbEndpoints,
} from "__support__/server-mocks/irrbb";
import { RouterProviderMemory } from "metabase/router";
import { type IrrbbView, irrbbUrl } from "metabase/urls/irrbb";

import { irrbbRoutes } from "./routes";

type SetupOpts = { view: IrrbbView };
function setup({ view }: SetupOpts) {
  setupIrrbbEndpoints();
  render(
    <RouterProviderMemory
      loadingFallback={<div />}
      initialRoute={irrbbUrl(view)}
      routes={irrbbRoutes}
    />,
  );
}

describe("Portfolio pages", () => {
  it("opens the generated portfolio report", async () => {
    setup({ view: "calculate" });
    expect(
      await screen.findByRole("img", { name: /Годовая доходность/ }),
    ).toBeInTheDocument();
    await userEvent.click(
      screen.getByRole("button", { name: /Запустить расчёт/ }),
    );
    expect(await screen.findByText("Стоимость портфеля")).toBeInTheDocument();
    expect(
      screen.getByRole("link", { name: /Открыть в факторном анализе/ }),
    ).toHaveAttribute("href", "/irrbb/factor-analysis?run=abc");
  });
  it("links history to tables and a specific deal in the report", async () => {
    setup({ view: "history" });
    await userEvent.click(await screen.findByRole("link", { name: "Таблицы" }));
    await userEvent.click(
      await screen.findByRole("link", { name: /42 · В отчёт/ }),
    );
    expect(await screen.findByPlaceholderText("Все")).toHaveValue("42");
    expect(screen.getByRole("link", { name: "К таблицам" })).toHaveAttribute(
      "href",
      "/irrbb/tables?run=abc",
    );
  });
});

describe("Portfolio pages CSV import", () => {
  async function openImport() {
    setup({ view: "calculate" });
    return {
      input: await screen.findByLabelText("Файл сделок (CSV)"),
      submit: screen.getByRole("button", {
        name: "Загрузить и запустить расчёт",
      }),
    };
  }
  it("shows the upload form immediately without a toggle", async () => {
    const { input, submit } = await openImport();
    expect(input).toBeVisible();
    expect(submit).toBeVisible();
    expect(
      screen.queryByRole("button", { name: /Загрузить CSV|Скрыть импорт/ }),
    ).not.toBeInTheDocument();
  });
  function submittedForm() {
    const body: unknown = fetchMock.callHistory.lastCall(
      "path:/api/v1/calculations/import-csv",
      { method: "POST" },
    )?.options.body;
    if (!(body instanceof FormData)) {
      throw new Error("Expected multipart form data");
    }
    return body;
  }
  it("submits a CSV and displays the queued run without claiming completion", async () => {
    setupCsvImportEndpoint();
    const { input, submit } = await openImport();
    const file = new File(["deal_id;amount\n42;100"], "deals.CSV", {
      type: "text/csv",
    });
    await userEvent.upload(input, file);
    await userEvent.type(
      screen.getByLabelText("Название расчёта"),
      "Мой импорт",
    );
    await userEvent.type(screen.getByLabelText("Профиль"), "sample");
    await userEvent.click(submit);
    expect(await screen.findByText(/В очереди.*csv-42/)).toBeInTheDocument();
    const form = submittedForm();
    expect(form.get("file")).toBe(file);
    expect(form.get("run_name")).toBe("Мой импорт");
    expect(form.get("profile")).toBe("sample");
    expect(submit).toBeDisabled();
  });
  it("omits blank fields, shows validation details and allows retry", async () => {
    setupCsvImportEndpoint({ invalid: true });
    const { input, submit } = await openImport();
    await userEvent.upload(
      input,
      new File(["bad"], "bad.csv", { type: "text/csv" }),
    );
    await userEvent.click(submit);
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Проверьте данные Строка 2: нет номера сделки",
    );
    expect(submittedForm().has("run_name")).toBe(false);
    expect(submittedForm().has("profile")).toBe(false);
    expect(submit).toBeEnabled();
  });
  it("blocks empty files and non-CSV uploads", async () => {
    const { input, submit } = await openImport();
    expect(submit).toBeDisabled();
    await userEvent.upload(
      input,
      new File([], "empty.csv", { type: "text/csv" }),
    );
    expect(submit).toBeDisabled();
    await userEvent.upload(
      input,
      new File(["data"], "wrong.xlsx", { type: "text/csv" }),
    );
    expect(submit).toBeDisabled();
    expect(screen.getByRole("alert")).toHaveTextContent("непустой файл");
  });
});
