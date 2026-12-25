import { isRecord } from "metabase-types/guards/irrbb";

export function portfolioUrl(path: string) {
  const bootstrap: unknown = window.MetabaseBootstrap;
  const enabled =
    path !== "/dashboard/curves" &&
    isRecord(bootstrap) &&
    bootstrap["portfolio-proxy-enabled"] === true;
  return (enabled ? "/api/portfolio" : "") + path;
}
