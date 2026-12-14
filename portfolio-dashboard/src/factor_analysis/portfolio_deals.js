// Один список и один расчёт для настольной и мобильной версий.
function resetScope(initial = false) {
  const selector = byId("scope");
  const prior = selector.value;
  const {dataset,day} = selectedScenario();
  const ids = Object.keys(dataset.scopes).sort((a,b)=>a.localeCompare(b,"ru",{numeric:true}));
  selector.innerHTML = option("", "Весь портфель") + ids.map(id=>option(id)).join("");
  const first = ids.find(id=>dataset.scopes[id].eligible) || ids[0] || "";
  selector.value = initial ? first : !prior || ids.includes(prior) ? prior : first;
  byId("find-deal").value = "";
  byId("deal-list").innerHTML = ["",...ids].map(id=>{
    const deal = data.snapshots[day].deals[id];
    return `<button data-id="${esc(id)}"><span>${esc(id || "Весь портфель")}<small>${id?esc(deal.payment_type):"Σ"}</small></span></button>`;
  }).join("") + '<p hidden id="no-match">Сделка не найдена</p>';
  byId("deal-list").onclick = e=>{
    const button = e.target.closest("[data-id]");
    if (!button) return;
    selector.value = button.dataset.id;
    renderScenario();
  };
  filterDeals();
  renderScenario();
}
function filterDeals() {
  const needle=byId("find-deal").value.trim().toLowerCase();
  let n=0;
  for (const button of byId("deal-list").querySelectorAll("[data-id]")) {
    button.hidden = !button.dataset.id.toLowerCase().includes(needle);
    if (!button.hidden && button.dataset.id) n++;
  }
  byId("no-match").hidden = n>0 || !needle;
  byId("deal-count").textContent=n;
}
function updatePicker(day, dataset, id, scope) {
  const deal = data.snapshots[day].deals[id];
  byId("selection").textContent = id ? "Сделка "+id : "Весь портфель";
  byId("terms").textContent = id ? [
    paymentTypes[deal.payment_type] || deal.payment_type,
    deal.annual_rate!=null ? fmt.format(deal.annual_rate*100)+"% годовых" : "",
    deal.maturity ? "до "+localDay(deal.maturity) : ""
  ].filter(Boolean).join("  ·  ") : "В оценке "+Object.keys(dataset.scopes).length+" сделок";
  for (const b of byId("deal-list").querySelectorAll("[data-id]")) {
    b.setAttribute("aria-pressed", String(b.dataset.id===id));
  }
  for (const key of ["market","contract"]) {
    const select=byId(key), steps=byId(key+"-steps");
    steps.innerHTML = [...select.options].map(opt=>`<button data-level="${opt.value}"
      aria-pressed="${opt.selected}" ${select.disabled?"disabled":""}>${opt.text}</button>`).join("");
    if(select.disabled && scope) steps.innerHTML='<span class="muted">Фиксированные потоки</span>';
    steps.onclick=e=>{
      const level=e.target.dataset.level;
      if(level == null) return;
      select.value=level;
      renderScenario();
      steps.querySelector('[aria-pressed="true"]')?.focus({preventScroll:true});
    };
  }
}

function factorBars(items, delta) {
  const max=Math.max(.005,...items.map(([,v])=>Math.abs(v)));
  const residual=items.reduce((rest,[,v])=>rest-v,delta);
  const bars=items.sort((a,b)=>Math.abs(b[1])-Math.abs(a[1])).map(([label,v])=>
    `<div class="factor"><div class="between"><span>${label}</span><b class="${signClass(v)}">${displaySum(v,true)}</b></div>
      <div class="track"><b class="${signClass(v)}" style="${v<0?"right":"left"}:50%;width:${50*Math.abs(v)/max}%"></b></div></div>`
  ).join("");
  return `<div class="panel contribution"><h3>Вклад факторов</h3>${bars}
    <div class="between balance"><span>Остаток</span><span>${displaySum(residual,true)}</span></div>
    ${Math.abs(residual)>.01?warn("Расхождение превышает 0,01 ₽"):""}</div>`;
}

