const H={a:-1,m:-1,pep:'',pepExato:false,obra:'',obraExata:false,material:'',materialExato:false,s:TODAY-29,e:TODAY,gran:'auto',view:'chart',hidden:new Set(),sort:'lines',all:false};
const C={y:dp(TODAY).y,m:dp(TODAY).m,pick:null,hov:null};
function focusCal(){const mid=(H.e-H.s>62)?H.e:Math.round((H.s+H.e)/2);const p=dp(mid);C.y=p.y;C.m=p.m}
focusCal();
let histStale=false;
const KEYS=[['e','Encaminhadas','--enc'],['g','Aguardando','--ag'],['c','Cancelado','--can'],['s','Sem saldo','--sem']];
const normBusca=v=>String(v??'').normalize('NFD').replace(/[\u0300-\u036f]/g,'').toLowerCase().trim();
const campoHist=(r,chave,aliases)=>{
  const direto=r[chave];
  if(direto!==undefined&&direto!==null&&String(direto).trim()!=='')return String(direto);
  const titulos=(r.cabecalhos||[]).map(x=>normBusca(x).replace(/[^a-z0-9]/g,''));
  const idx=titulos.findIndex(x=>aliases.includes(x));
  if(idx>=0)return String(r.linha?.[idx]??'');
  if(chave==='material'&&Number.isInteger(r.m))return String(MAT[r.m]?.[0]??'');
  if(chave==='descricao'&&Number.isInteger(r.m))return String(MAT[r.m]?.[1]??'');
  return '';
};
const correspondeFiltro=(valor,filtro,exato=false)=>{
  if(!filtro)return true;
  const v=normBusca(valor),q=normBusca(filtro);
  return exato?v===q:v.includes(q);
};
const inScope=(r,range,ign)=>{
  const pep=campoHist(r,'pep',['pep','elementopep']);
  const obra=campoHist(r,'obra',['descricaoobrapep','descricaoobra']);
  const material=campoHist(r,'material',['material']);
  const descricao=campoHist(r,'descricao',['descricao','textomaterial','descricaomaterial','descricaodomaterial']);
  return (ign==='a'||H.a<0||r.a===H.a)&&
    (ign==='m'||H.m<0||r.m===H.m)&&
    correspondeFiltro(pep,H.pep,H.pepExato)&&
    correspondeFiltro(obra,H.obra,H.obraExata)&&
    (!H.material||(H.materialExato
      ? normBusca(material)===normBusca(H.material)
      : normBusca(material).includes(normBusca(H.material))||normBusca(descricao).includes(normBusca(H.material))))&&
    (!range||(r.d>=H.s&&r.d<=H.e));
};
const el=(t,c,x)=>{const n=document.createElement(t);if(c)n.className=c;if(x!==undefined)n.textContent=x;return n};
function effGran(){if(H.gran!=='auto')return H.gran;const n=H.e-H.s+1;return n<=45?'dia':n<=200?'semana':'mes'}
function sumRange(s,e){const o={e:0,s:0,c:0,g:0,t:0};for(const r of HIST){if(r.d<s||r.d>e||!inScope(r,false))continue;o.e+=r.e;o.s+=r.s;o.c+=r.c;o.g+=r.g}o.t=o.e+o.s+o.c+o.g;return o}
function bucketize(recs,gran){
  const map=new Map();
  for(const r of recs){
    let key;
    if(gran==='dia')key=r.d;else if(gran==='semana'){const w=dp(r.d).w;key=r.d-((w+6)%7)}else{const p=dp(r.d);key=p.y*12+p.m}
    let b=map.get(key);if(!b){b={key,e:0,s:0,c:0,g:0,d0:r.d,d1:r.d};map.set(key,b)}
    b.e+=r.e;b.s+=r.s;b.c+=r.c;b.g+=r.g;if(r.d<b.d0)b.d0=r.d;if(r.d>b.d1)b.d1=r.d;
  }
  return[...map.values()].sort((a,b)=>a.key-b.key).map(b=>{b.t=b.e+b.s+b.c+b.g;b.p=b.t?b.e/b.t*100:0;return b});
}
function bLabel(b,g){
  if(g==='dia'){const p=dp(b.d0);return{tick:pad(p.d)+'/'+pad(p.m+1),full:dlabelL(b.d0)}}
  if(g==='semana')return{tick:dlabel(b.d0),full:'Semana de '+dlabel(b.d0)+' a '+dlabel(b.d1)};
  const p=dp(b.d0);return{tick:MES[p.m],full:MESL[p.m]+' '+p.y};
}
function nice(max,n){
  if(max<=0)return{top:4,ticks:[0,1,2,3,4]};
  const raw=max/n,mag=Math.pow(10,Math.floor(Math.log10(raw))),f=raw/mag,st=(f<=1?1:f<=2?2:f<=5?5:10)*mag,top=Math.ceil(max/st)*st,t=[];
  for(let v=0;v<=top+1e-9;v+=st)t.push(Math.round(v*100)/100);
  return{top,ticks:t};
}
const axF=v=>v>=10000?(v/1000).toLocaleString('pt-BR')+' mil':fmt(v);
let CH={B:[],g:'dia',ml:46,mr:14,band:0,W:0,hov:-1};

