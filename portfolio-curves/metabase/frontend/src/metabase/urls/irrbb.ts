export const IRRBB_PAGES = [
  {
    view: "calculate",
    label: "Расчёт",
    icon: "notebook",
  },
  { view: "history", label: "История", icon: "history" },
  { view: "tables", label: "Таблицы", icon: "table" },
  { view: "report", label: "Отчёт", icon: "document" },
  { view: "factor-analysis", label: "Факторный анализ", icon: "table" },
] as const;

export type IrrbbView = (typeof IRRBB_PAGES)[number]["view"];

export function irrbbUrl(view: IrrbbView, run?: string, deal?: string) {
  const params = new URLSearchParams();
  if (
    run &&
    (view === "tables" || view === "report" || view === "factor-analysis")
  ) {
    params.set("run", run);
    if (view === "report" && deal) {
      params.set("deal", deal);
    }
  }
  return "/irrbb/" + view + (params.size ? "?" + params : "");
}

export function irrbbLinks(pathname: string, search: string) {
  const run = IRRBB_PAGES.some(({ view }) => pathname === irrbbUrl(view))
    ? new URLSearchParams(search).get("run")
    : null;
  return IRRBB_PAGES.map((page) => ({
    ...page,
    url: irrbbUrl(page.view, run ?? undefined),
    selected: pathname === irrbbUrl(page.view),
  }));
}
