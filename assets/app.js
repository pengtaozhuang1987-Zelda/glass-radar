const state={data:null,days:365,view:'overview',filter:'All',query:'',reportIndex:0};
const $=(s,c=document)=>c.querySelector(s);const $$=(s,c=document)=>[...c.querySelectorAll(s)];
const esc=s=>String(s??'').replace(/[&<>'"]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;',"'":'&#39;','"':'&quot;'}[c]));
const fmtDate=s=>new Intl.DateTimeFormat('en-GB',{day:'2-digit',month:'short',year:'numeric'}).format(new Date(`${s}T12:00:00Z`));
const slug=s=>String(s).toLowerCase().replace(/[^a-z0-9]+/g,'-');
const colors=['#bcff28','#25a77f','#3d73e8','#7659eb','#f36c42','#e4b92d'];
function cutoff(){const d=new Date(`${state.data.meta.asOf}T12:00:00Z`);d.setUTCDate(d.getUTCDate()-state.days);return d}
function inRange(signal){return new Date(`${signal.publishedAt}T12:00:00Z`)>=cutoff()}
function visibleSignals(){return state.data.signals.filter(s=>s.published!==false)}
function rangedSignals(){return visibleSignals().filter(inRange)}
function themeById(id){return state.data.themes.find(t=>t.id===id)}
function signalById(id){return state.data.signals.find(s=>s.id===id)}
function signalCount(t){return t.signalIds.map(signalById).filter(Boolean).filter(inRange).length}
function themeCount(){return state.data.themes.filter(t=>signalCount(t)>0&&t.status!=='Weakening'&&t.status!=='Dormant').length}
function organisations(){return new Set(rangedSignals().map(s=>s.organisation)).size}
function currentPeriod(){return state.days===90?'ROLLING 90 DAYS':state.days===365?'ROLLING 12 MONTHS':'ROLLING 3 YEARS'}
function toast(message){const el=$('#toast');el.textContent=message;el.classList.add('show');clearTimeout(toast.t);toast.t=setTimeout(()=>el.classList.remove('show'),1800)}

