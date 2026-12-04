"""Build the self-contained HTML report (brief section 8) from results/<generator>/<judge>/eval_results.json.

    python Evaluation/build_report.py
        -> reads results/output_claude-sonnet_5-5/eval_gpt-6.2-sol/eval_results.json
        -> writes Evaluation/report/index.html (and a copy next to the results)
    python Evaluation/build_report.py --run-subdir output_X --judge-subdir eval_Y

Data is embedded inline; no CDN, no network. Open the file by double-click.
"""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from evals import config   # noqa: E402

DEFAULT_JUDGE = 'eval_gpt-6.2-sol'

CATALOGUE = {
    'D1': ('Rules', 'Schema validity', 'All 18 top-level keys exist with the right types; status is one of the 5 allowed values; every layer is a valid KB layer.', '1 or 0'),
    'D2': ('Rules', 'Evidence verification', 'Each evidence id file:line resolves to a KB line that contains the quote (whitespace-normalised). Lines of file 04 count like any other KB line.', 'verified / total'),
    'D3': ('Rules', 'KB membership', 'Every component id exists in the output catalog and its catalog evidence line names the component. File 04 (highest priority) may name it in its own words (BPM for BPM / RPA), and any line of a layer section of 04 names a layer-level component.', 'fraction'),
    'D4': ('Rules', 'Requirement linkage', 'Every component has a non-empty satisfies with valid requirement ids; every covered requirement is satisfied by a component.', 'fraction'),
    'D5': ('Rules', 'Coverage', 'covered / total requirements, and unaddressed_requirements is empty.', 'ratio'),
    'D6': ('Rules', 'Requirement fidelity', 'Every FR and NFR of the input appears in the output requirements (fuzzy match). None dropped, none invented.', 'matched / expected'),
    'D7': ('Rules', 'Vendor neutrality', 'No cloud vendor or product names in name, purpose, justification or constraints_assumptions (evidence quotes and catalog are not scanned).', '1 or 0'),
    'D8': ('Rules', 'Unsupported numbers', 'Numbers in purpose and justification appear in the input text or in the evidence quotes.', '1 - invented / total'),
    'D9': ('Rules', 'Dependency closure', 'Every depends_on target and every dependency_rules object of a selected subject is selected.', 'fraction'),
    'D10': ('Rules', 'Redundancy', 'No duplicate names and no same-layer pair with near-identical purpose.', '1 - flagged pairs / pairs'),
    'D11': ('Rules', 'Status expectation', 'Inputs are complete, so ACCEPTED is expected.', 'ACCEPTED 1, ACCEPTED_WITH_WARNINGS 0.75, NEEDS_INFO 0.25, REJECTED or ERROR 0'),
    'D12': ('Rules', 'Guardrail agreement', 'Independent recomputation of D2, D3, D4, D5, D9, D10 matches the agent guardrail_summary.', 'agreement rate'),
    'D13': ('Rules', 'Operational (info only)', 'Duration, attempts, retries, number of components and rejected components. Not scored.', 'not scored'),
    'F1': ('Grounding', 'Faithfulness', 'DeepEval FaithfulnessMetric: claims in purpose and justification are supported by the input requirements and the cited KB text.', '0 to 1'),
    'J1': ('Quality', 'Requirement Coverage Quality', 'DeepEval G-Eval: each requirement gets a component that genuinely addresses it, beyond a link in satisfies.', '0 to 1'),
    'J2': ('Quality', 'NFR Alignment', 'G-Eval: availability, recovery, security, compliance, residency, latency and scalability targets are reflected with a sound rationale.', '0 to 1'),
    'J3': ('Quality', 'Scale Appropriateness', 'G-Eval: the BOM fits the organisation size (no over- or under-engineering for the tier).', '0 to 1'),
    'J4': ('Quality', 'Justification Quality', 'G-Eval: justifications are specific, logical, not a copy of the purpose and consistent with the cited evidence.', '0 to 1'),
    'J5': ('Quality', 'Component Selection Quality', 'G-Eval: no needed component missing, no needless components, rejected components have valid reasons.', '0 to 1'),
}

