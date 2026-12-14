// Графики используют те же значения, что и таблицы и экспорт.
const colors = ["#168bd4", "#ea8544", "#13a89c"];
const numberLabel = new Intl.NumberFormat("ru-RU", {maximumFractionDigits: 4});
const shortDate = day => day.slice(8) + "." + day.slice(5,7);
const compact = n => Math.abs(n)>=1e6 ? fmt.format(n/1e6)+" млн" :
  Math.abs(n)>=1000 ? fmt.format(n/1000)+" тыс." : fmt.format(n);

function plot(series, xLabel, unit, marks=[], ticks=null, yLabel=compact) {
  const values = series.flatMap(s=>s.points);
  if (!values.length) return "";
  const bounds = i => [Math.min(...values.map(p=>p[i])), Math.max(...values.map(p=>p[i]))];
  const [lo, hi] = bounds(0), [min, max] = bounds(1);
  const pad = (max-min || Math.abs(max) || 1)*.09;
  const x = t=>95 + 465*(t-lo)/(hi-lo||1);
  const y = v=>201 - 180*(v-min+pad)/(max-min+2*pad);
  const scale = Array.from({length:5}, (_,i)=>i/4);
  const axes = scale.map(k=>{
    const v = min-pad + k*(max-min+2*pad);
    return `<path d="M95 ${y(v)} H560" stroke="#dce6eb"/>
      <text x="86" y="${y(v)+4}" text-anchor="end">${esc(yLabel(v))}</text>`;
  }).join("") + (ticks || scale.map(k=>lo+k*(hi-lo))).map(t=>
    `<text x="${x(t)}" y="227" text-anchor="middle">${esc(xLabel(t))}</text>`).join("");
  const curves = series.map(({points,name,dashed},i)=>{
    const color = colors[i];
    return `<polyline points="${points.map(([t,v])=>x(t)+","+y(v)).join(" ")}" fill="none"
      stroke="${color}" stroke-width="2.8" stroke-linejoin="round" ${dashed?'stroke-dasharray="6 5"':""}/>`+
      points.map(([t,v,label])=>`<circle cx="${x(t)}" cy="${y(v)}" r="3.6" fill="${color}" stroke="white">
        <title>${esc(name)} · ${esc(label ?? xLabel(t))} · ${numberLabel.format(v)} ${esc(unit)}</title></circle>`).join("");
  }).join("");
  const guides = marks.map(([t,name],i)=>`<line x1="${x(t)}" x2="${x(t)}" y1="18" y2="201" stroke="${colors[i]}" stroke-dasharray="3 4"/>
    <text x="${x(t)}" y="${i===1 && Math.abs(x(t)-x(marks[0][0]))<16 ? 31 : 14}" text-anchor="middle" fill="${colors[i]}" font-weight="700">${esc(name)}</text>`).join("");
  return `<div class="legend">${series.map((s,i)=>`<span style="color:${colors[i]}">● ${esc(s.name)}</span>`).join("")}</div>
    <svg viewBox="0 0 599 242" class="plot" role="img" aria-label="${esc(series.map(s=>s.name).join(", ")+", "+unit)}">${axes}${guides}${curves}</svg>`;
}

