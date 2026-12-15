
'use strict';
let bancoAbas = {}, moduloAtivo = 'SHRPNT', filtroStatusRapido = '';
function lerObjetoLocal(chave) {
  try {
    const valor = JSON.parse(localStorage.getItem(chave) || '{}');
    return valor && typeof valor === 'object' && !Array.isArray(valor) ? valor : {};
  } catch (_) {
    return {};
  }
}
const CHAVE_PAINEL_VALIDAR = 'eqtl_validar_painel_v5';
// Migração única: reabre a lateral de VALIDAR após as atualizações anteriores
// que deixaram essa página gravada como recolhida. O usuário pode recolhê-la
// novamente depois, e a nova preferência será preservada nas próximas aberturas.
try {
  if (localStorage.getItem('eqtl_validar_painel_migracao_v5') !== '1') {
    localStorage.setItem(CHAVE_PAINEL_VALIDAR, '1');
    localStorage.setItem('eqtl_validar_painel_migracao_v5', '1');
  }
} catch (_) {}
let filtrosListaPorModulo = lerObjetoLocal('solicitacao_filtros_colunas_v2');
let buscaFiltroMenu = ''; let colunaFiltroMenuAberta = null;
let selecaoCelulas = null, arrastandoSelecao = false, colunaFiltroCorAberta = null;
const filtrosCorPorModulo = lerObjetoLocal('solicitacao_filtros_cor_v2');
const escaparHTML = esc;
const nomesModulos = {MB52:'Estoque MB52', CN52N:'Componentes CN52N', ZMM:'Relatórios ZMM'};
let revisao = '', ultimaEscrita = Promise.resolve(), operacoes = 0;
let cadastrosSHRPNT = {empreiteiras:[],regionais_parceiras:[]};

function normalizar(v) {
  return String(v ?? '').normalize('NFD').replace(/[\u0300-\u036f]/g, '').trim().toUpperCase();
}
function classificarStatus(v) {
  const s = normalizar(v);
  if (s === 'ENCAMINHAR') return 'en';
  if (s === 'ANALISAR') return 'partial';
  if (s === 'SEM SALDO') return 'sa';
  if (s.startsWith('CANCELAD')) return 'ca';
  return 'ag';
}
function indiceStatus(cab) { return cab.findIndex(c => normalizar(c) === 'STATUS'); }
function badgeStatusHTML(v) {
  const k = classificarStatus(v);
  const classe = k;
  return '<span class="pill '+classe+'">'+ic(STI[k],'xs')+esc(v)+'</span>';
}
function painelTabela() { return cur === 'shrpnt' || Object.hasOwn(nomesModulos,cur); }
function tbodyVazio() { $('#thead').replaceChildren(); $('#tbody').replaceChildren(); }
function indicesVisiveis() { return $$('#tbody tr[data-row-index]').map(tr=>Number(tr.dataset.rowIndex)); }
function celulaEhStatus(td) {
  return moduloAtivo==='SHRPNT' && Number(td.dataset.col)===indiceStatus(bancoAbas.SHRPNT.cabecalhos);
}