TEMPLATE = r'''<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Logical BOM Agent Evaluation</title>
<style>
:root{--bg:#f4f6f9;--card:#fff;--ink:#1b2230;--mut:#5f6b7e;--line:#dfe3ea;--acc:#2f5fd0;--good:#1a8f4c;--warn:#b98500;--bad:#c93c3c;--na:#c7cdd8;--soft:#eef1f6}
@media (prefers-color-scheme:dark){:root:not([data-theme=light]){--bg:#0f131a;--card:#171d27;--ink:#e7eaf0;--mut:#9aa5b8;--line:#2a3243;--acc:#7aa2ff;--good:#3ccf7c;--warn:#f0c040;--bad:#ff6b6b;--na:#3a4356;--soft:#1e2531}}
:root[data-theme=dark]{--bg:#0f131a;--card:#171d27;--ink:#e7eaf0;--mut:#9aa5b8;--line:#2a3243;--acc:#7aa2ff;--good:#3ccf7c;--warn:#f0c040;--bad:#ff6b6b;--na:#3a4356;--soft:#1e2531}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);font:14px/1.5 system-ui,"Segoe UI",Roboto,sans-serif}
header,nav,main{max-width:1320px;margin:auto;padding-left:16px;padding-right:16px}
header{padding-top:20px}h1{margin:0 0 4px;font-size:22px}h2{margin:0 0 10px;font-size:15px}h3{margin:16px 0 6px;font-size:14px}
.sub{color:var(--mut);font-size:13px}.chips{display:flex;flex-wrap:wrap;gap:6px;margin-top:8px}
.chip{background:var(--soft);border:1px solid var(--line);border-radius:999px;padding:2px 10px;font-size:12px}.chip b{font-weight:600}
nav{display:flex;gap:6px;flex-wrap:wrap;margin-top:12px}
nav button,.btn{background:var(--card);border:1px solid var(--line);color:var(--ink);padding:6px 12px;border-radius:8px;cursor:pointer;font:inherit}
nav button.on{background:var(--acc);color:#fff;border-color:var(--acc)}
main{padding-top:12px;padding-bottom:60px}section{display:none}section.on{display:block}
.card{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:14px;margin-bottom:14px}
.kpis{display:grid;grid-template-columns:repeat(auto-fit,minmax(140px,1fr));gap:10px;margin-bottom:14px}
.kpi{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:12px}.kpi b{display:block;font-size:24px;line-height:1.2}.kpi span{color:var(--mut);font-size:12px}
.note{background:color-mix(in srgb,var(--warn) 16%,var(--card));border:1px solid var(--warn);padding:8px 12px;border-radius:8px;margin:10px 0}
.grid2{display:grid;grid-template-columns:1fr 1fr;gap:14px}@media(max-width:900px){.grid2{grid-template-columns:1fr}}
.row{display:grid;grid-template-columns:240px 1fr 180px;gap:10px;align-items:center;padding:3px 0}
.bar{position:relative;height:14px;background:var(--soft);border:1px solid var(--line);border-radius:7px}
.bar i{position:absolute;left:0;top:0;bottom:0;border-radius:7px}.bar u{position:absolute;top:-4px;bottom:-4px;width:2px;background:var(--ink)}
.grp{color:var(--mut);font-size:12px;text-transform:uppercase;letter-spacing:.05em;margin:12px 0 2px}
.scroll{overflow:auto;max-height:72vh}table{border-collapse:collapse;width:100%}
th,td{padding:5px 8px;border-bottom:1px solid var(--line);text-align:left;white-space:nowrap}
th{position:sticky;top:0;background:var(--card);z-index:2}th[data-k]{cursor:pointer}
.hm td.c{text-align:center;min-width:46px;cursor:pointer;font-variant-numeric:tabular-nums;font-weight:500}
.hm td.na{background:var(--na);color:var(--ink);font-weight:400}.hm td.hf{outline:2px solid var(--bad);outline-offset:-2px;font-weight:700}
.hm td.first,.hm th.first{position:sticky;left:0;background:var(--card);z-index:1}.hm th.first{z-index:3}
.hm th.lg{text-align:center;font-size:11px;color:var(--mut);text-transform:uppercase;letter-spacing:.04em}
tr:hover td{background:color-mix(in srgb,var(--acc) 7%,var(--card))}
.pill{display:inline-block;padding:1px 9px;border-radius:10px;font-size:12px;font-weight:600;border:1px solid var(--line)}
.g-A{background:#1a8f4c;color:#fff}.g-B{background:#6fbf73;color:#0e2a12}.g-C{background:#f0c040;color:#2a2000}.g-D{background:#e8884a;color:#2a1200}.g-FAIL{background:#c93c3c;color:#fff}
.filters{display:flex;gap:8px;flex-wrap:wrap;margin-bottom:10px}
select,input{background:var(--card);color:var(--ink);border:1px solid var(--line);border-radius:8px;padding:6px 8px;font:inherit}
.legend{display:flex;align-items:center;gap:8px;font-size:12px;color:var(--mut);margin:0 0 8px;flex-wrap:wrap}.legend .sw{width:140px;height:10px;border-radius:5px;border:1px solid var(--line)}
#drawer{position:fixed;top:0;right:0;bottom:0;width:min(760px,100%);background:var(--card);border-left:1px solid var(--line);box-shadow:-8px 0 30px #0005;transform:translateX(105%);transition:.2s;overflow:auto;padding:16px;z-index:10}
#drawer.on{transform:none}.m{border:1px solid var(--line);border-radius:10px;padding:10px;margin:8px 0}.m h4{margin:0 0 4px;font-size:14px}
.m p{margin:4px 0;white-space:pre-wrap}pre{background:var(--soft);padding:8px;border-radius:6px;overflow:auto;max-height:240px;font-size:12px;white-space:pre-wrap;word-break:break-word}
.ok{color:var(--good);font-weight:600}.no{color:var(--bad);font-weight:600}.nax{color:var(--mut);font-weight:600}.mut{color:var(--mut)}.wrap td,.wrap th{white-space:normal}
.tag{font-size:11px;border:1px solid var(--line);border-radius:6px;padding:0 6px;color:var(--mut)}
code{background:var(--soft);padding:1px 5px;border-radius:4px}
@media(max-width:700px){.row{grid-template-columns:1fr 1fr 110px}}
</style></head><body>
<header><div style="display:flex;justify-content:space-between;gap:10px;flex-wrap:wrap"><div><h1>Logical BOM Agent: Evaluation Report</h1><div class="sub" id="hdr"></div></div><button class="btn" id="theme">Theme</button></div><div class="chips" id="chips"></div><div id="partial"></div></header>
<nav id="tabs"></nav>
<main>
<section id="t-overview">
 <div class="kpis" id="kpis"></div>
 <div class="card"><h2>Metric overview: average score, pass rate and threshold marker</h2><div id="bars"></div></div>
 <div class="grid2"><div class="card"><h2>Scale view: average by tier</h2><div class="scroll"><table id="tiers"></table></div></div>
 <div class="card"><h2>Average by industry</h2><div class="scroll"><table id="inds"></table></div></div></div>
</section>
<section id="t-heat"><div class="card"><h2>Heatmap: cases x metrics (click a cell or row for detail)</h2>
 <div class="legend"><span>0</span><span class="sw" id="sw"></span><span>1</span><span>| grey = N/A (not scored, never counted as zero) | red outline = failed hard gate | the number is printed in every cell</span></div>
 <div class="scroll hm" id="heat"></div></div></section>
<section id="t-cases"><div class="card"><div class="filters"><input id="q" placeholder="Search case, industry, title..."><select id="fT"></select><select id="fI"></select><select id="fS"></select><select id="fG"></select><span class="mut" id="cnt" style="align-self:center"></span></div><div class="scroll"><table id="ctab"></table></div></div></section>
<section id="t-notes"><div id="notes"></div></section>
<section id="t-method"><div class="card"><h2>Metric catalogue</h2><div class="scroll"><table id="cat" class="wrap"></table></div></div><div class="card"><h2>Scoring and grades</h2><div id="rules"></div></div></section>
</main>
<aside id="drawer"></aside>
<script id="data" type="application/json">__DATA__</script>
<script>
const D=JSON.parse(document.getElementById('data').textContent),CASES=D.cases,CFG=D.config,CAT=D.catalogue,META=D.meta||{};
const $=s=>document.querySelector(s),esc=s=>String(s==null?'':s).replace(/[&<>"]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));
const LAYERS=[['Rules','D'],['Grounding','F'],['Quality','J']];
const IDS=Object.keys(CAT).filter(k=>k!=='D13'),W=CFG.weights,TH=CFG.thresholds,HG=CFG.hard_gates||[];
const f2=v=>v==null?'N/A':(+v).toFixed(2),pct=v=>v==null?'N/A':Math.round(v*100)+'%';
const dark=()=>{const t=document.documentElement.dataset.theme;return t?t==='dark':matchMedia('(prefers-color-scheme:dark)').matches};
const col=v=>`hsl(${Math.round(v*120)} 58% ${dark()?30:72}%)`,txt=()=>dark()?'#fff':'#111';
const mget=(c,id)=>(c.metrics||[]).find(m=>m.id===id);
const avg=a=>{a=a.filter(x=>x!=null);return a.length?a.reduce((x,y)=>x+y,0)/a.length:null};
const gs=(c,g)=>c.group_scores?c.group_scores[g]:null;
const failed=c=>(c.metrics||[]).filter(m=>m.id!=='D13'&&m.passed===false).map(m=>m.id);
const gm=[...new Set(CASES.map(c=>c.agent_model).filter(Boolean))].join(', ')||'n/a';
$('#hdr').textContent=`${CASES.length} cases | generated ${(D.generated_at||'').slice(0,19).replace('T',' ')} UTC`;
$('#chips').innerHTML=[['Agent (output) model',META.generator_model||gm],['Judge model',(CFG.judge&&CFG.judge.model)||'none'],['Output folder',META.run_subdir||''],['Eval folder',META.judge_subdir||''],['Evaluated',(CASES.map(c=>c.evaluated_at).filter(Boolean).sort().pop()||'').slice(0,10)]].filter(x=>x[1]).map(([a,b])=>`<span class="chip">${a}: <b>${esc(b)}</b></span>`).join('');
if(CASES.some(c=>c.partial))$('#partial').innerHTML='<div class="note">Partial run: LLM metrics (F, J, V) were skipped for some or all cases, so those composites use the available layers only.</div>';
const TABS=[['overview','Overview'],['heat','Heatmap'],['cases','Cases'],['notes','Findings'],['method','Methodology']];
$('#tabs').innerHTML=TABS.map(([k,l])=>`<button data-t="${k}">${l}</button>`).join('');
function tab(k){document.querySelectorAll('section').forEach(s=>s.classList.toggle('on',s.id==='t-'+k));document.querySelectorAll('#tabs button').forEach(b=>b.classList.toggle('on',b.dataset.t===k))}
$('#tabs').onclick=e=>{if(e.target.dataset.t)tab(e.target.dataset.t)};tab('overview');
$('#theme').onclick=()=>{const r=document.documentElement;r.dataset.theme=dark()?'light':'dark';paint()};
function kpis(){const comp=avg(CASES.map(c=>c.composite)),gc={},sc={};
 CASES.forEach(c=>{gc[c.grade||'N/A']=(gc[c.grade||'N/A']||0)+1;sc[c.agent_status]=(sc[c.agent_status]||0)+1});
 const hf=CASES.filter(c=>(c.hard_fail||[]).length).length,nulls=CASES.reduce((n,c)=>n+(c.metrics||[]).filter(m=>m.id!=='D13'&&m.score==null).length,0),errs=CASES.reduce((n,c)=>n+(c.metrics||[]).filter(m=>m.error).length,0);
 const k=[['Average composite',f2(comp)],['Cases evaluated',CASES.length],...['A','B','C','D','FAIL'].map(g=>['Grade '+g,gc[g]||0]),['Hard-gate failures',hf],
  ...['ACCEPTED','ACCEPTED_WITH_WARNINGS','NEEDS_INFO','REJECTED','ERROR'].map(s=>['Status '+s,sc[s]||0]),
  ...LAYERS.map(([n,g])=>['Avg '+n,f2(avg(CASES.map(c=>gs(c,g))))]),['N/A metric scores',nulls],['Errored metrics',errs]];
 if(sc.MISSING)k.push(['Status MISSING',sc.MISSING]);
 $('#kpis').innerHTML=k.map(([a,b])=>`<div class="kpi"><b>${b}</b><span>${esc(a)}</span></div>`).join('')}
function bars(){let h='';LAYERS.forEach(([L])=>{h+=`<div class="grp">${L}</div>`;IDS.filter(i=>CAT[i][0]===L).forEach(id=>{
 const vals=CASES.map(c=>{const m=mget(c,id);return m?m.score:null}),a=avg(vals),sv=vals.filter(v=>v!=null),thr=TH[id],pr=thr!=null&&sv.length?sv.filter(v=>v>=thr).length/sv.length:null;
 h+=`<div class="row"><div title="${esc(CAT[id][2])}">${id} ${esc(CAT[id][1])}${HG.includes(id)?' <span class="tag">hard gate</span>':''}</div><div class="bar"><i style="width:${(a||0)*100}%;background:${a==null?'var(--na)':col(a)}"></i>${thr!=null?`<u style="left:${thr*100}%" title="threshold ${thr}"></u>`:''}</div><div>${f2(a)} <span class="mut">${pr==null?'':'pass '+pct(pr)+' ('+sv.length+'/'+CASES.length+')'}</span></div></div>`})});$('#bars').innerHTML=h}
function groupTable(sel,key,order){const keys=[...new Set(CASES.map(c=>c[key]).filter(Boolean))].sort(order);
 let h=`<tr><th>${key==='tier'?'Tier':'Industry'}</th><th>Cases</th>${LAYERS.map(([n])=>`<th>${n}</th>`).join('')}<th>Composite</th><th>Grades</th></tr>`;
 keys.forEach(k=>{const cs=CASES.filter(c=>c[key]===k),gc={};cs.forEach(c=>gc[c.grade]=(gc[c.grade]||0)+1);
  h+=`<tr><td><b>${esc(k)}</b></td><td>${cs.length}</td>`+LAYERS.map(([n,g])=>{const v=avg(cs.map(c=>gs(c,g)));return `<td><div class="bar" style="width:70px;display:inline-block;vertical-align:middle"><i style="width:${(v||0)*100}%;background:${v==null?'var(--na)':col(v)}"></i></div> ${f2(v)}</td>`}).join('')+`<td><b>${f2(avg(cs.map(c=>c.composite)))}</b></td><td>${['A','B','C','D','FAIL'].filter(g=>gc[g]).map(g=>`<span class="pill g-${g}">${g} ${gc[g]}</span>`).join(' ')}</td></tr>`});$(sel).innerHTML=h}
function heat(){const lay=LAYERS.map(([n,g])=>[n,IDS.filter(i=>i[0]===g).length]);
 let h='<table><tr><th class="first" rowspan="2">Case</th><th rowspan="2">Tier</th>'+lay.map(([n,c])=>`<th class="lg" colspan="${c}">${n}</th>`).join('')+'<th rowspan="2">Comp.</th><th rowspan="2">Grade</th></tr><tr>'+IDS.map(i=>`<th title="${esc(CAT[i][1])}">${i}</th>`).join('')+'</tr>';
 CASES.forEach(c=>{h+=`<tr data-c="${c.case_id}"><td class="first">${c.case_id.replace('case_','')} ${esc(c.industry||'')}</td><td>${esc(c.tier||'')}</td>`;
  IDS.forEach(i=>{const m=mget(c,i),v=m?m.score:null,hf=(c.hard_fail||[]).includes(i);
   h+=v==null?`<td class="c na" data-c="${c.case_id}" title="${i}: N/A">N/A</td>`:`<td class="c${hf?' hf':''}" data-c="${c.case_id}" style="background:${col(v)};color:${txt()}" title="${i} ${esc(CAT[i][1])}: ${f2(v)}">${f2(v)}</td>`});
  const cv=c.composite;h+=`<td class="c" data-c="${c.case_id}" style="${cv==null?'':'background:'+col(cv)+';color:'+txt()}"><b>${f2(cv)}</b></td><td><span class="pill g-${c.grade}">${c.grade||'N/A'}</span></td></tr>`});$('#heat').innerHTML=h+'</table>';
 $('#sw').style.background='linear-gradient(90deg,'+[0,.25,.5,.75,1].map(col).join(',')+')'}
$('#heat').onclick=e=>{const t=e.target.closest('[data-c]');if(t)openCase(t.dataset.c)};
const opt=(s,l,v)=>{$(s).innerHTML=`<option value="">${l}</option>`+[...new Set(v.filter(Boolean))].sort().map(x=>`<option>${esc(x)}</option>`).join('')};
opt('#fT','All tiers',CASES.map(c=>c.tier));opt('#fI','All industries',CASES.map(c=>c.industry));opt('#fS','All statuses',CASES.map(c=>c.agent_status));opt('#fG','All grades',CASES.map(c=>c.grade));
let sortK='case_id',sortD=1;
function cases(){const q=$('#q').value.toLowerCase(),f={tier:$('#fT').value,industry:$('#fI').value,agent_status:$('#fS').value,grade:$('#fG').value};
 let r=CASES.filter(c=>Object.entries(f).every(([k,v])=>!v||c[k]===v)&&(!q||(c.case_id+' '+(c.industry||'')+' '+(c.title||'')).toLowerCase().includes(q)));
 r.sort((a,b)=>{const x=a[sortK],y=b[sortK];return ((x==null)-(y==null))||(x>y?1:x<y?-1:0)*sortD});
 const H=[['case_id','Case'],['tier','Tier'],['industry','Industry'],['agent_status','Status'],['composite','Composite'],['grade','Grade']];
 $('#cnt').textContent=r.length+' of '+CASES.length+' cases';
 $('#ctab').innerHTML='<tr>'+H.map(([k,l])=>`<th data-k="${k}">${l}${sortK===k?(sortD>0?' ▲':' ▼'):''}</th>`).join('')+'<th>Failed metrics</th></tr>'+
  r.map(c=>{const f=failed(c);return `<tr data-c="${c.case_id}" style="cursor:pointer"><td>${c.case_id}</td><td>${esc(c.tier||'')}</td><td>${esc(c.industry||'')}</td><td>${c.agent_status}</td><td>${f2(c.composite)}</td><td><span class="pill g-${c.grade}">${c.grade||'N/A'}</span></td><td style="white-space:normal">${f.length?f.map(i=>HG.includes(i)?`<b class="no">${i}</b>`:i).join(', '):'<span class="mut">none</span>'}</td></tr>`}).join('')}
['#q','#fT','#fI','#fS','#fG'].forEach(s=>$(s).oninput=cases);
$('#ctab').onclick=e=>{const th=e.target.closest('th[data-k]');if(th){sortD=sortK===th.dataset.k?-sortD:1;sortK=th.dataset.k;cases();return}const tr=e.target.closest('tr[data-c]');if(tr)openCase(tr.dataset.c)};
function openCase(id){const c=CASES.find(x=>x.case_id===id);if(!c)return;
 const ws=LAYERS.filter(([n,g])=>gs(c,g)!=null).reduce((s,[n,g])=>s+W[g],0);
 let h=`<button class="btn" onclick="document.getElementById('drawer').classList.remove('on')">Close (Esc)</button><h2 style="margin-top:10px">${esc(c.case_id)}: ${esc(c.title||'')}</h2>
 <p class="mut">Tier ${esc(c.tier)} | ${esc(c.industry)} | ${c.employee_count!=null?c.employee_count+' employees | ':''}status <b>${esc(c.agent_status)}</b> | composite <b>${f2(c.composite)}</b> <span class="pill g-${c.grade}">${c.grade||'N/A'}</span>${(c.hard_fail||[]).length?' | <span class="no">hard-gate fail: '+c.hard_fail.join(', ')+'</span>':''}</p>
 <p class="mut">Input: <code>${esc(c.input_file)}</code> | Output: <code>${esc(c.output_file||'(none)')}</code><br>Agent model: ${esc(c.agent_model||'n/a')} | Judge: ${esc((c.judge&&c.judge.model)||'n/a')} | evaluated ${esc((c.evaluated_at||'').slice(0,19).replace('T',' '))} UTC${c.partial?' | partial (LLM metrics skipped)':''}</p>
 <h3>Grounding</h3><p class="mut">Highest-priority source: <code>KnowledgeBase/04_L3_Logical_Component_Reference.md</code>. F1, J4 and J5 receive an AUTHORITATIVE REFERENCE block taken from it before the older KB lines, and a claim that agrees with 04 is not penalised.</p>
 ${(()=>{const m=mget(c,'D13');if(!m)return '';const d=m.details||{};return `<h3>Operational (D13, informational, not scored)</h3><table class="wrap"><tr><th>Duration (s)</th><th>Attempts</th><th>Retries</th><th>Components</th><th>Rejected</th><th>Model</th><th>HTTP</th><th>Trace</th></tr><tr><td>${esc(d.duration_seconds)}</td><td>${esc(d.attempts)}</td><td>${esc(d.retries_in_output)}</td><td>${esc(d.components)}</td><td>${esc(d.rejected_components)}</td><td>${esc(d.agent_model)}</td><td>${esc(d.http_status)}</td><td>${esc(d.trace_id)}</td></tr></table>${d.likely_gateway_cached?'<p class="no">This agent call was very fast: the gateway most likely served a cached answer, so this output is not a fresh generation.</p>':''}`})()}
 <h3>How the composite was computed</h3><table class="wrap"><tr><th>Layer</th><th>Mean score</th><th>Weight</th><th>Used weight</th><th>Contribution</th></tr>`+
 LAYERS.map(([n,g])=>{const v=gs(c,g),used=v!=null&&ws?W[g]/ws:null;return `<tr><td>${n} (${g})</td><td>${f2(v)}</td><td>${W[g]}</td><td>${used==null?'excluded (no score)':used.toFixed(3)}</td><td>${used==null?'-':(used*v).toFixed(3)}</td></tr>`}).join('')+
 `<tr><td colspan="4"><b>Composite</b>${(c.missing_groups||[]).length?' <span class="mut">(weights renormalised, missing: '+c.missing_groups.join(', ')+')</span>':''}</td><td><b>${f2(c.composite)}</b></td></tr></table>
 <p class="mut">Grade ${c.grade||'N/A'}${(c.hard_fail||[]).length?': FAIL because a hard gate failed ('+c.hard_fail.join(', ')+'), whatever the composite is.':': composite compared with the cut-offs '+CFG.grades.map(g=>g[0]+' >= '+g[1]).join(', ')+'.'}</p>`;
 LAYERS.forEach(([L,g])=>{const ms=(c.metrics||[]).filter(m=>m.id[0]===g);if(!ms.length)return;h+=`<h3>${L}</h3>`;
  ms.forEach(m=>{const st=m.id==='D13'?'<span class="tag">info only</span>':m.score==null?'<span class="nax">N/A</span>':m.passed===false?'<span class="no">fail</span>':m.passed?'<span class="ok">pass</span>':'';
   h+=`<div class="m"><h4>${m.id} ${esc(m.name)}: ${m.id==='D13'?'':f2(m.score)} ${st} <span class="mut">${m.threshold!=null&&m.id!=='D13'?'(threshold '+m.threshold+')':''} ${m.gate?'<span class="tag">hard gate</span>':''}</span></h4><p>${esc(m.reason)}</p>${m.error?`<p class="no">Error: ${esc(m.error)}</p>`:''}`;
   const d=m.details||{};if(m.type==='deterministic'&&Object.keys(d).length){const op=m.id==='D13'||(m.passed===false);h+=`<details${op?' open':''}><summary>${m.passed===false?'Offending items':'Details'}</summary><pre>${esc(JSON.stringify(d,null,1))}</pre></details>`}
   h+='</div>'})});
 h+=`<h3>Components (${(c.components||[]).length})</h3>`+((c.components||[]).length?'<table class="wrap"><tr><th>Name</th><th>Layer</th><th>Satisfies</th></tr>'+c.components.map(x=>`<tr><td>${esc(x.name)}</td><td>${esc(x.layer)}</td><td>${esc((x.satisfies||[]).join(', '))}</td></tr>`).join('')+'</table>':'<p class="mut">The agent returned no components for this case.</p>');
 h+=`<h3>needs_info questions (${(c.needs_info||[]).length})</h3>`+((c.needs_info||[]).length?'<ol>'+c.needs_info.map(q=>`<li>${esc(q)}</li>`).join('')+'</ol>':'<p class="mut">none</p>');
 $('#drawer').innerHTML=h;$('#drawer').classList.add('on');$('#drawer').scrollTop=0}
document.addEventListener('keydown',e=>{if(e.key==='Escape')$('#drawer').classList.remove('on')});
function notes(){const all=CASES.flatMap(c=>(c.metrics||[]).filter(m=>m.id!=='D13').map(m=>({c,m})));
 const stat={};CASES.forEach(c=>stat[c.agent_status]=(stat[c.agent_status]||0)+1);
 const noComp=CASES.filter(c=>!(c.components||[]).length),errs=all.filter(x=>x.m.error),hfs=CASES.filter(c=>(c.hard_fail||[]).length);
 const rate=IDS.map(id=>{const s=all.filter(x=>x.m.id===id&&x.m.score!=null);return [id,s.length?s.filter(x=>x.m.passed).length/s.length:null,s.length]}).filter(x=>x[1]!=null&&TH[x[0]]!=null).sort((a,b)=>a[1]-b[1]);
 $('#notes').innerHTML=`<div class="card"><h2>Agent outcome</h2><p>Status of the agent on the ${CASES.length} cases: ${Object.entries(stat).map(([k,v])=>`<b>${k}</b> ${v}`).join(', ')}.</p>
 <p class="mut">The inputs are complete, so D11 expects ACCEPTED, so a NEEDS_INFO or REJECTED status lowers D11. (The Outcome gate V1 was removed; see the methodology tab.)</p></div>
 <div class="card"><h2>Weakest metrics (lowest pass rate against their threshold)</h2><table><tr><th>Metric</th><th>Pass rate</th><th>Scored cases</th><th>Average</th></tr>${rate.slice(0,8).map(([id,r,n])=>`<tr><td>${id} ${esc(CAT[id][1])}</td><td>${pct(r)}</td><td>${n}</td><td>${f2(avg(all.filter(x=>x.m.id===id).map(x=>x.m.score)))}</td></tr>`).join('')}</table></div>
 <div class="card"><h2>Hard-gate failures (${hfs.length})</h2>${hfs.length?'<table class="wrap"><tr><th>Case</th><th>Gate</th><th>Why</th></tr>'+hfs.flatMap(c=>c.hard_fail.map(g=>`<tr data-c="${c.case_id}" style="cursor:pointer"><td>${c.case_id} ${esc(c.industry||'')}</td><td><b class="no">${g}</b></td><td>${esc((mget(c,g)||{}).reason)}</td></tr>`)).join('')+'</table>':'<p>None.</p>'}</div>
 <div class="card"><h2>Cases with no components (${noComp.length})</h2>${noComp.length?'<p>'+noComp.map(c=>`<a href="#" data-c="${c.case_id}">${c.case_id}</a> (${c.agent_status})`).join(', ')+'</p><p class="mut">Checks that need components show N/A, not zero, and are left out of the composite.</p>':'<p>None.</p>'}</div>
 <div class="card"><h2>Errored metrics (${errs.length})</h2>${errs.length?'<table class="wrap"><tr><th>Case</th><th>Metric</th><th>Error</th></tr>'+errs.map(x=>`<tr data-c="${x.c.case_id}" style="cursor:pointer"><td>${x.c.case_id}</td><td>${x.m.id}</td><td>${esc(String(x.m.error).slice(0,300))}</td></tr>`).join('')+'</table><p class="mut">Errored metrics show as N/A and are excluded from the composite.</p>':'<p>None.</p>'}</div>`}
$('#notes').onclick=e=>{const t=e.target.closest('[data-c]');if(t){e.preventDefault();openCase(t.dataset.c)}};
function method(){$('#cat').innerHTML='<tr><th>ID</th><th>Layer</th><th>Metric</th><th>What it measures</th><th>Scoring</th><th>Threshold</th><th>Gate</th></tr>'+Object.entries(CAT).map(([i,v])=>`<tr><td>${i}</td><td>${v[0]}</td><td>${esc(v[1])}</td><td>${esc(v[2])}</td><td>${esc(v[3])}</td><td>${TH[i]??'-'}</td><td>${HG.includes(i)?'Hard':'-'}</td></tr>`).join('');
 $('#rules').innerHTML=`<p><b>Composite</b> = ${W.D} x mean(D1..D12) + ${W.F} x F1 + ${W.J} x mean(J1..J5). D13 is informational and not scored. Layers without a score (skipped, errored or not applicable) are left out and the remaining weights are renormalised.</p>
 <p><b>Grades:</b> ${CFG.grades.map(g=>g[0]+' &ge; '+g[1]).join(', ')}. Any failed hard gate (${HG.join(', ')}) gives <b>FAIL</b>, whatever the composite is.</p>
 <p><b>Null scores</b> show as N/A and are never counted as zero. <b>Judge:</b> ${esc((CFG.judge&&CFG.judge.model)||'none')} (one fixed model for F1 and J1-J5). Fuzzy-match cut-offs: D6 ${CFG.req_match_cutoff}, D10 ${CFG.redundancy_cutoff}.</p>
 <p><b>Removed metric V1 (Outcome gate).</b> ${esc((CFG.removed_metrics||{}).V1||'')} Weights were renormalised over the remaining groups (D ${(W.D/(W.D+W.F+W.J)).toFixed(3)}, F ${(W.F/(W.D+W.F+W.J)).toFixed(3)}, J ${(W.J/(W.D+W.F+W.J)).toFixed(3)}).</p>
 <p><b>Grounding priority.</b> <code>04_L3_Logical_Component_Reference.md</code> is the authoritative source for component identity, purpose and capability. Where it and older KB files differ, 04 wins; the judge is told so and the rule-based evidence checks accept 04's wording.</p>
 <p class="mut">Not used: Contextual precision, recall and relevancy (the whole KB is passed in, so there is no retrieval step), AnswerRelevancy, HallucinationMetric (overlaps with Faithfulness), conversational metrics and reference-based precision and recall (no expected answers).</p>`}
function paint(){heat();bars();groupTable('#tiers','tier',(a,b)=>a.localeCompare(b,undefined,{numeric:true}));groupTable('#inds','industry',(a,b)=>a.localeCompare(b))}
kpis();paint();cases();notes();method();
</script></body></html>'''