function pathCharts(c) {
  if(!data.manifest.curve_history) return "";
  const at = day=>Date.parse(day)/86400000;
  const timeline = data.dates.map(day=>[at(day), data.scenarios[day].portfolio?.values[0][0] ?? 0,day]);
  const nodes = [c.date_a,c.date_b].map((day,i)=>{
    const curve = data.snapshots[day].curve;
    return {name:(i?"B · ":"A · ")+shortDate(day)+" · ID "+curve.curve_id,
      points:curve.tenors.map((term,j)=>[Math.log10(term),curve.rates[j]*100,numberLabel.format(term)+" г."])};
  });
  const a = data.snapshots[c.date_a].curve, b=data.snapshots[c.date_b].curve;
  const moves = a.rates.map((r,i)=>(b.rates[i]-r)*10000);
  const largest = moves.reduce((best,v,i)=>Math.abs(v)>Math.abs(moves[best])?i:best,0);
  return `<div class="grid split"><div class="panel"><h2>Стоимость портфеля, ₽</h2>
    ${plot([{name:"PV на каждую дату",points:timeline}],v=>shortDate(new Date(Math.round(v)*86400000).toISOString().slice(0,10)),"₽",
      [[at(c.date_a),"A"],[at(c.date_b),"B"]], [0,.25,.5,.75,1].map(f=>timeline[Math.round(f*(timeline.length-1))][0]).filter((v,i,a)=>a.indexOf(v)===i))}
    <small>Учитываются выдачи и погашения. Выберите точку, чтобы изменить дату B.</small>
    </div><div class="panel"><h2>Кривые доходности, % годовых</h2>
    ${plot(nodes,v=>numberLabel.format(10**v)+" г.","%",[],[.003,.04,.5,5,25].filter(t=>t>=a.tenors[0]&&t<=a.tenors.at(-1)).map(t=>Math.log10(t)))}
    <small>Срок в годах по логарифмической шкале. ${Math.abs(moves[largest])<1e-8?"Ставки совпадают.":"Максимальный сдвиг по модулю на сроке "+numberLabel.format(a.tenors[largest])+" г. составляет "+fmt.format(moves[largest])+" б.п."}</small>
    </div></div><details class="panel"><summary>Узлы кривых и сдвиги · ${a.tenors.length} сроков</summary>
    ${table(["Срок, годы","A, %","B, %","Сдвиг, б.п."],moves.map((v,i)=>row([cell(numberLabel.format(a.tenors[i]),"num"),
      cell(numberLabel.format(a.rates[i]*100),"num"),cell(numberLabel.format(b.rates[i]*100),"num"),cell(numberLabel.format(v),"num")])),true)}</details>`;
}

function describeChange(c) {
  if(c.delta==null) return c.explanation;
  const main=c.ranking.filter(r=>Math.abs(r.amount)>=.005);
  if(!main.length) return "Вклады меньше копейки. Остаток "+signed(c.components.residual)+".";
  const first=main[0];
  const rest=main.filter(v=>v.amount*first.amount<0);
  const counter=rest.length ? " В обратную сторону повлияли "+rest.map(r=>data.components[r.factor].toLowerCase()+" ("+signed(r.amount)+")").join(", ")+".":"";
  return "За выбранный период PV "+(Math.abs(c.delta)<.005?"не изменился в пределах копейки":
    (c.delta<0?"снизился":"вырос")+" на "+money(Math.abs(c.delta)))+". Самый большой по модулю вклад — «"+
    data.components[first.factor]+"» ("+signed(first.amount)+")."+counter+" Остаток "+signed(c.components.residual)+".";
}

function matrix(grid, levels, market, contract, base) {
  if(levels.length<2) return "";
  const diff=(m,k)=>grid[m][k]-base;
  const span=Math.max(.01,...data.levels.flatMap(m=>levels.map(k=>Math.abs(diff(m,k)))));
  return `<div class="panel"><h2>Карта сценариев · изменение PV, ₽</h2>
    <p class="muted">По строкам меняется кривая, по столбцам — ставка договора. Нажмите на ячейку, чтобы применить оба сдвига.</p>
    ${table(["Кривая ↓ / Договор →", ...levels.map(k=>shiftLabel(k)+" б.п.")], data.levels.map(m=>row([
      cell(shiftLabel(m)+" б.п."), ...levels.map(k=>{
        const v=diff(m,k);
        return {css:"heat",html:`<button data-m="${m}" data-k="${k}" aria-pressed="${m===market&&k===contract}"
          aria-label="Кривая ${m}, договор ${k}, изменение ${signed(v)}"
          style="background:rgba(${v<0?"206,86,62":"12,157,129"},${.035+.31*Math.abs(v)/span})">${signed(v)}</button>`};
      })])))}</div>`;
}

