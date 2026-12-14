#!/bin/zsh
set -eu
cd "${0:A:h}"
export PYTHONPATH="$PWD/src"
python_bin=python3
for candidate in .venv/bin/python ../../../../../.venv/bin/python; do
  if [[ -x "$candidate" ]]; then
    python_bin="$PWD/$candidate"
    break
  fi
done
if [[ ! -f output/calendar/index.html ]]; then
  "$python_bin" run_calendar.py
fi
echo 'Факторный анализ · МАИ'
echo 'Вставьте ключ через ⌘V и нажмите Enter. Ввод скрыт.'
echo 'Оставьте это окно открытым. Для остановки нажмите Ctrl+C.'
exec "$python_bin" -m factor_analysis.portfolio_assistant --out output/calendar --ca-file certs/russian-trusted.pem --prompt-key --open --port 8766