/* ---------- gráfico ---------- */
function renderChart(grow){
  const recs=HIST.filter(r=>inScope(r,true)),g=effGran(),B=bucketize(recs,g);
  const box=$('#cbox'),W=Math.max(320,Math.floor(box.clientWidth||$('#cwrap').clientWidth||700));
  CH={B,g,ml:46,mr:14,W,hov:-1};
  const wrap=$('#cwrap');wrap.classList.toggle('grow',!!grow);
  const vis=KEYS.filter(k=>!H.hidden.has(k[0]));
  if(!B.length){box.innerHTML='<div class="emp2"><span>Sem registros salvos neste recorte.</span><button class="btn ghost" id="clrF" style="height:38px">Limpar filtros</button></div>';$('#clrF').onclick=()=>{H.a=-1;H.m=-1;H.pep='';H.pepExato=false;H.obra='';H.obraExata=false;H.material='';H.materialExato=false;H.m=-1;$('#pepSearch').value='';$('#obraSearch').value='';$('#mq').value='';renderHist(true)};return}
  const mt=10,hA=190,gap=32,hB=80,mb=26,Ht=mt+hA+gap+hB+mb,iw=W-CH.ml-CH.mr,n=B.length,band=iw/n;CH.band=band;
  const mx=Math.max(1,...B.map(b=>vis.reduce((s,k)=>s+b[k[0]],0))),sc=nice(mx,4);
  const lo=Math.max(0,Math.floor((Math.min(...B.map(b=>b.p))-8)/20)*20),yA=v=>mt+hA-v/sc.top*hA,tB=mt+hA+gap,yB=p=>tB+hB-(p-lo)/(100-lo)*hB;
  let s='<svg viewBox="0 0 '+W+' '+Ht+'" width="'+W+'" height="'+Ht+'" role="img" aria-label="Linhas por período e percentual de atendimento">';
  sc.ticks.forEach(v=>{s+='<line class="gl" x1="'+CH.ml+'" x2="'+(W-CH.mr)+'" y1="'+yA(v).toFixed(1)+'" y2="'+yA(v).toFixed(1)+'"/><text x="'+(CH.ml-10)+'" y="'+(yA(v)+4).toFixed(1)+'" text-anchor="end">'+axF(v)+'</text>'});
  const bw=Math.max(2,Math.min(24,band*.66));
  B.forEach((b,i)=>{
    const x=CH.ml+band*i+(band-bw)/2;let cur=yA(0),first=true,segs=[];
    vis.forEach(k=>{const v=b[k[0]];if(v>0)segs.push([k,v])});
    s+='<g class="bar" data-i="'+i+'" style="--i:'+Math.min(i,60)+'">';
    segs.forEach((sg,j)=>{
      const h=sg[1]/sc.top*hA,y2=cur-h,bot=first?cur:cur-2,hh=Math.max(1.5,bot-y2),top=(j===segs.length-1);
      if(top&&hh>5){const r=4;s+='<path fill="var('+sg[0][2]+')" d="M'+x.toFixed(1)+' '+(y2+hh).toFixed(1)+'V'+(y2+r).toFixed(1)+'Q'+x.toFixed(1)+' '+y2.toFixed(1)+' '+(x+r).toFixed(1)+' '+y2.toFixed(1)+'H'+(x+bw-r).toFixed(1)+'Q'+(x+bw).toFixed(1)+' '+y2.toFixed(1)+' '+(x+bw).toFixed(1)+' '+(y2+r).toFixed(1)+'V'+(y2+hh).toFixed(1)+'Z"/>'}
      else s+='<rect fill="var('+sg[0][2]+')" x="'+x.toFixed(1)+'" y="'+y2.toFixed(1)+'" width="'+bw.toFixed(1)+'" height="'+hh.toFixed(1)+'"/>';
      cur=y2;first=false;
    });
    s+='</g>';
  });
  s+='<text x="'+CH.ml+'" y="'+(tB-12)+'" style="font-size:12px">Percentual de atendimento</text>';
  [lo,(lo+100)/2,100].forEach(v=>{s+='<line class="gl" x1="'+CH.ml+'" x2="'+(W-CH.mr)+'" y1="'+yB(v).toFixed(1)+'" y2="'+yB(v).toFixed(1)+'"/><text x="'+(CH.ml-10)+'" y="'+(yB(v)+4).toFixed(1)+'" text-anchor="end">'+v+'%</text>'});
  const pts=B.map((b,i)=>[CH.ml+band*(i+.5),yB(b.p)]);
  const path=pts.map((p,i)=>(i?'L':'M')+p[0].toFixed(1)+' '+p[1].toFixed(1)).join('');
  if(pts.length>1)s+='<path class="area" d="'+path+'L'+pts[pts.length-1][0].toFixed(1)+' '+(tB+hB)+'L'+pts[0][0].toFixed(1)+' '+(tB+hB)+'Z"/><path class="ln" pathLength="1" d="'+path+'"/>';
  const lp=pts[pts.length-1];
  s+='<circle class="pt" cx="'+lp[0].toFixed(1)+'" cy="'+lp[1].toFixed(1)+'" r="5"/><text x="'+(lp[0]-9).toFixed(1)+'" y="'+(lp[1]-12).toFixed(1)+'" text-anchor="end" style="fill:var(--ink);font-weight:650;font-size:12px">'+fp(B[n-1].p,0)+'</text>';
  s+='<circle id="hpt" class="pt" r="5" cx="0" cy="-20" style="opacity:0"/><line id="xh" class="xh" x1="0" x2="0" y1="'+mt+'" y2="'+(tB+hB)+'"/>';
  const k=Math.max(1,Math.ceil(56/band));
  B.forEach((b,i)=>{if(i%k===0||i===n-1&&n%k===1&&false)s+='<text x="'+(CH.ml+band*(i+.5)).toFixed(1)+'" y="'+(Ht-6)+'" text-anchor="middle">'+bLabel(b,g).tick+'</text>'});
  s+='</svg>';
  box.innerHTML=s;CH.yB=yB;CH.tB=tB;CH.hB=hB;
}
function chartHover(e){
  const svg=$('#cbox svg');if(!svg||!CH.B.length)return;
  const r=svg.getBoundingClientRect(),x=e.clientX-r.left,i=Math.floor((x-CH.ml)/CH.band);
  if(i<0||i>=CH.B.length){chartLeave();return}
  if(i===CH.hov)return;CH.hov=i;
  const b=CH.B[i],cx=CH.ml+CH.band*(i+.5),wrap=$('#cwrap');wrap.classList.add('hov');
  $$('#cbox .bar').forEach(g=>g.classList.toggle('on',+g.dataset.i===i));
  $('#xh').setAttribute('x1',cx);$('#xh').setAttribute('x2',cx);
  const hp=$('#hpt');hp.setAttribute('cx',cx);hp.setAttribute('cy',CH.yB(b.p));hp.style.opacity=1;
  const tip=$('#ctip');tip.textContent='';
  tip.appendChild(el('div','d',bLabel(b,CH.g).full));
  [...KEYS].reverse().forEach(k=>{if(H.hidden.has(k[0]))return;const row=el('div','r');row.style.setProperty('--c','var('+k[2]+')');row.appendChild(el('i'));row.appendChild(document.createTextNode(k[1]));row.appendChild(el('b','',fmt(b[k[0]])));tip.appendChild(row)});
  const t=el('div','r tt');t.appendChild(document.createTextNode('Total'));t.appendChild(el('b','',fmt(b.t)));tip.appendChild(t);
  const p=el('div','r');p.appendChild(document.createTextNode('Atendimento'));p.appendChild(el('b','',fp(b.p)));tip.appendChild(p);
  tip.classList.add('show');
  const tw=tip.offsetWidth;let left=cx+16;if(left+tw>CH.W-4)left=cx-16-tw;tip.style.left=Math.max(4,left)+'px';
}
function chartLeave(){CH.hov=-1;$('#cwrap').classList.remove('hov');$$('#cbox .bar').forEach(g=>g.classList.remove('on'));const h=$('#hpt');if(h)h.style.opacity=0;$('#ctip').classList.remove('show')}
$('#cwrap').addEventListener('pointermove',chartHover);
$('#cwrap').addEventListener('pointerleave',chartLeave);
if('ResizeObserver'in window){let lw=0;new ResizeObserver(()=>{const w=$('#cwrap').clientWidth;if(w&&Math.abs(w-lw)>2&&cur==='hist'){lw=w;if(H.view==='chart')renderChart(false)}}).observe($('#cwrap'))}

