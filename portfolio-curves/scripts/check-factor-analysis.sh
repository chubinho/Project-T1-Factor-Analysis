#!/usr/bin/env bash
# Run from any folder. No production credentials, live gateway or cluster are needed.
set -euo pipefail
cd "$(dirname "$0")/.."
export PYTHONDONTWRITEBYTECODE=1

check_service() (
  cd factor-analysis/portfolio-dashboard
  uv run --no-project --python 3.13 --with-editable '.[team,postgres]' --with pytest python -m pytest -q -rs
)

check_deployment() {
  uv run --no-project --python 3.13 --with pyyaml==6.0.3 python .github/scripts/test_metabase_release.py
}

check_bridge() (
  cd metabase
  ./bin/test-agent --oss :only '[metabase.curves.rest.factor-analysis-test metabase.api-routes.portfolio-proxy-test]'
)

check_frontend() (
  cd metabase
  if [[ ! -x node_modules/.bin/jest ]]; then
    bun install --frozen-lockfile
  fi
  if [[ ! -f target/cljs_dev/cljs.core.js ]]; then
    node_modules/.bin/shadow-cljs compile app
  fi
  bun run type-check-pure
  bun run test-unit-keep-cljs --runInBand --runTestsByPath \
    frontend/src/metabase/irrbb/{FactorAnalysisPage.unit.spec.tsx,PortfolioPage.unit.spec.tsx,origin.unit.spec.ts} \
    frontend/src/metabase/urls/irrbb.unit.spec.ts frontend/src/metabase/redux/app.unit.spec.ts
  bun run test-unit-keep-cljs --runInBand -t 'shows portfolio links in order immediately after Home' \
    --runTestsByPath frontend/src/metabase/nav/containers/MainNavbar/tests/common.unit.spec.tsx
)

case "${1:-all}" in
  service) check_service ;;
  deployment) check_deployment ;;
  bridge) check_bridge ;;
  frontend) check_frontend ;;
  all) check_service; check_deployment; check_frontend; check_bridge ;;
  *) echo "Usage: bash scripts/check-factor-analysis.sh [all|service|deployment|frontend|bridge]" >&2; exit 2 ;;
esac