async function load(){
  try{const r=await fetch('data/radar.json',{cache:'no-store'});if(!r.ok)throw Error(`${r.status}`);state.data=await r.json();renderAll();bind();}
  catch(err){$('#main').innerHTML=`<div class="empty"><h2>Evidence data could not be loaded</h2><p>Serve this folder with a local web server instead of opening the HTML file directly.</p><code>python -m http.server 8000</code></div>`;console.error(err)}
}
function renderAll(){
  $('#updatedLabel').innerHTML=`<i></i> Updated ${fmtDate(state.data.meta.asOf)}`;
  $('#periodLabel').textContent=currentPeriod();
  renderMetrics();renderOverview();renderSignals();renderTrends();renderWatchlist();renderReport();
}
function renderMetrics(){
  const sig=rangedSignals(),themes=themeCount(),orgs=organisations(),watch=state.data.watchlist.filter(w=>w.priority==='High').length;
  const cards=[
    {label:'Signals tracked',value:sig.length,foot:`<b>Evidence</b> in selected period`,cls:'dark',spark:true},
    {label:'Active themes',value:themes,foot:`${state.data.themes.filter(t=>t.status==='Accelerating').length} accelerating · ${state.data.themes.filter(t=>t.status==='Candidate').length} candidate`},
    {label:'Organisations',value:orgs,foot:'Primary publishers represented'},
    {label:'Priority watch items',value:watch,foot:'Questions moved to high attention',cls:'warm'}
  ];
  $('#metricGrid').innerHTML=cards.map((c,i)=>`<article class="metric-card ${c.cls||''}"><div class="metric-top"><span>${c.label}</span><span>${String(i+1).padStart(2,'0')}</span></div><div><div class="metric-value">${c.value}</div>${c.spark?`<div class="spark"><svg viewBox="0 0 180 30" preserveAspectRatio="none"><path d="M0 25 C25 25,25 21,44 20 S73 8,92 12 S120 17,138 9 S160 11,180 3" fill="none" stroke="#bcff28" stroke-width="2"/></svg></div>`:''}</div><div class="metric-foot">${c.foot}</div></article>`).join('');
}
function renderOverview(){
  const themes=state.data.themes.filter(t=>signalCount(t)>0&&t.status!=='Weakening'&&t.status!=='Dormant').sort((a,b)=>b.score-a.score);
  $('#pulseChart').innerHTML=themes.slice(0,6).map((t,i)=>`<div class="bar-wrap"><div class="bar-value">${t.score}</div><div class="bar" style="height:${t.score}%;background:${colors[i%colors.length]}"></div><div class="bar-label">${esc(t.name)}</div></div>`).join('')||'<p class="empty">No theme evidence in this window.</p>';
  $('#themePreview').innerHTML=themes.slice(0,4).map(t=>`<div class="theme-preview-item" data-theme="${t.id}"><div><h3>${esc(t.name)}</h3><small>${signalCount(t)} signals · ${new Set(t.signalIds.map(signalById).filter(Boolean).filter(inRange).map(s=>s.organisation)).size} organisations</small></div><span class="status ${slug(t.status)}">${esc(t.status)} ↗</span></div>`).join('')||'<p class="empty">Try a wider time window.</p>';
  const sig=rangedSignals().sort((a,b)=>b.publishedAt.localeCompare(a.publishedAt)).slice(0,5);
  $('#latestSignals').innerHTML=sig.map(s=>`<div class="signal-row" data-signal="${s.id}"><time>${fmtDate(s.publishedAt)}</time><h3>${esc(s.title)}</h3><span class="pill">${esc(s.organisation)}</span><span class="confidence">${esc(s.confidence)}</span></div>`).join('')||'<p class="empty">No signals in this period.</p>';
}
function renderSignals(){
  const cats=['All',...new Set(state.data.themes.map(t=>t.category))];
  $('#signalFilters').innerHTML=cats.map(c=>`<button class="filter-btn ${state.filter===c?'active':''}" data-filter="${esc(c)}">${esc(c)}</button>`).join('');
  $$('.lens').forEach(b=>b.classList.toggle('active',b.dataset.lens===state.filter));
  let sig=[...visibleSignals()].sort((a,b)=>b.publishedAt.localeCompare(a.publishedAt));
  if(state.filter!=='All')sig=sig.filter(s=>s.themeIds.some(id=>themeById(id)?.category===state.filter));
  if(state.query){const q=state.query.toLowerCase();sig=sig.filter(s=>[s.title,s.organisation,s.whatChanged,s.whyMatters,s.region].join(' ').toLowerCase().includes(q))}
  $('#signalsGrid').innerHTML=sig.map(s=>`<article class="signal-card" tabindex="0" data-signal="${s.id}"><div class="card-meta"><time>${fmtDate(s.publishedAt)}</time><span>${esc(s.sourceQuality)} source</span></div><h3>${esc(s.title)}</h3><p>${esc(s.whatChanged)}</p><div class="card-foot"><span class="pill">${esc(themeById(s.themeIds[0])?.name||s.candidateTheme||'Candidate signal')}</span><span class="confidence">${esc(s.confidence)} →</span></div></article>`).join('')||'<div class="empty">No signals match this filter.</div>';
}
function renderTrends(){
  $('#trendGrid').innerHTML=[...state.data.themes].sort((a,b)=>b.score-a.score).map((t,i)=>`<article class="trend-card" tabindex="0" data-theme="${t.id}"><div class="trend-card-top"><div><span class="status ${slug(t.status)}">${esc(t.status)}</span><h3>${esc(t.name)}</h3></div><div class="score-ring" style="--score:${t.score};--accent:${colors[i%colors.length]}"><span>${t.score}</span></div></div><p>${esc(t.summary)}</p><div class="trend-card-foot"><span>${t.signalIds.length} linked signals</span><span>${t.previousScore==null?'NEW':`${t.previousScore} → ${t.score}`}</span></div></article>`).join('');
}
function renderWatchlist(){
  $('#watchGrid').innerHTML=state.data.watchlist.map(w=>`<article class="watch-card"><span class="priority">${esc(w.priority)} PRIORITY</span><div><h3>${esc(w.title)}</h3><p>${esc(w.question)}</p></div><span class="pill">${esc(themeById(w.themeId)?.name||'')}</span><time>${fmtDate(w.nextCheck)}</time></article>`).join('');
}
function renderReport(){
  const reports=state.data.monthlyReports||[];
  if(!reports.length){$('#reportContent').innerHTML='<div class="empty">No monthly report generated yet.</div>';return}
  if(state.reportIndex>=reports.length)state.reportIndex=0;
  const r=reports[state.reportIndex];
  const archiveBar=`<div class="report-archive" role="navigation" aria-label="Monthly report archive"><span class="eyebrow">REPORT HISTORY</span><div class="archive-list">${reports.map((item,idx)=>`<button class="archive-pill ${idx===state.reportIndex?'active':''}" data-report-idx="${idx}">${esc(item.month)}${idx===0?' · Latest':' · Archived'}</button>`).join('')}</div></div>`;
  const changesSection=r.importantChanges?.length?`<section class="report-section"><p class="eyebrow">KEY DEVELOPMENTS</p><h2>Important changes during the month</h2><ul class="changes-list">${r.importantChanges.map(c=>`<li>${esc(c)}</li>`).join('')}</ul></section>`:'';
  const lifecycleTags=(r.newlyEmergingThemes?.length||r.weakeningOrDormantThemes?.length)?`<section class="report-section"><p class="eyebrow">THEME LIFECYCLE CHANGES</p><h2>Emerging, weakening and dormant themes</h2><div class="theme-tags">${(r.newlyEmergingThemes||[]).map(t=>`<button class="pill theme-tag" data-theme="${esc(t.id)}">Emerging: ${esc(t.name)}</button>`).join('')}${(r.weakeningOrDormantThemes||[]).map(t=>`<button class="pill theme-tag muted" data-theme="${esc(t.id)}">${esc(t.status)}: ${esc(t.name)}</button>`).join('')}</div></section>`:'';
  const uncertaintySection=r.uncertaintyNote?`<div class="uncertainty-box"><strong>EVIDENCE & UNCERTAINTY NOTE</strong><p>${esc(r.uncertaintyNote)}</p></div>`:'';
  $('#reportContent').innerHTML=`${archiveBar}<article class="report-hero"><div><p class="eyebrow">${esc(r.status)} · ${esc(r.month)}</p><h2>${esc(r.title)}</h2><p>${esc(r.executiveSummary)}</p>${uncertaintySection}</div><div class="report-metrics">${Object.entries(r.metrics).map(([k,v])=>`<div class="report-metric"><b>${v}</b><span>${esc(k.replace(/([A-Z])/g,' $1'))}</span></div>`).join('')}</div></article>${changesSection}<section class="report-section"><p class="eyebrow">TREND MOVEMENT</p><h2>What moved versus previous period</h2>${r.majorShifts.map(m=>`<div class="shift-row" data-theme="${m.themeId}"><b>${esc(themeById(m.themeId)?.name||m.themeId)}</b><span class="movement">${esc(m.movement)}</span><p>${esc(m.note)}</p></div>`).join('')}</section>${lifecycleTags}<section class="report-section"><p class="eyebrow">SELECTED EVIDENCE</p><h2>Decision-relevant signals</h2><div class="signal-list">${r.keySignalIds.map(signalById).filter(Boolean).map(s=>`<div class="signal-row" data-signal="${s.id}"><time>${fmtDate(s.publishedAt)}</time><h3>${esc(s.title)}</h3><span class="pill">${esc(s.organisation)}</span><a class="source-inline" href="${esc(s.source.url)}" target="_blank" rel="noopener noreferrer">Source ↗</a></div>`).join('')||'<p class="empty">No new qualified signals recorded in this completed month.</p>'}</div></section><section class="report-section"><p class="eyebrow">NEXT MONTH</p><h2>What to watch</h2><div class="next-list">${r.nextMonth.map(x=>`<div class="next-item">${esc(x)}</div>`).join('')}</div></section>`;
}
function showView(view){
  state.view=view;$$('.view').forEach(v=>v.classList.toggle('active',v.id===`view-${view}`));$$('.nav-item').forEach(b=>b.classList.toggle('active',b.dataset.view===view));$('#sidebar').classList.remove('open');window.scrollTo({top:0,behavior:'smooth'});history.replaceState(null,'',`#${view}`);
}
function openSignal(id,fromThemeId=null){
  const s=signalById(id);if(!s)return;$('#drawerKind').textContent='SIGNAL EVIDENCE';
  const backTheme=fromThemeId?themeById(fromThemeId):null;
  const backBtn=backTheme?`<button class="back-btn" data-theme="${esc(backTheme.id)}">← Back to theme: ${esc(backTheme.name)}</button>`:'';
  $('#drawerContent').innerHTML=`${backBtn}<p class="eyebrow">${esc(themeById(s.themeIds[0])?.name||s.candidateTheme||'Candidate signal')}</p><h2 class="drawer-title">${esc(s.title)}</h2><div class="drawer-meta"><span class="pill">${fmtDate(s.publishedAt)}</span><span class="pill">${esc(s.organisation)}</span><span class="pill">${esc(s.region)}</span><span class="pill">${esc(s.sourceType)}</span><span class="pill">Quality: ${esc(s.sourceQuality)}</span><span class="pill">${esc(s.maturity)}</span><span class="pill">Confidence: ${esc(s.confidence)}</span></div><section class="drawer-section question"><h3>WHAT CHANGED?</h3><p>${esc(s.whatChanged)}</p></section><section class="drawer-section question"><h3>WHY DOES IT MATTER?</h3><p>${esc(s.whyMatters)}</p></section><section class="drawer-section question"><h3>PRACTICAL IMPLICATION</h3><p>${esc(s.practicalImplication)}</p></section><section class="drawer-section question"><h3>WHAT TO WATCH NEXT?</h3><p>${esc(s.watchNext)}</p></section><section class="drawer-section fact"><h3>FACT · REPORTED BY SOURCE</h3><p>${esc(s.fact)}</p></section><section class="drawer-section interpretation"><h3>AI INTERPRETATION · REVIEW CRITICALLY</h3><p>${esc(s.interpretation)}</p></section><div class="source-card"><small>${esc(s.sourceType)} · ${esc(s.sourceQuality)} source · ${esc(s.region)}</small><h3>${esc(s.source.title)}</h3><a href="${esc(s.source.url)}" target="_blank" rel="noopener noreferrer">Open original source ↗</a></div>`;openDrawer();
}
function openTheme(id){
  const t=themeById(id);if(!t)return;const signals=t.signalIds.map(signalById).filter(Boolean).filter(s=>s.published!==false);$('#drawerKind').textContent='TREND EVIDENCE';
  $('#drawerContent').innerHTML=`<p class="eyebrow">TREND ASSESSMENT · SCORE ${t.score}/100</p><h2 class="drawer-title">${esc(t.name)}</h2><div class="drawer-meta"><span class="pill">${esc(t.status)}</span><span class="pill">${signals.length} signals</span><span class="pill">${new Set(signals.map(s=>s.organisation)).size} organisations</span></div><section class="drawer-section interpretation"><h3>WHY THIS LABEL</h3><p>${esc(t.whyLabel)}</p></section><div class="supporting"><h2>Supporting signals</h2>${signals.map(s=>`<article class="support-item" data-signal="${s.id}" data-from-theme="${esc(t.id)}"><h3>${esc(s.title)}</h3><small>${fmtDate(s.publishedAt)} · ${esc(s.organisation)} · ${esc(s.sourceType)}</small></article>`).join('')}</div>`;openDrawer();
}
function openDrawer(){const d=$('#detailDrawer');d.classList.add('open');d.setAttribute('aria-hidden','false');$('#drawerBackdrop').hidden=false;document.body.style.overflow='hidden';setTimeout(()=>$('#closeDrawer').focus(),100)}
function closeDrawer(){const d=$('#detailDrawer');d.classList.remove('open');d.setAttribute('aria-hidden','true');$('#drawerBackdrop').hidden=true;document.body.style.overflow=''}
function bind(){
  document.addEventListener('click',e=>{
    if(e.target.closest('a[href]'))return;
    const rep=e.target.closest('[data-report-idx]');if(rep){state.reportIndex=Number(rep.dataset.reportIdx);renderReport();return}
    const l=e.target.closest('[data-lens]');if(l){const lens=l.dataset.lens;state.filter=state.filter===lens?'All':lens;showView('signals');renderSignals();return}
    const v=e.target.closest('[data-view]');if(v){showView(v.dataset.view);return}
    const s=e.target.closest('[data-signal]');if(s){openSignal(s.dataset.signal,s.dataset.fromTheme||null);return}
    const t=e.target.closest('[data-theme]');if(t){openTheme(t.dataset.theme);return}
    const f=e.target.closest('[data-filter]');if(f){state.filter=f.dataset.filter;renderSignals();return}
    const r=e.target.closest('[data-days]');if(r){state.days=Number(r.dataset.days);$$('[data-days]').forEach(b=>b.classList.toggle('active',b===r));$('#periodLabel').textContent=currentPeriod();renderMetrics();renderOverview();toast(`Window changed to ${r.textContent}`)}
  });
  document.addEventListener('keydown',e=>{if((e.metaKey||e.ctrlKey)&&e.key.toLowerCase()==='k'){e.preventDefault();$('#globalSearch').focus()}if(e.key==='Escape')closeDrawer();if((e.key==='Enter'||e.key===' ')&&e.target.matches('[data-signal]'))openSignal(e.target.dataset.signal,e.target.dataset.fromTheme||null);if((e.key==='Enter'||e.key===' ')&&e.target.matches('[data-theme]'))openTheme(e.target.dataset.theme)});
  $('#globalSearch').addEventListener('input',e=>{state.query=e.target.value.trim();if(state.query)showView('signals');renderSignals()});
  $('#closeDrawer').addEventListener('click',closeDrawer);$('#drawerBackdrop').addEventListener('click',closeDrawer);
  $('#mobileMenu').addEventListener('click',()=>$('#sidebar').classList.toggle('open'));
  const dialog=$('#methodologyDialog');$('#methodologyBtn').addEventListener('click',()=>dialog.showModal());$('.dialog-close',dialog).addEventListener('click',()=>dialog.close());
  const hash=location.hash.replace('#','');if(['overview','signals','trends','watchlist','reports'].includes(hash))showView(hash);
}
load();