function responseCharts(points, active) {
  const [x0,y0]=points[0], [xn,yn]=points.at(-1);
  const straight=points.map(([x])=>[x,y0+(yn-y0)*(x-x0)/(xn-x0||1)]);
  const error=points.map(([x,v],i)=>[x,v-straight[i][1]]);
  const ticks=points.map(p=>p[0]);
  // Одна шкала на ось. Для малых отклонений оставляем значащие цифры.
  function axis(rows) {
    const peak=Math.max(...rows.map(p=>Math.abs(p[1])));
    const format=new Intl.NumberFormat("ru-RU",{maximumSignificantDigits:4});
    return v=>peak<1e-10 ? fmt.format(v) : format.format(v);
  }
  return {
    response: plot([{name:"Отклик",points},{name:"Прямая",points:straight,dashed:true}],shiftLabel,unitLabel(),[[active,""]],ticks,axis(points)),
    error: plot([{name:"Отклонение",points:error}],shiftLabel,unitLabel(),[[active,""]],ticks,axis(error)),
    peak: Math.max(...error.map(p=>Math.abs(p[1])))
  };
}

function bucketBars(c) {
  if(!c.node_effects) return "";
  const terms=data.snapshots[c.date_a].curve.tenors;
  const items=c.node_effects.map((v,i)=>[terms[i],v]).sort((a,b)=>Math.abs(b[1])-Math.abs(a[1]));
  const max=Math.max(.01,Math.abs(items[0][1]));
  const bars=items.map(([t,v])=>`<div class="bar-row"><span>${numberLabel.format(t)} г.</span>
    <div class="track"><b class="${signClass(v)}" style="${v<0?"right":"left"}:50%;width:${50*Math.abs(v)/max}%"></b></div>
    <strong class="${signClass(v)}">${signed(v)}</strong></div>`);
  return `<div class="panel"><h2>Какие сроки изменили PV</h2>
    <p>Общий вклад кривой <strong>${signed(c.components.curve)}</strong>. Каждый платёж распределён между соседними узлами с весами интерполяции DF.</p>
    ${bars.slice(0,4).join("")}${bars.length>4?`<details><summary>Остальные сроки</summary>${bars.slice(4).join("")}</details>`:""}
    <small>Эти суммы уже учтены в строке «Обновление кривой».</small></div>`;
}