function renderTable(){
  const g=effGran(),B=bucketize(HIST.filter(r=>inScope(r,true)),g);
  let h='<table class="dt"><thead><tr><th>Período</th><th>Linhas</th><th>Encaminhadas</th><th>Sem saldo</th><th>Cancelado</th><th>Aguardando</th><th>Atendimento</th></tr></thead><tbody>';
  [...B].reverse().forEach(b=>{h+='<tr><td>'+esc(bLabel(b,g).full)+'</td><td>'+fmt(b.t)+'</td><td>'+fmt(b.e)+'</td><td>'+fmt(b.s)+'</td><td>'+fmt(b.c)+'</td><td>'+fmt(b.g)+'</td><td>'+fp(b.p)+'</td></tr>'});
  $('#dtw').innerHTML=h+'</tbody></table>';
}

/* ---------- indicadores ---------- */
function spark(B,key,color){
  const v=B.slice(-14).map(b=>key==='p'?b.p:key==='t'?b.t:b[key]);if(v.length<2)return'';
  const mn=Math.min(...v),mx=Math.max(...v),rg=mx-mn||1;
  const pts=v.map((x,i)=>[3+i*(94/(v.length-1)),26-(x-mn)/rg*22]);
  const d=pts.map((p,i)=>(i?'L':'M')+p[0].toFixed(1)+' '+p[1].toFixed(1)).join('');
  const l=pts[pts.length-1];
  return'<svg class="sp" viewBox="0 0 100 30" preserveAspectRatio="none" aria-hidden="true"><path d="'+d+'" fill="none" stroke="#BAC4BD" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" vector-effect="non-scaling-stroke"/></svg>';
}
function renderTiles(B){
  const len=H.e-H.s+1,cur=sumRange(H.s,H.e),prev=sumRange(H.s-len,H.s-1);
  const cp=cur.t?cur.e/cur.t*100:0,pp=prev.t?prev.e/prev.t*100:0;
  const defs=[
    ['Quantidade de linhas','tot','list',fmt(cur.t),cur.t,prev.t,'neu','t'],
    ['Encaminhadas - MRO','en','send',fmt(cur.e),cur.e,prev.e,'up','e'],
    ['Sem saldo','sa','boxx',fmt(cur.s),cur.s,prev.s,'down','s'],
    ['Cancelado','ca','ban',fmt(cur.c),cur.c,prev.c,'down','c'],
    ['Percentual de atendimento','tot','checkc',fmt1(cp)+'<small>%</small>',cp,pp,'pp','p']
  ];
  function fmt1(v){return v.toFixed(1).replace('.',',')}
  $('#tiles').innerHTML=defs.map((d,i)=>{
    let dl='<span>sem período anterior</span>',cls='neu';
    if(d[5]>0||(d[6]==='pp'&&prev.t>0)){
      if(d[6]==='pp'){const x=d[4]-d[5];cls=x>=0?'good':'bad';dl='<span style="display:inline-flex;color:inherit">'+ic(x>=0?'up':'down','xs')+'</span><b>'+(x>=0?'+':'−')+fmt1(Math.abs(x))+' p.p.</b> vs. anterior'}
      else{const x=(d[4]-d[5])/d[5]*100,up=x>=0;cls=d[6]==='neu'?'neu':(d[6]==='up'?(up?'good':'bad'):(up?'bad':'good'));dl='<span style="display:inline-flex;color:inherit">'+ic(up?'up':'down','xs')+'</span><b>'+(up?'+':'−')+Math.abs(x).toFixed(0)+'%</b> vs. anterior'}
    }
    return'<div class="tile" title="Comparado ao período anterior de mesmo tamanho"><div class="tl"><span class="lic l-'+d[1]+'">'+ic(d[2],'xs')+'</span>'+d[0]+'</div><div class="tv" data-n="'+d[4]+'">'+d[3]+'</div><div class="dl '+cls+'">'+dl+'</div>'+spark(B,d[7])+'</div>'}).join('');
}
function renderLegend(){
  $('#lgd').innerHTML=KEYS.map(k=>'<button class="lgi'+(H.hidden.has(k[0])?' off':'')+'" data-k="'+k[0]+'" aria-pressed="'+!H.hidden.has(k[0])+'"><i class="sw" style="--c:var('+k[2]+')"></i><span>'+k[1]+'</span></div>').join('');
}
$('#lgd').addEventListener('click',e=>{const b=e.target.closest('.lgi');if(!b)return;const k=b.dataset.k;if(H.hidden.has(k))H.hidden.delete(k);else if(H.hidden.size<3)H.hidden.add(k);renderLegend();renderChart(false)});