function showAnalysis(r) {
  const {day, dataset, id, scope, market, contract, levels, grid, points, shape, coverage,
    scenarioNote, replayNote, v00, v01, v10, v11, marketEffect, contractEffect, interaction}=r;
  const deal=data.snapshots[day].deals[id];
  const locked=byId("contract").disabled;
  const delta=v11-v00;
  const factors=[["Рыночная кривая",marketEffect]];
  if(!locked) factors.push(["Ставка договора",contractEffect],["Взаимодействие",interaction]);
  const root=byId("scenario-results");
  const rankPosition=byId("ranking")?.scrollTop || 0;
  const opened=[...root.querySelectorAll("details[open][id]")].map(el=>el.id);
  const scale=+byId("display-unit").value;
  const charts=responseCharts(points.map(([x,y])=>[x,y/scale]),responseMode==="market"?market:contract);
  const slice=fn=>data.levels.map(m=>fn(grid[m]));
  const baseline=slice(g=>g[0]), stressed=slice(g=>g[contract]);
  const shock=slice(g=>g[contract]-v00);
  const joint=slice(g=>g[contract]-g[0]-contractEffect);
  const details=`<details class="panel" id="method"><summary>Расчёт и допущения</summary>
    <p>${esc(scenarioNote)} ${esc(replayNote)}</p><p>${esc(coverage)} ${!id?esc(scope.reason||""):""}</p>
    <p>Мини-графики показывают эффект сдвига кривой от −200 до +200 б.п. при фиксированном сдвиге ставки договора. Для базового PV сдвиг договора нулевой.</p>
    <p>Кривая ${esc(curveLabel(day))} · 100 б.п. = 1 п.п.</p>
    ${locked?"":table(["Рыночная кривая","Договор без сдвига","Договор "+shiftLabel(contract)+" б.п."],[
      row([cell("Без сдвига"), cell(money(v00),"num"),cell(money(v01),"num")]),
      row([cell(shiftLabel(market)+" б.п."), cell(money(v10),"num"),cell(money(v11),"num")])])+
      '<p>Взаимодействие равно совместному изменению PV за вычетом двух отдельных вкладов. Оно уже учтено в итоге.</p>'}
    </details>`;
  root.innerHTML=`
    ${!dataset.coverage_complete?warn("Неполный охват. Без оценки — "+Object.keys(dataset.excluded).length):""}
    ${dataset.warnings.map(warn).join("")}
    ${Object.keys(dataset.excluded).length?`<details><summary>Исключённые сделки</summary>${Object.entries(dataset.excluded).map(([name,error])=>warn(name+" · "+error)).join("")}</details>`:""}
    ${locked && scope.reason?warn(scope.reason):""}
    <small class="spark-note">Мини-графики показывают сдвиг рыночной кривой от −200 до +200 б.п. на одну дату</small>\n    <div class="grid cards" aria-live="polite">
      ${kpi("Базовый PV",v00,deal?"Долг "+displaySum(deal.outstanding):"Кривая "+curveLabel(day),baseline,0)}
      ${kpi("PV по сценарию",v11,!contract?"Потоки без изменений":"Пересчёт платежей"+(!id?" · "+scope.eligible_count+" из "+scope.valued_count:""),stressed,1)}
      ${kpi("Изменение PV",delta,v00?(delta/v00>0?"+":"")+fmt.format(delta/v00*100)+"% к базе":"Нет базы для %",shock,2)}
      ${kpi("Взаимодействие",locked?null:interaction,locked?"Ставка фиксирована":"Сверх суммы вкладов",joint,3)}
    </div>
    <div class="grid analysis-grid">
      <div class="panel sensitivity">
        <div class="between"><h3>Отклик PV</h3><select aria-label="Фактор отклика" id="response-mode">
          ${option("market","Кривая")}${locked?"":option("contract","Ставка договора")}</select></div>
        <div class="shape-note"><b>${r.shapeTitle}</b> · ${unitLabel()} · сдвиг в б.п.</div>
        ${charts.response}
      </div>
      ${factorBars(factors,delta)}
      ${rankingPanel(r)}
      <div class="panel deviations"><h3>Отклонение от прямой</h3>
        <div class="shape-note">Максимум ${displaySum(charts.peak*scale)} · сдвиг в б.п.</div>
        ${charts.error}
      </div>
      ${paymentPanel(r)}
    </div>
    <details class="panel" id="response-data"><summary>Значения и проверка линейности</summary><p>${esc(shape)}</p>
      ${table(["Сдвиг, б.п.", "Изменение PV"],points.map(([s,v])=>row([cell(shiftLabel(s)),cell(signed(v),"num "+signClass(v))])))}</details>
    ${locked?"":`<details id="matrix" class="panel"><summary>Карта сценариев · ${levels.length*data.levels.length} комбинаций</summary>${matrix(grid,levels,market,contract,v00)}</details>`}
    ${deal?`<details class="panel" id="schedule"><summary>Базовый график платежей · ${esc(id)}</summary>${flowChart(deal.flows)}</details>`:""}
    ${details}
    <div class="actions"><button id="export-scenario">Сценарий · JSON</button></div>`;
  for (const key of opened) if(byId(key)) byId(key).open=true;
  byId("ranking").scrollTop=rankPosition;
  byId("ranking").onclick=e=>{
    const button=e.target.closest("[data-rank]");
    if(!button) return;
    byId("scope").value=button.dataset.rank;
    byId("find-deal").value="";
    filterDeals();
    renderScenario();
    byId("deal-list").querySelector('[aria-pressed=true]')?.scrollIntoView({block:"nearest"});
    byId("selection").scrollIntoView({block:"nearest"});
    byId("ranking").querySelector('[aria-pressed=true]')?.focus({preventScroll:true});
  };
  byId("response-mode").value=responseMode;
  byId("response-mode").onchange=e=>{
    responseMode=e.target.value;
    renderScenario();
    byId("response-mode").focus({preventScroll:true});
  };
}