function answerPanel(c) {
  const assistant=document.querySelector('meta[name="local-assistant"]');
  const local=!!assistant;
  const facts=[];
  const add=(id,text,source)=>facts.push({id,text,source});
  add("summary",describeChange(c),"comparison · "+c.date_a+" → "+c.date_b);
  const descriptions={
    payments:"Выплаты, срок которых прошёл, выбывают из будущего графика",
    time:"У оставшихся платежей стал короче срок дисконтирования при прежней кривой",
    curve:"Здесь меняются только коэффициенты дисконтирования оставшихся платежей",
    new:"Вклад сделок, появившихся в составе выбранного портфеля",
    exited:"Вклад выбывших сделок в выбранном направлении сравнения",
    flows:"Здесь сравниваются будущие суммы и даты платежей при одной кривой"
  };
  if(c.delta!=null) for(const [key,desc] of Object.entries(descriptions)){
    add(key,desc+". Вклад в изменение PV составляет "+signed(c.components[key])+".","comparison.components."+key);
  }
  const main=c.deals.find(r=>r.contribution!=null);
  if(main) add("deal","Наибольшее изменение по модулю у сделки "+main.deal_id+" ("+signed(main.contribution)+").","comparison.deals · "+main.deal_id);
  const h=data.history, top=h.importance?.find(r=>r.mean>0);
  add("history",top?"На проверочных датах сильнее всего выросла средняя абсолютная ошибка после перестановки признака «"+
    data.features[top.feature]+"» (+"+money(top.mean)+"). Это связь в модели, причинность не установлена.":
    h.reason || "Положительный рост ошибки не выявлен.","history.importance");
  add("balance",`PV: ${money(c.pv_a)} → ${money(c.pv_b)}. Изменение ${signed(c.delta)}. Остаток ${signed(c.components.residual)}. ${c.complete?"Полное покрытие":"Только оценённая часть"}.`,"comparison · "+c.date_a+" → "+c.date_b);
  if(assistant?.dataset.explain){
    compareAssistant(c,facts);
    return;
  }
  const {day,scope,id}=selectedScenario();
  if(scope){
    const m=+byId("market").value,k=+byId("contract").value,g=scope.values;
    const a=g[m][0]-g[0][0],b=g[0][k]-g[0][0],d=g[m][k]-g[0][0];
    add("scenario",day+" · "+(id||"весь портфель")+". При сдвигах кривой и договора на "+m+" и "+k+
        " б.п. изменение составляет "+signed(d)+". По отдельности эффекты равны "+signed(a)+" и "+signed(b)+
        ". Взаимодействие "+signed(d-a-b)+" уже входит в итог.","scenarios · "+day+" · "+(id||"portfolio"));
    const left=g[-100][k]-g[0][k],right=g[100][k]-g[0][k];
    add("shape",(id||"Весь портфель")+". При фиксированном сдвиге договора "+k+" б.п. изменения PV для −100 и +100 б.п. по кривой составили "+
      signed(left)+" и "+signed(right)+". "+(Math.abs(left+right)>.01?"Отклик нелинейный. Отклонение от симметрии "+signed(left+right)+".":
      "На этих двух шагах асимметрия в пределах копейки."),"scenarios · "+day+" · "+(id||"portfolio"));
  }

  const panel=byId("answers");
  const prompts=[["summary","Почему изменился PV?"],["curve","Как повлияла кривая?"],["deal","Какая сделка главная?"],["shape","Есть ли нелинейность?"],["scenario","Как связаны сдвиги?"],["history","Что важно на истории?"]];
  panel.innerHTML=`<summary>Разобрать результат · ${local?esc(assistant.dataset.label||"локальная модель"):"готовые объяснения"}</summary>
    <div class="actions">${prompts.filter(([key])=>facts.some(f=>f.id===key)).map(([key,title])=>
      `<button data-question="${key}">${title}</button>`).join("")}</div>
    ${local?'<form class="actions"><input aria-label="Вопрос" placeholder="Задайте вопрос о расчёте" maxlength="500" required><button>Спросить</button></form>':""}
    <div aria-live="polite" class="answer"></div>`;
  const result=panel.querySelector(".answer");
  function show(keys){
    const chosen=keys.map(key=>facts.find(f=>f.id===key)).filter(Boolean);
    result.innerHTML=chosen.map(f=>`<p>${esc(f.text)} <small>[${esc(f.source)}]</small></p>`).join("")||
      "В расчёте недостаточно данных для такого ответа.";
    if(!c.complete) result.innerHTML+=warn("Сравнение охватывает только оценённую часть.");
  }
  panel.querySelectorAll("[data-question]").forEach(el=>el.onclick=()=>show([el.dataset.question]));
  let pending=false;
  if(local) panel.querySelector("form").onsubmit=async event=>{
    event.preventDefault();
    if(pending) return;
    pending=true;
    const form=event.currentTarget,button=form.querySelector("button");
    button.disabled=true;
    result.textContent="Выбираю подтверждённые факты…";
    try{
      const response=await fetch("/ask",{method:"POST",headers:{"Content-Type":"application/json"},
        body:JSON.stringify({question:panel.querySelector("input").value,facts}),signal:AbortSignal.timeout(55000)});
      if(!response.ok) throw Error();
      const ids=await response.json();
      if(!Array.isArray(ids)||ids.some(id=>!facts.some(f=>f.id===id))) throw Error();
      show(ids);
    }catch{show(["summary"]);result.prepend("Модель недоступна или её ответ отклонён. Показан расчёт. ");}
    finally{pending=false;button.disabled=false;}
  };
}