/* ---------- áreas e materiais ---------- */
function segBar(o,delay){
  return'<span class="sgb">'+KEYS.filter(k=>o[k[0]]>0).map(k=>'<i style="flex:'+o[k[0]]+';background:var('+k[2]+');animation-delay:'+delay+'ms"></i>').join('')+'</span>';
}
function renderAreas(){
  const rows=AREAS.map((a,i)=>{const o={e:0,s:0,c:0,g:0};for(const r of HIST){if(r.a!==i||r.d<H.s||r.d>H.e||!inScope(r,false,'a'))continue;o.e+=r.e;o.s+=r.s;o.c+=r.c;o.g+=r.g}o.t=o.e+o.s+o.c+o.g;o.p=o.t?o.e/o.t*100:0;o.i=i;return o}).sort((a,b)=>b.p-a.p);
  $('#areaList').innerHTML='<div class="mhead"><span>Área</span><span>Distribuição</span><span style="text-align:right">Atendido</span></div>'+rows.map((o,n)=>'<div class="mrow"><span class="nm" style="display:flex;align-items:center;gap:10px"><span style="color:var(--ink-2);display:inline-flex">'+ic(AREAS[o.i].ic,'s')+'</span>'+AREAS[o.i].n+'</span>'+(o.t?segBar(o,n*60):'<span style="color:var(--ink-3);font-size:12px">sem registros</span>')+'<span class="pc">'+(o.t?fp(o.p,0):'—')+'<small>'+fmt(o.t)+' linhas</small></span></div>').join('');
}