function requisicaoEdicao(url, opcoes) {
  const enviar = async () => {
    if (!revisao) throw new Error('Recarregue a página para sincronizar a sessão.');
    const resposta = await fetch(url, {...opcoes,headers:{...opcoes.headers,'X-Revisao':revisao}});
    if (resposta.ok) revisao=resposta.headers.get('X-Revisao') || revisao;
    return resposta;
  };
  const operacao=ultimaEscrita.then(enviar);
  ultimaEscrita=operacao.catch(()=>{});
  return operacao;
}
async function api(url, dados) {
  const resposta=dados===undefined ? await fetch(url,{cache:'no-store'}) :
    await requisicaoEdicao(url,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(dados)});
  if (!(resposta.headers.get('content-type')||'').includes('application/json'))
    throw new Error('O servidor não conseguiu concluir a operação. Confira a janela do servidor.');
  const resultado=await resposta.json();
  if (!resposta.ok) throw new Error(resultado.erro || 'Falha ao executar a operação.');
  return resultado;
}
async function executar(titulo, fn) {
  if (operacoes) return;
  operacoes++;
  $('#waitTitle').textContent=titulo;
  $('#waitOverlay').hidden=false;
  try { return await fn(); }
  catch (erro) { alert(titulo+'\n\n'+erro.message); }
  finally { operacoes--; $('#waitOverlay').hidden=true; }
}
async function lerEstado() {
  const res=await fetch('/atendimento/estado',{cache:'no-store'});
  if (!res.ok) throw new Error('Não foi possível carregar a sessão.');
  const tabelas=await res.json();
  revisao=res.headers.get('X-Revisao');
  for(const [k,v] of Object.entries(tabelas)) bancoAbas[k.toUpperCase()]=v;
  cadastrosSHRPNT=await api('/shrpnt/cadastros');
  sincronizarIndicadores();
}
function sincronizarIndicadores() {
  const d=bancoAbas.SHRPNT;
  const i=indiceStatus(d.cabecalhos);
  S.area=AREAS.findIndex(a=>a.n===d.area);
  S.rows=d.linhas.map((linha,n)=>({linha,st:classificarStatus(linha[i]),val:d.validacoes?.[n]})).filter(r=>r.linha.some((v,j)=>j!==i && normalizar(d.cabecalhos[j])!=='AREA' && normalizar(d.cabecalhos[j])!=='QTD ATENDIDA' && String(v??'').trim()!=='' )).map(({st,val})=>({st,val}));
  S.stage=!S.rows.length?0:(d.validacao_inicio>=0?2:1);
  S.updated=d.atualizado_em?hhmm(new Date(d.atualizado_em)):hhmm();
  S.dirty=!!d.alterado;
  S.savedAt=d.salvo_em?hhmm(new Date(d.salvo_em)):null;
}
function edicaoAplicada(dataset, preservarSaldo=false) {
  if(dataset===bancoAbas.SHRPNT){
    dataset.alterado=true; if(!preservarSaldo) dataset.saldo_analisado=false; dataset.atualizado_em=new Date().toISOString(); sincronizarIndicadores(); renderRail(false); renderSave();
  }
}
function linhasPreenchidasSHRPNT(){
  const d=bancoAbas.SHRPNT;
  if(!d?.linhas?.length)return [];
  const ignorar=new Set(['AREA','VALIDOU','STATUS','QTD ATENDIDA']);
  return d.linhas.filter(linha=>(linha||[]).some((valor,i)=>
    !ignorar.has(normalizar(d.cabecalhos?.[i]).replace('?',''))&&String(valor??'').trim()!==''
  ));
}
function renderSave() {
  const total=linhasPreenchidasSHRPNT().length,btn=$('#btnSave');
  btn.disabled=!total||S.saving;
  btn.classList.toggle('saved',!!S.savedAt&&!S.dirty);
  btn.dataset.tip=total?'Salvar todas as linhas no histórico':'Não há linhas para salvar';
  $('#nbDirty').classList.toggle('show',S.dirty);
}
async function salvarHistoricoCompleto(){
  const total=linhasPreenchidasSHRPNT().length;
  if(!total)return toast('Sem linhas','Insira dados na tabela antes de salvar.');
  if(!confirm('Salvar todas as '+total+' linhas da tabela VALIDAR no histórico?'))return;
  await executar('Salvando histórico…',async()=>{
    const res=await api('/historico/salvar',{});
    await lerEstado();
    closePops();reiniciarFiltros();mostrarTabela();
    toast('Histórico salvo',fmt(res.salvas)+' linhas gravadas. A tabela foi limpa.');
    await carregarHistorico();renderHstat();
  });
}
function atualizarFiltroVisivel(){
  const filtrosLista=filtrosListaPorModulo[moduloAtivo]||{};
  const ativo=$('#q').value || filtroStatusRapido || Object.keys(filtrosLista).some(k=>(filtrosLista[k]||[]).length) || Object.keys(filtrosCorPorModulo[moduloAtivo]||{}).length;
  $('#clearFilters').hidden=!ativo; $('#btnCF').classList.toggle('on',!!ativo);
  $('#chipSlot').innerHTML=filtroStatusRapido?'<button class="chip on" id="chipX">'+esc(STL[filtroStatusRapido])+' ×</button>':'';
  if($('#chipX')) $('#chipX').onclick=()=>filtrarStatus('');
}
function filtrarStatus(k){
  filtroStatusRapido=filtroStatusRapido===k?'':k;
  S.filter=filtroStatusRapido;
  aplicarFiltrosTabela();atualizarFiltroVisivel();updateLedger();
}
function mostrarTabela() {
  const principal=cur==='shrpnt', d=bancoAbas[moduloAtivo];
  $('#modoTabela').hidden=!principal||!d.linhas.length;
  $('#modoTabela').textContent=tabelaCompleta?'Exibir resumo':'Todas as colunas';
  $('#workRail').hidden=!principal; $('#moduleRail').hidden=principal;
  // O painel lateral pode ser recolhido somente em VALIDAR. Nos demais módulos,
  // a área vinculada deve permanecer visível, sem apagar a preferência de VALIDAR.
  $('#alternarPainel').hidden=!principal;
  let painelFechado=false;
  if(principal){try{painelFechado=localStorage.getItem(CHAVE_PAINEL_VALIDAR)==='0'}catch{}}
  painelRecolhido(painelFechado,false);
  $('#btnSave').hidden=!principal; $('#btnSend').hidden=!principal; if($('#btnImport'))$('#btnImport').hidden=true; $('#btnSync').hidden=true;
  $('#btnSap').hidden=!principal&&!['MB52','CN52N'].includes(cur);
  $('#btnSaldo').hidden=!principal&&cur!=='MB52';
  $('#areaBtn').disabled=!principal;
  $('#empty h3').textContent=principal?'Selecione uma área':'Sem registros em '+moduloAtivo;
  const ajuda={MB52:'Execute a extração de estoque no SAP.',CN52N:'Execute a validação das demandas da página VALIDAR no SAP.',
              ZMM:'Os registros do módulo aparecem nesta tabela.'};
  $('#empty p').textContent=principal?'Selecione a primeira célula e cole os dados do Excel. A grade criará automaticamente as linhas necessárias.':ajuda[cur];
  $('#q').placeholder=principal?'Buscar material, reserva, PEP…':'Buscar no módulo…';
  $('#tfR').textContent='Duplo clique para editar · Ctrl+C / Ctrl+V · Ctrl+D';
  renderRail(false);renderSave();
  if(!principal){
    $('#areaName').textContent=nomesModulos[cur];
    $('#areaSub').textContent=fmt(d.linhas.length)+' linhas';
    $('#areaBubble').className='bubble';
    $('#areaBubble').innerHTML=ic(({MB52:'stock-stack',CN52N:'list',ZMM:'chart',})[cur],'l');
    $('#moduleRail').innerHTML='<div class="rsec">Área vinculada à validação</div><strong>'+esc(bancoAbas.SHRPNT.area||'Nenhuma área')+'</strong>';
  }
  construirCabecalhoEFiltrar();atualizarFiltroVisivel();
}
function reiniciarFiltros() {
  selecaoCelulas=null;arrastandoSelecao=false;
  // Os filtros são mantidos ao navegar entre páginas.
}
function limparTodosFiltros(){
  filtroStatusRapido=''; S.filter=''; $('#q').value='';
  delete filtrosListaPorModulo[moduloAtivo]; delete filtrosCorPorModulo[moduloAtivo];
  localStorage.setItem('solicitacao_filtros_colunas_v2',JSON.stringify(filtrosListaPorModulo));
  localStorage.setItem('solicitacao_filtros_cor_v2',JSON.stringify(filtrosCorPorModulo));
  fecharFiltroLista(); mostrarTabela();
}
function moveLens() {
  const b=$('.nv.on'); if(b) $('#lens').style.setProperty('--y',b.offsetTop+'px');
}
const PAGINA_DESTINO = Object.freeze({
  shrpnt:'pg-shrpnt', MB52:'pg-shrpnt', CN52N:'pg-shrpnt', ZMM:'pg-shrpnt',
  hist:'pg-hist', BASE:'pg-base'
});
function mostrarPagina(destino){
  const id=PAGINA_DESTINO[destino];
  if(!id){console.error('Destino de navegação não mapeado:',destino);return false;}
  closePops();cur=destino;
  $$('.page').forEach(p=>{const on=p.id===id;p.classList.toggle('is-active',on);p.inert=!on;});
  $$('.nv').forEach(b=>{b.classList.toggle('on',b.dataset.go===destino);b.setAttribute('aria-current',b.dataset.go===destino?'page':'false')});
  moveLens();
  if(painelTabela()){
    moduloAtivo=cur==='shrpnt'?'SHRPNT':cur;
    reiniciarFiltros();mostrarTabela();
  }else selecaoCelulas=null;
  return true;
}
async function navegar(destino){
  mostrarPagina(destino);
  if(destino==='hist') await executar('Lendo o histórico…',async()=>{
    await carregarHistorico();
    setRange(TODAY,TODAY,false);
  });
  if(destino==='BASE') await carregarAgenda();
}
function confirmarTroca(){
  return !bancoAbas.SHRPNT.alterado || confirm('O lote em VALIDAR contém alterações ainda não salvas no histórico. Substituir esse lote?');
}
function dialogo(titulo, corpo) {
  closePops();$('#operationTitle').textContent=titulo;$('#operationBody').innerHTML=corpo;
  if(!$('#operation').open) $('#operation').showModal();
}
async function selecionarAreaManual(indice){
  const area=AREAS[indice]?.n;if(!area)return;
  if((bancoAbas.SHRPNT?.alterado || bancoAbas.SHRPNT?.linhas?.length) && !confirm('Trocar a área e descartar os dados desta sessão?'))return;
  await executar('Preparando '+area+'…',async()=>{
    await api('/shrpnt/selecionar-area',{area});await lerEstado();mostrarPagina('shrpnt');
    toast('Área selecionada',area+' · preenchimento manual');
  });
}