// Вопросы и ответы остаются в памяти вкладки до смены контекста.
const conversations=new Map();
const canExplain=()=>!!document.querySelector('meta[data-explain="true"]');
const fact=(id,text,source)=>({id,text,source});
function metadata(){
  const m=data.manifest;
  return [
    fact("sample",`Тип данных: ${m.dataset_kind||m.source}. Валюта ${m.currency}.`,"manifest"),
    fact("pv","PV — текущая стоимость будущих платежей. Это не оценка экономического капитала. Прошедшие платежи в будущий график не входят.","Методика · manifest.convention"),
    fact("discount","При неизменных положительных будущих поступлениях рост рыночной ставки снижает коэффициент дисконтирования и PV. Чем длиннее срок, тем больше относительная чувствительность отдельного платежа к параллельному сдвигу. 100 б.п. = 1 процентный пункт.","Методика · дисконтирование, "+(m.convention?.compounding||"по условиям расчёта"))
  ];
}
function terms(day,id){
  const d=data.snapshots[day].deals[id];
  if(!d) return [];
  const ref=`snapshots.${day}.deals.${id}`;
  const rows=[fact("terms_"+day,`${day} · ${id}. Долг ${money(d.outstanding)}, ставка ${fmt.format(d.annual_rate*100)}%, погашение ${d.maturity}, ${paymentTypes[d.payment_type]||d.payment_type}.`,ref)];
  const totals=new Map();
  for(const f of d.flows) totals.set(f.flow_type,(totals.get(f.flow_type)||0)+f.amount);
  if(totals.size) rows.push(fact("flows_"+day,`${id} · будущие суммы без дисконтирования на ${day}. `+[...totals].map(([k,v])=>(flows[k]||k)+" "+money(v)).join(", "),ref+".flows"));
  return rows;
}
function scenarioAssistant(r){
  if(!canExplain()) return;
  const {day,id,market,contract,v00,v10,v01,v11,marketEffect,contractEffect,interaction,points}=r;
  const ref=`scenarios.${day}.${id||"portfolio"}`;
  const label=`${id||"Весь портфель"} · ${day} · кривая ${market} б.п. · договор ${contract} б.п.`;
  const facts=[
    fact("scenario",`${label}. Базовый PV ${money(v00)}, итог ${money(v11)}, изменение ${signed(v11-v00)}. ${r.scenarioNote}`,ref),
    fact("curve",`Только сдвиг кривой: PV ${money(v10)}, вклад ${signed(marketEffect)}. Платежи фиксированы.`,ref+".market_effect"),
    fact("scope",r.coverage+" "+(r.dataset.coverage_complete?"":"Покрытие неполное."),ref+".coverage"),
    fact("shape",`${responseMode==="contract"?"Ставка договора":"Рыночная кривая"} при фиксации другого фактора на выбранном уровне. ${r.shape} Сдвиг (б.п.) и изменение PV относительно нулевого сдвига этого фактора: `+points.map(([x,y])=>x+" → "+signed(y)).join(", "),ref+".response_points")
  ];
  if(r.levels.length>1) facts.push(
    fact("contract",`Только изменение ставки договора: PV ${money(v01)}, вклад ${signed(contractEffect)}. ${r.replayNote}`,ref+".contract_effect"),
    fact("interaction",`Совместный эффект сверх суммы отдельных: ${signed(interaction)}. Это разница между эффектом изменения ставки договора при сдвинутой и исходной кривой. Уже включён в итог. Остаток ${signed(v11-v00-marketEffect-contractEffect-interaction)}.`,ref+".interaction"));
  if(id) facts.push(...terms(day,id));
  askBox("scenario-ask",label,facts,["Почему так изменился PV?","Как читать график?",...(r.levels.length>1?["Как связаны сдвиги?"]:[])]);
}
function compareAssistant(c,base){
  const rows=c.deals;
  const d=rows.find(x=>x.deal_id===selectedDeal);
  const title=`${c.date_a} → ${c.date_b} · ${d?d.deal_id:"Весь портфель"}`;
  const facts=base.filter(f=>f.id!=="history").map(f=>({...f,text:"Портфель. "+f.text}));
  facts.push(fact("order","Порядок замены: состав, прошедшие платежи, ход времени, кривая, изменение будущего графика. Вклады зависят от порядка.","comparison.attribution_order"));
  const choices=`<select aria-label="Детализация ответа"><option value="">Весь портфель</option>${rows.map(x=>`<option value="${esc(x.deal_id)}" ${x===d?"selected":""}>Сделка ${esc(x.deal_id)}</option>`).join("")}</select>`;
  if(d){
    const ref="comparison.deals."+d.deal_id;
    facts.push(fact("selected",`Сделка ${d.deal_id} · ${statuses[d.status]}. PV ${money(d.pv_a)} → ${money(d.pv_b)}. Вклад ${signed(d.contribution)}. ${d.reason||""}`,ref));
    for(const [k,v] of Object.entries(d.factors)) facts.push(fact("detail_"+k,`${d.deal_id} · ${data.components[k]} ${signed(v)}`,ref+".factors."+k));
    for(const day of new Set([c.date_a,c.date_b])) facts.push(...terms(day,d.deal_id));
    const s=d.schedule_comparison;
    if(s) facts.push(fact("schedule",`${d.deal_id} · по графику с ${s.from} до ${s.to} прошли платежи. Тело ${money(s.passed.principal)}, проценты ${money(s.passed.interest)}, досрочно ${money(s.passed.prepayment)}. Изменённых пар дата/тип в оставшемся графике: ${s.changed_keys}, максимальная разница ${money(s.max_amount_difference)}. Прошедший срок не подтверждает фактическую оплату.`,ref+".schedule_comparison"));
  }
  askBox("answers",title,facts,[d?"Объясни вклад выбранной сделки":"Почему изменился PV?",d?"Изменился ли график?":"Какая сделка главная?","Как повлияла кривая?"],choices);
  byId("answers").querySelector("select").onchange=e=>{
    selectedDeal=e.target.value||null;
    renderDeal(c,false);
    answerPanel(c);
  };
}
function historyAssistant(c,period){
  if(!canExplain()) return;
  const h=data.history;
  const title=period?c.date_a+" → "+c.date_b:"История · "+data.dates[0]+" → "+data.dates.at(-1);
  const facts=period?[fact("summary",describeChange(c)+" Остаток "+signed(c.components.residual)+(c.complete?".":". Покрытие неполное."),"comparison"),
    ...c.ranking.map((r,i)=>fact("rank"+i,data.components[r.factor]+" "+signed(r.amount),"comparison.components."+r.factor))]:
    [fact("method",h.reason||"Важность — средний рост абсолютной ошибки при перестановке признака на проверочных переходах. Не вклад в PV и не доказательство причинности.","history.importance"),
    ...(h.importance||[]).slice(0,15).map((r,i)=>fact("rank"+i,(data.features[r.feature]||r.feature)+" "+signed(r.mean),"history.importance."+r.feature)),
    ...["nonlinear","interactions"].flatMap(k=>(h[k]||[]).slice(0,6).map((r,i)=>fact(k+i,[r.feature,r.feature_a,r.feature_b].filter(Boolean).map(n=>data.features[n]||n).join(" × ")+" · "+r.status,"history."+k+"."+i)))];
  askBox("history-ask",title,facts,[period?"Что сильнее всего повлияло на PV?":"Как понимать важность факторов?"]);
}