function renderMats(){
  const by=new Map();
  for(const r of HIST){if(r.d<H.s||r.d>H.e||!inScope(r,false,'m'))continue;let o=by.get(r.m);if(!o){o={m:r.m,e:0,s:0,c:0,g:0};by.set(r.m,o)}o.e+=r.e;o.s+=r.s;o.c+=r.c;o.g+=r.g}
  let rows=[...by.values()].map(o=>{o.t=o.e+o.s+o.c+o.g;o.p=o.t?o.e/o.t*100:0;return o});
  if(H.sort==='lines')rows.sort((a,b)=>b.t-a.t);else if(H.sort==='low')rows=rows.sort((a,b)=>a.p-b.p);else rows.sort((a,b)=>b.s-a.s);
  const total=rows.length,show=H.all?rows:rows.slice(0,8);
  $('#matList').innerHTML=show.map((o,n)=>'<button class="mrow'+(H.m===o.m?' on':'')+'" data-m="'+o.m+'"><span class="nm">'+esc(MAT[o.m][1])+'<small>'+esc(MAT[o.m][0])+' · '+fmt(o.s)+' sem saldo</small></span>'+segBar(o,n*40)+'<span class="pc">'+fp(o.p,0)+'<small>'+fmt(o.t)+'</small></span></button>').join('')+(total>8?'<button class="more" id="mMore">'+(H.all?'Mostrar menos':'Mostrar todos ('+total+')')+'</button>':'')+(total===0?'<div style="padding:24px;text-align:center;color:var(--ink-3)">Sem registros neste recorte.</div>':'');
}
$('#matList').addEventListener('click',e=>{
  if(e.target.closest('#mMore')){H.all=!H.all;renderMats();return}
  const b=e.target.closest('.mrow');if(!b)return;const m=+b.dataset.m;setHistMat(H.m===m?-1:m);
});
$('#mSort').addEventListener('click',e=>{const b=e.target.closest('button');if(!b)return;H.sort=b.dataset.s;setSeg('#mSort','data-s',H.sort);renderMats()});

