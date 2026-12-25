import { IRRBB_PAGES, irrbbUrl } from "metabase/urls/irrbb";

export const irrbbRoutes = IRRBB_PAGES.map(({ view }) => ({
  path: irrbbUrl(view),
  lazy: async () => {
    if (view === "factor-analysis") {
      const { FactorAnalysisPage } = await import("./FactorAnalysisPage");
      return { Component: FactorAnalysisPage };
    }
    const { PortfolioPage } = await import("./PortfolioPage");
    return {
      Component: function IrrbbRoute() {
        return <PortfolioPage view={view} />;
      },
    };
  },
}));
