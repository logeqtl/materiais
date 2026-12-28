/* ================= utilidades ================= */
const $=(s,r=document)=>r.querySelector(s), $$=(s,r=document)=>Array.from(r.querySelectorAll(s));
const reduce=matchMedia('(prefers-reduced-motion: reduce)').matches;
const nf=new Intl.NumberFormat('pt-BR');
const fmt=n=>nf.format(Math.round(n));
const fp=(v,d=1)=>v.toFixed(d).replace('.',',')+'%';
const MES=['jan','fev','mar','abr','mai','jun','jul','ago','set','out','nov','dez'];
const MESL=['janeiro','fevereiro','março','abril','maio','junho','julho','agosto','setembro','outubro','novembro','dezembro'];
const DSEM=['dom','seg','ter','qua','qui','sex','sáb'];
const dk=(y,m,d)=>Math.round(Date.UTC(y,m,d)/864e5);
const dp=k=>{const t=new Date(k*864e5);return{y:t.getUTCFullYear(),m:t.getUTCMonth(),d:t.getUTCDate(),w:t.getUTCDay()}};
const pad=(n,l=2)=>String(n).padStart(l,'0');
const dlabel=k=>{const p=dp(k);return p.d+' '+MES[p.m]};
const dlabelL=k=>{const p=dp(k);return DSEM[p.w]+', '+pad(p.d)+' '+MES[p.m]+' '+p.y};
const agora = new Date();
let TODAY=dk(agora.getFullYear(), agora.getMonth(), agora.getDate()), H0=TODAY;
const ic=(n,c)=>'<svg class="ic'+(n==='stock-stack'?' ic-stock-thin':'')+(c?' '+c:'')+'"><use href="#i-'+n+'"/></svg>';
const esc=s=>String(s).replace(/[&<>"]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));
const clamp=(v,a,b)=>Math.max(a,Math.min(b,v));
const AREAS=[
  {n:'SUBESTAÇÃO',ic:'a0'},{n:'LD',ic:'a1'},{n:'AUTOMAÇÃO AT',ic:'a2'},{n:'MANUTENÇÃO AT',ic:'a3'},{n:'AUT. REGIONAIS',ic:'a4'}
];
const MAT=[];
let HIST=[], cur='shrpnt';
const REGRAS=['Status','Diag. rede','D/C','Tipo mov.','Permitido mov.','Qtd. reserva','Recebedor','Pt. descarga','Depósito','Lote'];
const STL={ag:'Aguardando análise',en:'Encaminhada - MRO',sa:'Sem saldo',ca:'Cancelado'};
const STI={ag:'clock',en:'send',sa:'boxx',ca:'ban',partial:'info'};

/* ================= estado da tela VALIDAR ================= */
const S={stage:0,area:-1,rows:[],filter:'',q:'',cf:{},showCF:false,dirty:false,savedAt:null,saving:false,cnOpen:false,updated:'',sel:-1};
const hhmm=(d=new Date())=>pad(d.getHours())+':'+pad(d.getMinutes());
function counts(){const c={t:S.rows.length,en:0,sa:0,ca:0,ag:0};for(const r of S.rows){const k=r.st==='partial'?'ag':r.st;if(Object.prototype.hasOwnProperty.call(c,k)&&k!=='t')c[k]++;}return c}
/* ---------- contagem animada (acelera e assenta) ---------- */
const shown=new WeakMap();
function countTo(el,to,dur=1000){
  const from=shown.get(el)||0; shown.set(el,to); cancelAnimationFrame(el._r);
  if(reduce||from===to){el.textContent=fmt(to);return}
  const t0=performance.now();
  const step=now=>{const p=clamp((now-t0)/dur,0,1);const e=p<.5?8*p*p*p*p:1-Math.pow(-2*p+2,4)/2;el.textContent=fmt(from+(to-from)*e);if(p<1)el._r=requestAnimationFrame(step)};
  el._r=requestAnimationFrame(step);
}

/* ---------- mostrador analógico ---------- */
const dial={v:0,vel:0,target:0,from:0,raf:0};
(function buildTicks(){
  const pt=(r,th)=>[150+r*Math.sin(th),138-r*Math.cos(th)];
  let h='';
  for(let p=0;p<=100;p+=5){
    const th=(-110+2.2*p)*Math.PI/180, maj=p%10===0, a=pt(101,th), b=pt(maj?88:94,th);
    h+='<line class="d-tick'+(maj?' m':'')+'" x1="'+a[0].toFixed(1)+'" y1="'+a[1].toFixed(1)+'" x2="'+b[0].toFixed(1)+'" y2="'+b[1].toFixed(1)+'" stroke-width="1.6" stroke-linecap="round"/>';
  }
  [0,25,50,75,100].forEach(p=>{const th=(-110+2.2*p)*Math.PI/180,q=pt(130,th);h+='<text class="d-lbl" x="'+q[0].toFixed(1)+'" y="'+q[1].toFixed(1)+'">'+p+'</text>'});
  $('#ticks').innerHTML=h;
})();
function drawDial(){
  const ang=-110+2.2*clamp(dial.v,-3,104);
  $('#needle').setAttribute('transform','rotate('+ang.toFixed(2)+' 150 138)');
  const lo=Math.min(dial.from,dial.target),hi=Math.max(dial.from,dial.target),disp=clamp(dial.v,lo,hi);
  const f=$('#dFill'); f.setAttribute('stroke-dasharray',Math.max(0,disp).toFixed(2)+' 100'); f.style.opacity=disp<.4?0:1;
  $('#dNum').firstChild.nodeValue=disp.toFixed(1).replace('.',',');
}
function dialTo(t,instant){
  dial.from=dial.v; dial.target=t;
  if(reduce||instant){dial.v=t;dial.vel=0;drawDial();return}
  if(dial.raf)return;
  let last=performance.now();
  const step=now=>{
    const dt=Math.min(.034,(now-last)/1000);last=now;
    const K=24,C=6.6,n=Math.max(1,Math.ceil(dt/.004)),h=dt/n;
    for(let i=0;i<n;i++){const a=K*(dial.target-dial.v)-C*dial.vel;dial.vel+=a*h;dial.v+=dial.vel*h}
    drawDial();
    if(Math.abs(dial.target-dial.v)<.03&&Math.abs(dial.vel)<.15){dial.v=dial.target;dial.vel=0;drawDial();dial.raf=0;return}
    dial.raf=requestAnimationFrame(step);
  };
  dial.raf=requestAnimationFrame(step);
}

/* ---------- painel lateral ---------- */
const LROWS=[['tot','Quantidade de linhas','list',''],['en','Atendidas','send','en'],['sa','Sem saldo','boxx','sa'],['ca','Cancelado','ban','ca'],['ag','Aguardando análise','clock','ag']];
$('#ledger').innerHTML=LROWS.map(r=>'<button class="lrow l-'+r[0]+'" data-f="'+r[3]+'" aria-pressed="false"><span class="lic">'+ic(r[2],'s')+'</span><span class="lname">'+r[1]+'</span><span class="lnum">0</span><span class="lmeter"><i></i></span></button>').join('');
function resetLedger(){$$('#ledger .lrow').forEach(b=>{const n=$('.lnum',b);cancelAnimationFrame(n._r);shown.set(n,0);n.textContent='0';const i=$('.lmeter i',b);i.style.transition='none';i.style.width='0';void i.offsetWidth;i.style.transition=''})}
function updateLedger(){
  const c=counts();
  $$('#ledger .lrow').forEach((b,i)=>{
    const k=LROWS[i][0], v=k==='tot'?c.t:c[k], share=c.t?(k==='tot'?100:v/c.t*100):0;
    countTo($('.lnum',b),v,1100);
    const m=$('.lmeter i',b); m.style.transitionDelay=(i*60)+'ms'; m.style.width=share.toFixed(1)+'%';
    b.setAttribute('aria-pressed',String(k!=='tot'&&S.filter===k));
  });
}
function renderAreaHead(){
  const a=S.area,b=$('#areaBubble');
  b.className='bubble'+(a<0?' empty':'');
  b.innerHTML=a<0?'<svg class="ic l"><rect x="4" y="4" width="16" height="16" rx="5" stroke-dasharray="3 3"/></svg>':'<svg class="ic l"><use href="#i-'+AREAS[a].ic+'"/></svg>';
  $('#areaName').textContent=a<0?'Nenhuma área':AREAS[a].n;
  $('#areaSub').textContent=S.stage?('Atualizado às '+S.updated+' · '+dlabel(TODAY)):(a>=0?'Área selecionada · adicione linhas':'Selecione a área para iniciar');
}
function cnStats(){
  const ev=Array(10).fill(0),ok=Array(10).fill(0);let lOk=0,lEv=0;
  for(const r of S.rows){if(!r.val)continue;let all=true,any=false;r.val.slice(0,10).forEach((v,k)=>{if(typeof v!=='boolean')return;ev[k]++;any=true;if(v)ok[k]++;else all=false});if(any){lEv++;if(all)lOk++}}
  // O percentual geral representa linhas totalmente válidas, não a média de células.
  // Uma única reprovação em qualquer regra torna a linha reprovada no resumo.
  return{ev,ok,lOk,lEv,pct:lEv?lOk/lEv*100:0};
}
function renderCN(anim){
  const box=$('#cn');
  if(S.stage<2){
    box.innerHTML='<button class="cnhead" disabled style="cursor:default"><span class="t">Validações CN52N</span><span class="v" style="margin-left:auto">pendente</span></button><div class="cn-empty">Execute a validação no SAP para conferir as 10 regras de cada linha.</div>';
    return;
  }
  const st=cnStats();
  let rules=REGRAS.map((n,k)=>{const p=st.ev[k]?st.ok[k]/st.ev[k]*100:0,col=p>=90?'var(--enc)':p>=75?'var(--ag)':'var(--sem)';
    return '<div class="rule"><div class="r1"><span>'+n+'</span><b>'+Math.round(p)+'%</b></div><div class="m"><i data-w="'+p.toFixed(1)+'" style="background:'+col+'"></i></div></div>'}).join('');
  box.innerHTML='<button class="cnhead" id="cnTog" aria-expanded="'+S.cnOpen+'"><span class="t">Validações CN52N</span><span class="v">'+Math.round(st.pct)+'% válidas</span>'+ic('chev-d','s chev')+'</button><div class="cnbody'+(S.cnOpen?' open':'')+'"><div>'+rules+'<div class="cn-note">'+st.lOk+' de '+st.lEv+' linhas sem divergência</div></div></div>';
  const fill=()=>$$('#cn .m i').forEach((i,n)=>{i.style.transitionDelay=(n*50)+'ms';i.style.width=i.dataset.w+'%'});
  if(S.cnOpen)requestAnimationFrame(()=>requestAnimationFrame(fill));
  $('#cnTog').onclick=()=>{S.cnOpen=!S.cnOpen;$('#cnTog').setAttribute('aria-expanded',S.cnOpen);$('.cnbody',box).classList.toggle('open',S.cnOpen);if(S.cnOpen)requestAnimationFrame(fill);else $$('#cn .m i').forEach(i=>i.style.width='0')};
}
/* faixa de dias salvos */
function weekdaysBack(n){const o=[];let d=TODAY;while(o.length<n){const w=dp(d).w;if(w!==0&&w!==6)o.push(d);d--}return o.reverse()}
const savedDay=(d,a)=>HIST.some(r=>r.d===d&&r.a===a);
function renderHstat(){
  const b=$('#hstat');
  if(S.area<0){b.innerHTML='<span class="ico">'+ic('db','s')+'</span><span class="tx"><b>Histórico</b><span>Importe uma demanda para salvar</span></span>';return}
  const days=weekdaysBack(7), a=S.area;
  const todaySaved=savedDay(TODAY,a);
  let last=null;for(const r of HIST)if(r.a===a&&r.d<TODAY&&(last===null||r.d>last))last=r.d;
  const tx=todaySaved?'<b>Solicitação salva hoje</b><span>Consultar histórico da área</span>':'<b>Sem solicitação hoje</b><span>'+(last?'Último: '+dlabelL(last):'Sem registros')+'</span>';
  const dots='<span class="wk">'+days.map(d=>'<i class="'+(savedDay(d,a)?'ok':'')+'" title="'+dlabelL(d)+(savedDay(d,a)?' · salvo':' · sem registro')+'"></i>').join('')+'</span>';
  b.innerHTML='<span class="ico">'+ic('db','s')+'</span><span class="tx">'+tx+'</span>'+dots;
}
function calcularPercentualAtendimento(dados){
  const cabecalhos=(dados?.cabecalhos||[]).map(normalizar);
  const indiceStatus=cabecalhos.indexOf('STATUS');
  let totalLinhas=0, linhasAtendidas=0;
  if(indiceStatus>=0){
    for(const linha of dados?.linhas||[]){
      const status=normalizar(linha?.[indiceStatus]);
      if(status==='ENCAMINHAR'||status==='ANALISAR'||status==='SEM SALDO'){
        totalLinhas++;
        if(status==='ENCAMINHAR'||status==='ANALISAR') linhasAtendidas++;
      }
    }
  }
  return {
    totalLinhas,
    linhasAtendidas,
    percentual: totalLinhas>0?clamp(linhasAtendidas/totalLinhas*100,0,100):0
  };
}

function renderRail(first){
  renderAreaHead();renderCN();renderHstat();
  const c=counts(), d=bancoAbas.SHRPNT||{};
  const {totalLinhas, linhasAtendidas, percentual:p}=calcularPercentualAtendimento(d);
  // O último resultado continua visível quando a análise de saldo fica pendente.
  // Somente STATUS e o conjunto de linhas classificadas alteram o percentual.
  if(totalLinhas>0){
    $('#dialSub').textContent=!d.saldo_analisado
      ? linhasAtendidas+' de '+totalLinhas+' linhas · percentual preservado; saldo pendente de reanálise'
      : linhasAtendidas+' de '+totalLinhas+' linhas encaminhadas/analisar';
  }else{
    $('#dialSub').textContent=d.saldo_analisado
      ? 'Análise concluída · sem linhas válidas'
      : 'Aguardando análise de saldo';
  }
  if(first){resetLedger();dial.v=0;dial.vel=0;dial.from=0;dial.target=0;cancelAnimationFrame(dial.raf);dial.raf=0;drawDial();setTimeout(()=>{updateLedger();dialTo(p)},420)}
  else{updateLedger();dialTo(p)}
}
let popOwner=null;
function placePop(pop,rect,alignRight){
  pop.style.left='0px';pop.style.top='0px';
  const w=pop.offsetWidth,h=pop.offsetHeight;
  let x=alignRight?rect.right-w:rect.left,y=rect.bottom+8;
  x=clamp(x,12,innerWidth-w-12);if(y+h>innerHeight-12)y=Math.max(12,rect.top-h-8);
  pop.style.left=x+'px';pop.style.top=y+'px';
}
function closePops(){$$('.pop.open,.sheet.open').forEach(p=>{if(p.id==='sheet'&&S.saving)return;p.classList.remove('open')});$$('.areabtn[aria-expanded=true]').forEach(b=>b.setAttribute('aria-expanded','false'));popOwner=null}
function areaMenu(anchor,mode){
  const pop=$('#popArea');
  if(pop.classList.contains('open')&&popOwner===anchor){closePops();return}
  closePops();popOwner=anchor;
  const curA=mode==='hist'?H.a:S.area;
  let h='<div class="hd">'+(mode==='hist'?'Filtrar por área':'Selecionar área de solicitação')+'</div>';
  if(mode==='hist')h+='<button class="pi '+(curA<0?'cur':'')+'" data-a="-1"><span class="lic l-tot">'+ic('grid','s')+'</span>Todas as áreas'+ic('check','s ck')+'</button>';
  h+=AREAS.map((a,i)=>'<button class="pi '+(curA===i?'cur':'')+'" data-a="'+i+'"><span class="lic l-tot">'+ic(a.ic,'s')+'</span>'+a.n+ic('check','s ck')+'</button>').join('');
  pop.innerHTML=h;
  $$('.pi',pop).forEach(b=>b.onclick=()=>{const a=+b.dataset.a;closePops();if(mode==='hist')setHistArea(a);else selecionarAreaManual(a)});
  const r=anchor.getBoundingClientRect();placePop(pop,r,false);
  requestAnimationFrame(()=>pop.classList.add('open'));
  if(anchor.classList.contains('areabtn'))anchor.setAttribute('aria-expanded','true');
}
function toast(t,s){const el=$('#toast');el.innerHTML='<span class="ok">'+ic('check','s')+'</span><span>'+esc(t)+(s?'<small>'+esc(s)+'</small>':'')+'</span>';el.classList.add('show');clearTimeout(el._t);el._t=setTimeout(()=>el.classList.remove('show'),3600)}

// Confirmações e avisos próprios do aplicativo. Evita window.confirm/alert,
// que são dispensados automaticamente pelo Playwright quando não há listener.
let _confirmacaoAtiva = null;
function confirmarAcao(mensagem, titulo='Confirmar ação', textoConfirmar='Confirmar') {
  return new Promise(resolve => {
    const dialogo = document.getElementById('confirmActionDialog');
    if (!dialogo) {
      console.error('Modal de confirmação não encontrado:', mensagem);
      toast('Confirmação indisponível', 'Recarregue o painel antes de repetir a ação.');
      resolve(false);
      return;
    }
    if (_confirmacaoAtiva) _confirmacaoAtiva(false);
    const tituloEl = document.getElementById('confirmActionTitle');
    const mensagemEl = document.getElementById('confirmActionMessage');
    const aceitar = document.getElementById('confirmActionAccept');
    const cancelar = document.getElementById('confirmActionCancel');
    if (tituloEl) tituloEl.textContent = titulo;
    if (mensagemEl) mensagemEl.textContent = mensagem;
    if (aceitar) aceitar.textContent = textoConfirmar;

    let finalizada = false;
    const concluir = valor => {
      if (finalizada) return;
      finalizada = true;
      dialogo.oncancel = null;
      if (dialogo.open) dialogo.close();
      if (_confirmacaoAtiva === concluir) _confirmacaoAtiva = null;
      resolve(!!valor);
    };
    _confirmacaoAtiva = concluir;
    if (aceitar) aceitar.onclick = () => concluir(true);
    if (cancelar) cancelar.onclick = () => concluir(false);
    dialogo.oncancel = evento => { evento.preventDefault(); concluir(false); };
    if (dialogo.open) dialogo.close();
    dialogo.showModal();
    if (cancelar) cancelar.focus();
  });
}
function notificarErro(titulo, detalhe) {
  const mensagem = String(detalhe ?? 'Ocorreu um erro inesperado.');
  console.error(titulo, mensagem);
  if (typeof toast === 'function') toast(titulo, mensagem);
}


/* Alternância de tela cheia controlada pelo usuário */
(()=>{
  const btn=document.getElementById('windowMode');
  if(!btn)return;
  const expandir='<svg class="ic" viewBox="0 0 24 24" aria-hidden="true"><path d="M8 3H3v5M3 3l7 7M16 3h5v5m0-5-7 7M8 21H3v-5m0 5 7-7m6 7h5v-5m0 5-7-7"/></svg>';
  const recolher='<svg class="ic" viewBox="0 0 24 24" aria-hidden="true"><path d="M9 3v6H3M3 9l6-6M15 3v6h6m0-0-6-6M9 21v-6H3m0 0 6 6m6 0v-6h6m0 0-6 6"/></svg>';
  function atualizar(){
    const ativo=!!document.fullscreenElement;
    btn.innerHTML=ativo?recolher:expandir;
    btn.title=ativo?'Recolher tela':'Expandir tela';
    btn.setAttribute('aria-label',btn.title);
  }
  btn.addEventListener('click',async()=>{
    try{
      if(document.fullscreenElement)await document.exitFullscreen();
      else await document.documentElement.requestFullscreen();
    }catch(e){}
    atualizar();
  });
  document.addEventListener('fullscreenchange',atualizar);
  atualizar();
})();