/* ---------- controles segmentados ---------- */
function setSeg(sel,attr,val){
  const seg=$(sel),th=$('.thumb',seg),btn=$$('button',seg).find(b=>b.getAttribute(attr)===val);if(!btn)return;
  $$('button',seg).forEach(b=>b.classList.toggle('on',b===btn));
  th.style.left='0px';th.style.width=btn.offsetWidth+'px';th.style.transform='translateX('+btn.offsetLeft+'px)';
}
$('#gran').addEventListener('click',e=>{const b=e.target.closest('button');if(!b)return;H.gran=b.dataset.g;renderHist(true)});
$('#viewSeg').addEventListener('click',e=>{const b=e.target.closest('button');if(!b)return;H.view=b.dataset.v;renderHist(true)});

/* ---------- calendário e períodos ---------- */
function dayMap(){const m=new Map();for(const r of HIST){if(!inScope(r,false))continue;let o=m.get(r.d);if(!o){o={e:0,t:0};m.set(r.d,o)}o.e+=r.e;o.t+=r.e+r.s+r.c+r.g}return m}
function renderCal(){
  const dm=dayMap(),qs=[...dm.values()].filter(o=>o.t).map(o=>o.e/o.t*100).sort((a,b)=>a-b),qt=[.2,.4,.6,.8].map(f=>qs.length?qs[Math.floor(f*(qs.length-1))]:0),first=dk(C.y,C.m,1),w0=dp(first).w,dim=new Date(Date.UTC(C.y,C.m+1,0)).getUTCDate();
  let h='<div class="ch"><b>'+MESL[C.m]+' '+C.y+'</b><div class="nb2"><button class="ib" data-n="-1" aria-label="Mês anterior">'+ic('chev-l','s')+'</button><button class="ib" data-n="1" aria-label="Próximo mês">'+ic('chev-r','s')+'</button></div></div><div class="cg">';
  ['D','S','T','Q','Q','S','S'].forEach(x=>h+='<span class="w">'+x+'</span>');
  for(let i=0;i<w0;i++)h+='<span class="cd out"></span>';
  for(let d=1;d<=dim;d++){
    const k=dk(C.y,C.m,d),o=dm.get(k),p=o&&o.t?o.e/o.t*100:null,lv=p===null?0:1+qt.filter(x=>p>x).length;
    const fut=k>TODAY;
    h+='<button class="cd'+(o?' has h'+lv:'')+(k===TODAY?' today':'')+'" data-d="'+k+'"'+(fut?' disabled style="opacity:.35;cursor:default"':'')+' title="'+dlabelL(k)+(o?' · '+fp(p,0)+' atendido · '+fmt(o.t)+' linhas':'')+'">'+d+'</button>';
  }
  $('#cal').innerHTML=h+'</div>';paintCal();
}
function paintCal(){
  let lo=H.s,hi=H.e;
  if(C.pick!==null){lo=Math.min(C.pick,C.hov===null?C.pick:C.hov);hi=Math.max(C.pick,C.hov===null?C.pick:C.hov)}
  $$('#cal .cd[data-d]').forEach(b=>{const d=+b.dataset.d;b.classList.toggle('inr',d>=lo&&d<=hi);b.classList.toggle('edge',d===lo||d===hi)});
  $('#calHint').textContent=C.pick!==null?'Escolha a data final':'';
}
$('#cal').addEventListener('click',e=>{
  const n=e.target.closest('[data-n]');
  if(n){C.m+=+n.dataset.n;if(C.m<0){C.m=11;C.y--}if(C.m>11){C.m=0;C.y++}renderCal();return}
  const b=e.target.closest('.cd[data-d]');if(!b||b.disabled)return;const d=+b.dataset.d;
  if(C.pick===null){C.pick=d;C.hov=d;paintCal()}
  else{const a=Math.min(C.pick,d),z=Math.max(C.pick,d);C.pick=null;C.hov=null;setRange(a,z,false)}
});
$('#cal').addEventListener('mouseover',e=>{if(C.pick===null)return;const b=e.target.closest('.cd[data-d]');if(b&&!b.disabled){C.hov=+b.dataset.d;paintCal()}});
const PRESETS=()=>{const p=dp(TODAY);return[
  ['Hoje',TODAY,TODAY],['7 dias',TODAY-6,TODAY],['30 dias',TODAY-29,TODAY],['Este mês',dk(p.y,p.m,1),TODAY],
  ['Mês anterior',dk(p.y,p.m-1,1),dk(p.y,p.m,0)],['Todo o período',H0,TODAY]]};