function abrirSAP(padrao='CN52N'){
  const icones={MB52:'stock-stack',CN52N:'list'};
  dialogo('Executar no SAP','<div class="sap-launchers">'+['MB52','CN52N'].map(k=>'<button type="button" data-sap="'+k+'" class="sap-launcher'+(k===padrao?' is-current':'')+'"><span class="sap-launcher-icon">'+ic(icones[k],'l')+'</span><span class="sap-launcher-label">'+k+'</span></button>').join('')+'</div>');
  $$('[data-sap]').forEach(b=>b.onclick=()=>{
    const k=b.dataset.sap;$('#operation').close();executar('Executando '+k+' no SAP…',async()=>{
      const d=await api(k==='CN52N'?'/cn52n_fiori':'/mb52_fiori',{});
      await lerEstado();mostrarPagina(k==='CN52N'?'shrpnt':'MB52');toast(k+' concluída',fmt(d.total)+' linhas');
      if(k==='MB52' && bancoAbas.SHRPNT.linhas.length) abrirSaldo();
    });
  });
}
function abrirSaldo(){
  const icones={livre:'package-check',pep:'layers'};
  const nomes={livre:'SALDO LIVRE',pep:'SALDO PEP'};
  dialogo('Analisar saldo','<div class="sap-launchers saldo-launchers">'+['livre','pep'].map(k=>'<button type="button" data-saldo="'+k+'" class="sap-launcher"><span class="sap-launcher-icon">'+ic(icones[k],'l')+'</span><span class="sap-launcher-label">'+nomes[k]+'</span></button>').join('')+'</div>');
  $$('[data-saldo]').forEach(b=>b.onclick=()=>{
    $('#operation').close();
    executar('Analisando saldo…',async()=>{
      const body=b.dataset.saldo==='pep'&&cur==='shrpnt'?{linhas_visiveis:indicesVisiveis()}:{ };
      const d=await api('/analise_saldo_'+b.dataset.saldo,body);
      await lerEstado();mostrarPagina('shrpnt');
      toast('Saldo analisado',fmt(d.resumo.atendidas ?? d.resumo.encaminhadas)+' atendidas · '+fmt(d.resumo.parciais)+' parciais · '+fmt(d.resumo.sem_saldo)+' sem saldo');
    });
  });
}
let posicaoSeletor;
function abrirSeletorStatus(td) {
  closePops();
  const pop=$('#popStatus'), d=bancoAbas.SHRPNT, i=+td.dataset.row, j=+td.dataset.col;
  const opcoes=[
    {valor:'ENCAMINHAR',rotulo:'ENCAMINHAR',icone:'send',classe:'en'},
    {valor:'SEM SALDO',rotulo:'SEM SALDO',icone:'boxx',classe:'sa'},
    {valor:'ANALISAR',rotulo:'ANALISAR',icone:'info',classe:'partial'}
  ];
  pop.innerHTML='<div class="hd">Alterar status</div>'+opcoes.map(o=>'<button type="button" class="pi" data-status="'+o.valor+'"><span class="lic l-'+o.classe+'">'+ic(o.icone,'s')+'</span>'+o.rotulo+'</button>').join('');
  $$('[data-status]',pop).forEach(b=>b.onclick=async()=>{
    closePops();const valor=b.dataset.status;
    try {
      const res=await api('/editar_celula',{modulo:'SHRPNT',linha:i,coluna:j,valor});
      d.linhas[i][j]=res.valor;if(res.validacoes)d.validacoes=res.validacoes;
      aplicarFiltrosTabela();edicaoAplicada(d,true);
    }catch(err){alert(err.message)}
  });
  const scroller=$('#tscroll');
  posicaoSeletor=[scroller.scrollTop,scroller.scrollLeft];
  pop.classList.add('open');placePop(pop,td.getBoundingClientRect(),false);
}
function abrirSalvamento(){
  closePops();const c=counts(), total=c.t-c.ag;
  if(!total)return;
  const cores={en:'enc',sa:'sem',ca:'can',ag:'ag'};
  const chaves=['en','sa','ca','ag'];
  $('#sheet').innerHTML='<h3>Salvar atendimento</h3><p class="sub">'+esc(bancoAbas.SHRPNT.area)+' · '+dlabelL(TODAY)+'</p><div class="bar">'+
    chaves.filter(k=>c[k]).map(k=>'<i style="flex:'+c[k]+';background:var(--'+cores[k]+')"></i>').join('')+'</div><div class="lines">'+chaves.map(k=>'<div><span class="sw" style="--c:var(--'+cores[k]+')"></span>'+STL[k]+'<b>'+c[k]+'</b></div>').join('')+
    '</div><div class="note">'+ic('info','s')+'<span>As linhas concluídas serão gravadas no histórico de solicitação.</span></div><div class="acts"><button class="btn ghost" id="cancelSave">Cancelar</button><button class="btn pri" id="confirmSave">Salvar '+total+(total===1?' linha':' linhas')+'</button></div>';
  const rect=$('#btnSave').getBoundingClientRect();
  $('#sheet').style.top=Math.min(rect.bottom+10,innerHeight-270)+'px';
  $('#sheet').classList.add('open');$('#cancelSave').onclick=closePops;
  $('#confirmSave').onclick=()=>executar('Salvando o atendimento…',async()=>{
    const res=await api('/historico/salvar',{});
    bancoAbas.SHRPNT.salvo_em=res.salvo_em;bancoAbas.SHRPNT.alterado=false;
    sincronizarIndicadores();closePops();renderSave();
    toast('Solicitação salva',fmt(res.salvas)+' concluídas · '+fmt(res.pendentes)+' aguardando');
    await carregarHistorico();renderHstat();
  });
}
function limparModulo(){
  if(!bancoAbas[moduloAtivo].linhas.length)return;
  if(!confirm('Limpar os dados de '+moduloAtivo+' da sessão atual?'))return;
  executar('Limpando o módulo…',async()=>{await api('/atendimento/limpar',{modulo:moduloAtivo});await lerEstado();mostrarPagina(cur)});
}
async function enviarSHRPNT(){
  const d=bancoAbas.SHRPNT;
  const inicio=d.cabecalhos.findIndex(c=>normalizar(c)==='PEP');
  const fim=d.cabecalhos.findIndex(c=>normalizar(c)==='AREA');
  if(inicio<0||fim<inicio){toast('Estrutura inválida','Não foi possível localizar PEP e AREA.');return}
  const linhas=indicesVisiveis().map(i=>(d.linhas[i]||[]).slice(inicio,fim+1))
    .filter(linha=>linha.some(v=>String(v??'').trim()!==''));
  if(!linhas.length){toast('Nenhuma linha visível','Aplique ou remova os filtros e tente novamente.');return}
  await executar('Enviando para o SharePoint…',async()=>{
    const r=await api('/shrpnt/enviar',{linhas});
    toast('Envio concluído',fmt(r.total)+' linha(s) encaminhada(s) para AT/OBRAS.');
  });
}