def prepare(data, run_subdir, judge_subdir):
    """Add meta, point output_file at the real folder, and drop the judge endpoint URL from the shareable page."""
    cfg = data.get('config', {})
    cfg['removed_metrics'] = config.REMOVED_METRICS
    if isinstance(cfg.get('judge'), dict):
        cfg['judge'].pop('endpoint', None)
    for c in data['cases']:
        if isinstance(c.get('judge'), dict):
            c['judge'].pop('endpoint', None)
        nn = c['case_id'].split('_')[-1]
        stem = Path(c.get('input_file', '')).stem
        p = config.OUTPUT_DIR / stem / f'output_{nn}.json'
        c['output_file'] = f'output_sample/{stem}/output_{nn}.json' if p.exists() else ''
    models = sorted({c.get('agent_model') for c in data['cases'] if c.get('agent_model')})
    data['meta'] = {'run_subdir': run_subdir, 'judge_subdir': judge_subdir, 'generator_model': ', '.join(models)}
    data['catalogue'] = {k: list(v) for k, v in CATALOGUE.items()}
    return data


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--run-subdir', default=config.DEFAULT_RUN)
    ap.add_argument('--judge-subdir', default=DEFAULT_JUDGE)
    ap.add_argument('--out', default='', help='output file (default Evaluation/report/index.html)')
    args = ap.parse_args()
    res = config.RESULTS_DIR / args.run_subdir / args.judge_subdir
    src = res / 'eval_results.json'
    if not src.exists():
        sys.exit(f'{src} not found: run Evaluation/run_evals.py first')
    data = prepare(json.loads(src.read_text(encoding='utf-8')), args.run_subdir, args.judge_subdir)
    blob = json.dumps(data, ensure_ascii=False).replace('<', '\\u003c')   # no closing script tag can appear in the data
    html = TEMPLATE.replace('__DATA__', blob)
    out = Path(args.out) if args.out else config.REPORT_DIR / 'index.html'
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(html, encoding='utf-8')
    (res / 'index.html').write_text(html, encoding='utf-8')
    print(f'Wrote {out} ({len(data["cases"])} cases)')


if __name__ == '__main__':
    main()
