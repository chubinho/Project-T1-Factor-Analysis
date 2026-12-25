# Факторный анализ в Portfolio Curves

Здесь собраны файлы вкладки React для [InchanterX/portfolio-curves](https://github.com/InchanterX/portfolio-curves) и патч для переноса всей интеграции. Для запуска интерфейса нужен общий проект Metabase. Расчётный сервис можно проверять отдельно.

- [Страница на React](metabase/frontend/src/metabase/irrbb/FactorAnalysisPage.tsx) объединяет анализ сделок, сравнение дат и важность факторов.
- [Клиент API](metabase/frontend/src/metabase/api/factor-analysis.ts) запрашивает прогоны команды 1. [Расчётный сервис](../portfolio-dashboard/src/factor_analysis/web_report.py) использует кривые команды 2.
- [Описание PR](PULL_REQUEST.md), [запуск и методика](factor-analysis/INTEGRATION.md), [проверка данных и выпуск](factor-analysis/RELEASE_RU.md) относятся к общему проекту после применения патча.

## Перенос в общий репозиторий

Из корня этой ветки выполните команды ниже. Они создают отдельный каталог рядом с репозиторием команды. Патч рассчитан на [df827b6f](https://github.com/InchanterX/portfolio-curves/commit/df827b6f2eca9f149f8cad57eb82a75af3667a3a) и содержит все 98 файлов интеграции, включая Python, тесты, настройки сборки и развёртывания. Проверка выполняется до применения изменений.

```bash
set -e
(cd portfolio-curves/transfer && shasum -a 256 -c SHA256SUMS)
patch_file="$(mktemp)"
gzip -dc portfolio-curves/transfer/portfolio-curves-react.patch.gz > "$patch_file"
git clone https://github.com/InchanterX/portfolio-curves.git ../portfolio-curves-review
cd ../portfolio-curves-review
git switch -c feature/react-factor-analysis origin/main
git apply --check --index "$patch_file"
git apply --index "$patch_file"
git diff --cached --check
git diff --cached --stat
rm "$patch_file"
```

Если проверка применения завершилась ошибкой, сверьте текущий main с базовым коммитом. Если интеграция уже есть, повторное применение не требуется. Файлы в этой папке служат для ревью. Копирование поверх общего репозитория может затереть изменения других команд.

В общей копии запустите `bash scripts/check-factor-analysis.sh`. Для локального стенда выполните `docker compose -f compose.factor-analysis-demo.yaml up -d --build` и откройте [вкладку в Metabase](http://localhost:3330/irrbb/factor-analysis) под локальным администратором. Внизу страницы раскройте «Источники и методика» и нажмите «Синтетический пример на две даты». Там же можно вернуться к выбранному портфелю.

## Проверка Python в репозитории команды

Из корня Project-T1-Factor-Analysis выполните команды ниже.

```bash
cd portfolio-dashboard
uv run --no-project --python 3.13 --with-editable '.[team,postgres]' --with pytest python -m pytest -q -rs
```

В этой ветке Python лежит в `portfolio-dashboard/`. В общем проекте путь к нему — `factor-analysis/portfolio-dashboard/`. Тест контракта React учитывает расположение тестового JSON в каждом проекте. Сжатый патч хранит проверенную версию для общего проекта. При доработках нужно обновить и патч.

Три теста внешних данных требуют отдельных выгрузок. Проверка синтетического примера не подтверждает доступ к рабочему шлюзу команды 1 и витрине команды 2.