function unitLabel() {
  return byId("display-unit").value==="1"?"₽":"тыс. ₽";
}
function displaySum(v,withSign=false) {
  if(v==null) return "—";
  if(byId("display-unit").value==="1") return withSign?signed(v):money(v);
  if(Math.abs(v)<5 && Math.abs(v)>=.005) return (v<0?"−":withSign?"+":"")+"<0,01 тыс. ₽";
  return (v>=5 && withSign?"+":"")+fmt.format(Math.abs(v)<.005?0:v/1000)+" тыс. ₽";
}

// Мини-графики показывают чувствительность к кривой при фиксированном договоре.
function kpi(label,amount,note,values,i) {
  const low=Math.min(...values), span=Math.max(...values)-low;
  const xy=values.map((v,j)=>[3+60*j/(values.length-1),span<.005?14:24-20*(v-low)/span]);
  const [cx,cy]=xy[data.levels.indexOf(i===0?0:+byId("market").value)];
  const hint=data.levels.map((m,j)=>shiftLabel(m)+" б.п. · "+money(values[j])).join("\n");
  return `<div class="metric kpi k${i}"><div class="between"><span>${label}</span>
    ${amount==null?"":`<svg viewBox="0 0 66 28" aria-hidden="true"><title>Сдвиг кривой\n${hint}</title>
    ${i<2?`<polygon fill="currentColor" opacity=".10" points="3,27 ${xy.map(p=>p.join(",")).join(" ")} 63,27"/>`:""}
    <polyline stroke="currentColor" fill="none" stroke-width="1.8" points="${xy.map(p=>p.join(",")).join(" ")}"/>
    <circle cx="${cx}" cy="${cy}" r="2.8" fill="currentColor"/></svg>`}</div>
    <strong title="${money(amount)}">${esc(displaySum(amount,i>=2))}</strong><small>${esc(note)}</small></div>`;
}

// Одна комбинация ставок для всех ID. Недоступные комбинации не заменяем нулём.
function rankingPanel({dataset,market,contract,id}) {
  const all=Object.entries(dataset.scopes);
  const rows=all.filter(([,s])=>s.values[market][contract]!=null)
    .map(([key,s])=>[key,s.values[market][contract]-s.values[0][0]])
    .sort((a,b)=>Math.abs(b[1])-Math.abs(a[1]));
  const top=Math.max(.005,Math.abs(rows[0]?.[1]||0));
  return `<div class="panel rank"><h3>Влияние по сделкам</h3>
    <div class="shape-note">По модулю ΔPV · ${rows.length} из ${all.length}</div>
    <div id="ranking">${rows.map(([key,v])=>`<button data-rank="${esc(key)}" aria-pressed="${id===key}" title="${esc(key)} · ${signed(v)}">
      <span>${esc(key)}</span><b>${displaySum(v,true)}</b>
      <i><em style="width:${100*Math.abs(v)/top}%"></em></i></button>`).join("")}</div></div>`;
}

function paymentPanel({day,dataset,id}) {
  const groups=new Map();
  for(const key of id?[id]:Object.keys(dataset.scopes)) {
    for(const f of data.snapshots[day].deals[key].flows) {
      if(f.payment_date<=day) continue;
      const month=f.payment_date.slice(0,7);
      groups.set(month,(groups.get(month)||0)+f.amount);
    }
  }
  const months=[...groups].sort(([a],[b])=>a.localeCompare(b)).slice(0,12);
  const max=Math.max(0,...months.map(m=>m[1])), min=Math.min(0,...months.map(m=>m[1]));
  const y=v=>145-118*(v-min)/(max-min||1);
  const step=384/(months.length||1);
  return `<div class="panel payments"><h3>Базовые платежи</h3>
    <div class="shape-note">По месяцам · ${unitLabel()}${groups.size>12?" · первые 12":""}</div>
    <svg class="plot" viewBox="0 0 400 180" role="img" aria-label="Базовые платежи по месяцам">
      <path d="M8 ${y(0)} H392" stroke="#bbc4d0"/>
      ${months.map(([month,v],i)=>{
        const x=8+step*(i+.5),width=Math.min(34,.64*step);
        return `<rect x="${x-width/2}" y="${Math.min(y(v),y(0))}" width="${width}" height="${Math.abs(y(v)-y(0))}" rx="2" fill="${v<0?"#f5996a":"#55c3bb"}">
          <title>${esc(month)} · ${money(v)}</title></rect>
          ${i%Math.ceil(months.length/5)===0?`<text x="${x}" y="168" text-anchor="middle" font-size="12">${month.slice(5)}.${month.slice(2,4)}</text>`:""}`;
      }).join("")}
    </svg>
    <small>Итого за показанные месяцы · ${displaySum(months.reduce((sum,m)=>sum+m[1],0))}</small></div>`;
}