function atualizarOneDrive(){
  const linhas=indicesVisiveis();
  if(!linhas.length){toast('Nenhuma linha visível para atualizar');return}
  executar('Atualizando o arquivo do OneDrive…',async()=>{
    const r=await api('/atualizar_onedrive',{linhas_visiveis:linhas});
    toast('Arquivo atualizado',r.total+' registros · '+r.aba+' · Execute o fluxo manual no Power Automate.');
  });
}
$$('.nv').forEach(b=>b.onclick=()=>navegar(b.dataset.go));
$$('[data-jump]').forEach(b=>b.onclick=()=>navegar(b.dataset.jump));
$('#hstat').onclick=()=>{H.a=S.area;H.m=-1;navegar('hist')};

$('#areaBtn').onclick=e=>areaMenu(e.currentTarget,'manual');
if($('#btnImport'))$('#btnImport').onclick=()=>{};
if($('#btnAddRow')) $('#btnAddRow').remove();

$('#btnSap').onclick=()=>abrirSAP(cur==='MB52'?'MB52':'CN52N');$('#btnSaldo').onclick=abrirSaldo;
$('#btnSave').onclick=salvarHistoricoCompleto;$('#btnSend').onclick=enviarSHRPNT;$('#btnSync').onclick=()=>{};$('#btnClear').onclick=limparModulo;
$('#btnCF').onclick=limparTodosFiltros;
$('#clearFilters').onclick=limparTodosFiltros;
$('#q').oninput=()=>{aplicarFiltrosTabela();atualizarFiltroVisivel()};
$('#ledger').onclick=e=>{const b=e.target.closest('.lrow');if(b)filtrarStatus(b.dataset.f)};
$('#tscroll').onscroll=e=>{
  if(posicaoSeletor && (Math.abs(e.target.scrollTop-posicaoSeletor[0])>2 || Math.abs(e.target.scrollLeft-posicaoSeletor[1])>2)) $('#popStatus').classList.remove('open');
};
document.addEventListener('pointerdown',e=>{if(!e.target.closest('.pop,.sheet,.areabtn,#btnSave,.cell-status,.color-filter-trigger,.validou-trigger,.cadastro-trigger')) closePops()});
document.addEventListener('keydown',e=>{
  if(e.key==='Escape')closePops();
  if((e.ctrlKey||e.metaKey)&&e.key.toLowerCase()==='k'){
    const input=cur==='hist'?$('#mq'):painelTabela()?$('#q'):null;
    if(input){e.preventDefault();input.focus();input.select()}
  }
});
addEventListener('resize',moveLens);

$('#modoTabela').onclick=()=>{
  tabelaCompleta=!tabelaCompleta;
  selecaoCelulas=null;
  const filtros=new Map($$('#thead input').map(i=>[i.dataset.col,i.value]));
  mostrarTabela();
  $$('#thead input').forEach(i=>{i.value=filtros.get(i.dataset.col)||''});
  aplicarFiltrosTabela();
};

function painelRecolhido(recolhido, persistir=true) {
  $('#pg-shrpnt').classList.toggle('recolhido',recolhido);
  $('#alternarPainel').textContent=recolhido?'Mostrar painel':'Recolher painel';
  $('#alternarPainel').setAttribute('aria-pressed',String(recolhido));
  if(persistir){try{localStorage.setItem(CHAVE_PAINEL_VALIDAR,recolhido?'0':'1')}catch{}}
}
$('#alternarPainel').onclick=()=>painelRecolhido(!$('#pg-shrpnt').classList.contains('recolhido'));
// A preferência antiga eqtl_v3_painel é intencionalmente ignorada: a atualização
// começa com a lateral de VALIDAR aberta. A preferência nova só vale após ação explícita.
