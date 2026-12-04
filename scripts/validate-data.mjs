import fs from 'node:fs';
const file=new URL('../data/radar.json',import.meta.url);
const data=JSON.parse(fs.readFileSync(file,'utf8'));
const fail=[];
const req=(obj,fields,ctx)=>fields.forEach(f=>{if(obj[f]===undefined||obj[f]===null||obj[f]==='')fail.push(`${ctx}: missing ${f}`)});
req(data,['meta','signals','themes','watchlist','monthlyReports'],'root');
const signalIds=new Set(),themeIds=new Set();
const validStatuses=new Set(['Candidate','Emerging','Accelerating','Mature','Weakening','Dormant']);
for(const t of data.themes){
  req(t,['id','name','status','score','summary','signalIds'],`theme ${t.id}`);
  if(!validStatuses.has(t.status))fail.push(`theme ${t.id}: invalid status ${t.status}`);
  if(themeIds.has(t.id))fail.push(`duplicate theme ${t.id}`);
  themeIds.add(t.id);
  if(t.score<0||t.score>100)fail.push(`theme ${t.id}: score out of range`);
  if(t.published===false)fail.push(`theme ${t.id}: full-auto mode cannot contain unpublished themes`);
  if(t.autoDiscovered&&t.status==='Candidate')fail.push(`theme ${t.id}: auto-discovered theme must enter at Emerging or above`);
}
for(const s of data.signals){
  req(s,['id','title','publishedAt','organisation','region','sourceType','sourceQuality','confidence','maturity','themeIds','whatChanged','whyMatters','practicalImplication','watchNext','fact','interpretation','source'],`signal ${s.id}`);
  if(signalIds.has(s.id))fail.push(`duplicate signal ${s.id}`);
  signalIds.add(s.id);
  if(!/^https:\/\//.test(s.source?.url||''))fail.push(`signal ${s.id}: source must be https`);
  if(Number.isNaN(Date.parse(s.publishedAt)))fail.push(`signal ${s.id}: invalid date`);
  if(s.published===false)fail.push(`signal ${s.id}: full-auto mode cannot contain unpublished signals`);
  if(s.publicationMode&&s.publicationMode!=='automatic')fail.push(`signal ${s.id}: publication mode must be automatic`);
}
for(const t of data.themes)for(const id of t.signalIds)if(!signalIds.has(id))fail.push(`theme ${t.id}: missing signal ${id}`);
for(const s of data.signals)for(const id of s.themeIds)if(!themeIds.has(id))fail.push(`signal ${s.id}: missing theme ${id}`);
for(const r of data.monthlyReports){
  req(r,['id','month','title','executiveSummary','metrics','keySignalIds'],'report');
  for(const id of r.keySignalIds)if(!signalIds.has(id))fail.push(`report ${r.id}: missing signal ${id}`);
}
if(fail.length){console.error(fail.join('\n'));process.exit(1)}
console.log(`Validated ${data.signals.length} signals, ${data.themes.length} themes and ${data.monthlyReports.length} report(s).`);