function renderPresets(){
  $('#presets').innerHTML=PRESETS().map((p,i)=>'<button class="chip'+(H.s===p[1]&&H.e===p[2]?' on':'')+'" data-p="'+i+'">'+p[0]+'</button>').join('');
}
$('#presets').addEventListener('click',e=>{const b=e.target.closest('.chip');if(!b)return;const p=PRESETS()[+b.dataset.p];setRange(p[1],p[2],true)});
function setRange(a,b,jump){
  H.s=a;H.e=b;H.gran='auto';C.pick=null;C.hov=null;
  focusCal();
  renderHist(true);
}

/* ---------- filtros ---------- */
function setHistArea(a){H.a=a;H.all=false;renderHist(true)}
function setHistMat(m){H.m=m;H.material='';H.materialExato=false;const input=$('#mq');if(input)input.value='';if(typeof atualizarLimpezaBusca==='function')atualizarLimpezaBusca();renderHist(true)}
function renderRailHist(){
  const dias=new Set(HIST.filter(r=>inScope(r,true)).map(r=>r.d));
  $('#hSub').textContent=(H.e-H.s+1)+' dias corridos · '+dias.size+' com registro'+(H.material?' · MATERIAL '+H.material:H.m>=0?' · '+MAT[H.m][1]:'')+(H.pep?' · PEP '+H.pep:'')+(H.obra?' · '+H.obra:'');
  $('#mchip').innerHTML=H.m>=0?'<div class="mchip"><span title="'+esc(MAT[H.m][1])+'">'+esc(MAT[H.m][1])+'</span><button aria-label="Remover filtro de material">'+ic('x','xs')+'</button></div>':'';
  const x=$('#mchip button');if(x)x.onclick=()=>{H.material='';H.materialExato=false;H.m=-1;$('#mq').value='';if(typeof atualizarLimpezaBusca==='function')atualizarLimpezaBusca();renderHist(true)};
}
$('#btnExport').addEventListener('click',()=>exportarHistorico());

/* ---------- render geral do histórico ---------- */
function renderHist(grow){
  closePops();
  const g=effGran(),B=bucketize(HIST.filter(r=>inScope(r,true)),g);
  const same=H.s===H.e,ps=dp(H.s),pe=dp(H.e);
  $('#hTitle').textContent=same?dlabelL(H.s):(ps.d+' '+MES[ps.m]+(ps.y!==pe.y?' '+ps.y:'')+' – '+pe.d+' '+MES[pe.m]+' '+pe.y);
  const days=new Set();HIST.forEach(r=>{if(r.d>=H.s&&r.d<=H.e&&inScope(r,false))days.add(r.d)});
  $('#hSub').textContent=(H.e-H.s+1)+' dias corridos · '+days.size+' com registro'+(H.material?' · MATERIAL '+H.material:H.m>=0?' · '+MAT[H.m][1]:'')+(H.pep?' · PEP '+H.pep:'')+(H.obra?' · '+H.obra:'');
  renderPresets();renderRailHist();if(typeof atualizarLimpezaBusca==='function')atualizarLimpezaBusca();renderCal();renderTiles(B);renderLegend();
  setSeg('#gran','data-g',g);setSeg('#viewSeg','data-v',H.view);setSeg('#mSort','data-s',H.sort);
  const tb=H.view==='table';$('#cwrap').style.display=tb?'none':'';$('#dtw').style.display=tb?'':'none';$('#lgd').style.visibility=tb?'hidden':'';
  if(tb)renderTable();else renderChart(grow);
  renderMats();renderDetalhes();
  histStale=false;
}