function askBox(key,label,items,prompts,choices=""){
  const panel=byId(key);
  const facts=[fact("context",label,"Выбор в дашборде"),...items,...metadata()];
  const signature=JSON.stringify([label,facts,choices]);
  const prev=conversations.get(key);
  if(prev?.signature===signature && prev.panel===panel) return;
  prev?.controller?.abort();
  const chat={signature,panel,turns:prev?.signature===signature?prev.turns:[]};
  conversations.set(key,chat);
  panel.classList.add("ask-box");
  panel.hidden=false;
  panel.open=prev?.panel.open||panel.open;
  panel.innerHTML=`<summary>Разобрать результат · LLM МАИ</summary>
    <div class="between"><b>${esc(label)}</b>${choices}</div>
    <div class="actions">${prompts.map(q=>`<button type="button" data-prompt>${esc(q)}</button>`).join("")}</div>
    <div class="discussion" aria-live="polite"></div>
    <form><input aria-label="Вопрос" placeholder="Задайте вопрос или уточните ответ" maxlength="500" required>
    <button>Спросить</button><button type="button" data-clear>Очистить</button></form>
    <small>«Спросить» передаёт в API МАИ вопрос, до трёх прошлых вопросов и факты расчёта, включая ID и суммы. При смене расчёта диалог сбрасывается.</small>
    <details><summary>Данные для ответа</summary>${facts.map(f=>`<p>${esc(f.text)}<small>${esc(f.source)}</small></p>`).join("")}</details>`;
  const form=panel.querySelector("form"),input=form.querySelector("input"),send=form.querySelector("button");
  const discussion=panel.querySelector(".discussion");
  const lookup=new Map(facts.map(f=>[f.id,f]));
  const draw=()=>discussion.innerHTML=chat.turns.map(t=>
    `<article><b>${esc(t.question)}</b>${t.note?`<p>${esc(t.note)}</p>`:""}${t.blocks.map(b=>
      `<p>${esc(b.text)}</p>${[...new Set(b.refs)].map(k=>{
        const f=lookup.get(k);
        return `<small>${esc(f.text)} · [${esc(f.source)}]</small>`;
      }).join("")}`).join("")}</article>`).join("");
  draw();
  panel.querySelectorAll("[data-prompt]").forEach(b=>b.onclick=()=>{
    input.value=b.textContent;
    input.focus();
  });
  form.querySelector("[data-clear]").onclick=()=>{
    chat.controller?.abort();
    chat.controller=null;
    chat.turns=[];
    send.disabled=false;
    input.value="";
    draw();
  };
  form.onsubmit=async event=>{
    event.preventDefault();
    const question=input.value.trim();
    if(chat.controller||!question) return;
    const controller=chat.controller=new AbortController();
    const timer=setTimeout(()=>controller.abort(),100000);
    const history=chat.turns.filter(t=>t.blocks.length&&!t.failed).slice(-3).map(t=>t.question);
    const turn={question,blocks:[],note:"Готовлю объяснение и проверяю источники…"};
    chat.turns=[...chat.turns.slice(-4),turn];
    input.value="";
    send.disabled=true;
    draw();
    try{
      const response=await fetch("/ask",{method:"POST",headers:{"Content-Type":"application/json"},
        body:JSON.stringify({mode:"explain",question,facts,history}),signal:controller.signal});
      if(!response.ok) throw Error();
      const {blocks}=await response.json();
      if(!Array.isArray(blocks)||blocks.some(b=>!b.refs?.length||b.refs.some(k=>!lookup.has(k)))) throw Error();
      turn.blocks=blocks;
      turn.note=blocks.length?"":"В переданных фактах нет подтверждённого ответа. "+(choices?"Выберите нужную сделку в списке или уточните период.":"Уточните вопрос по выбранным факторам.");
    }catch{
      turn.note="Модель недоступна или проверка ответа не пройдена. Ниже данные дашборда.";
      turn.blocks=[{text:"",refs:[lookup.has("selected")?"selected":items[0].id]}];
      turn.failed=true;
    }finally{
      clearTimeout(timer);
      if(chat.controller===controller){
        chat.controller=null;
        send.disabled=false;
        draw();
      }
    }
  };
}
