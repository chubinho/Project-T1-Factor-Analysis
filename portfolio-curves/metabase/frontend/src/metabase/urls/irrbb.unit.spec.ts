import { irrbbLinks, irrbbUrl } from "./irrbb";

describe("IRRBB navigation", () => {
  it("keeps the original order and carries a run to result pages", () => {
    expect(
      irrbbLinks("/irrbb/report", "?run=abc&deal=12").map(({ url }) => url),
    ).toEqual([
      "/irrbb/calculate",
      "/irrbb/history",
      "/irrbb/tables?run=abc",
      "/irrbb/report?run=abc",
      "/irrbb/factor-analysis?run=abc",
    ]);
  });
  it("ignores query parameters from other Metabase pages", () => {
    expect(
      irrbbLinks("/search", "?run=other").some(({ url }) => url.includes("?")),
    ).toBe(false);
  });
  it("links a deal to its report", () => {
    expect(irrbbUrl("report", "abc", "42")).toBe(
      "/irrbb/report?run=abc&deal=42",
    );
  });
});

it("keeps the original Russian labels and highlights the selected section", () => {
  const links = irrbbLinks("/irrbb/tables", "?run=abc");
  expect(links.map((link) => link.label)).toEqual([
    "Расчёт",
    "История",
    "Таблицы",
    "Отчёт",
    "Факторный анализ",
  ]);
  expect(links.filter((link) => link.selected).map((link) => link.url)).toEqual(
    ["/irrbb/tables?run=abc"],
  );
});
