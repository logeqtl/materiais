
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
const nomesModulos = {MB52:'Estoque MB52', CN52N:'Componentes CN52N', ZMM:'Relatórios ZMM', AJUSTES:'AJUSTES RESERVA'};
let revisao = '', ultimaEscrita = Promise.resolve(), operacoes = 0;
let tarefaAtivaId = null;
let cadastrosSHRPNT = {empreiteiras:[],regionais_parceiras:[]};
let configAjustesReserva = null;
let ajustesQtdAtiva = false;
let ajustesCalendario = {ano:new Date().getFullYear(), mes:new Date().getMonth()};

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
function mostrarCancelarTarefa(taskId) {
  tarefaAtivaId = taskId;
  const botao = document.getElementById('waitCancel');
  if (!botao) return;
  botao.hidden = false;
  botao.disabled = false;
  botao.title = 'Encerrar o processo em execução';
}
function limparCancelarTarefa() {
  tarefaAtivaId = null;
  const botao = document.getElementById('waitCancel');
  if (!botao) return;
  botao.hidden = true;
  botao.disabled = false;
  botao.title = 'Encerrar o processo em execução';
}
async function aguardarTarefa(taskId) {
  mostrarCancelarTarefa(taskId);
  try {
    for (;;) {
      const resposta = await fetch('/task/' + encodeURIComponent(taskId), {cache: 'no-store'});
      let dados = null;
      try { dados = await resposta.json(); } catch (_) {}
      if (!resposta.ok || !dados) {
        throw new Error((dados && dados.erro) || 'Não foi possível consultar o andamento da tarefa.');
      }
      const estado = String(dados.status || '').toLowerCase();
      if (estado === 'done') {
        const resultado = dados.resultado && typeof dados.resultado === 'object' ? dados.resultado : {};
        if (resultado.ok === false || resultado.erro) {
          throw new Error(resultado.erro || 'Falha ao executar a operação.');
        }
        return resultado;
      }
      if (estado === 'error' || estado === 'cancelled') {
        const resultado = dados.resultado && typeof dados.resultado === 'object' ? dados.resultado : {};
        throw new Error(dados.erro || resultado.erro || (estado === 'cancelled'
          ? 'Processo encerrado pelo usuário.' : 'Falha ao executar a operação.'));
      }
      if (typeof dados.mensagem === 'string' && dados.mensagem && dados.mensagem !== 'Cancelado') {
        const titulo = document.getElementById('waitTitle');
        if (titulo) titulo.textContent = dados.mensagem;
      }
      await new Promise(resolver => setTimeout(resolver, 700));
    }
  } finally {
    if (tarefaAtivaId === taskId) limparCancelarTarefa();
  }
}
async function api(url, dados) {
  const resposta=dados===undefined ? await fetch(url,{cache:'no-store'}) :
    await requisicaoEdicao(url,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(dados)});
  if (!(resposta.headers.get('content-type')||'').includes('application/json'))
    throw new Error('O servidor não conseguiu concluir a operação. Confira a janela do servidor.');
  const resultado=await resposta.json();
  if (resposta.status===202 && resultado && resultado.task_id) {
    return await aguardarTarefa(resultado.task_id);
  }
  if (!resposta.ok) throw new Error(resultado.erro || 'Falha ao executar a operação.');
  return resultado;
}
async function executar(titulo, fn) {
  if (operacoes) return;
  operacoes++;
  $('#waitTitle').textContent=titulo;
  limparCancelarTarefa();
  $('#waitOverlay').hidden=false;
  try { return await fn(); }
  catch (erro) { notificarErro(titulo, erro.message); }
  finally { limparCancelarTarefa(); operacoes--; $('#waitOverlay').hidden=true; }
}
const botaoCancelarEspera = document.getElementById('waitCancel');
if (botaoCancelarEspera) {
  botaoCancelarEspera.addEventListener('click', async () => {
    const taskId = tarefaAtivaId;
    if (!taskId || botaoCancelarEspera.disabled) return;
    botaoCancelarEspera.disabled = true;
    const titulo = document.getElementById('waitTitle');
    const tituloAnterior = titulo ? titulo.textContent : '';
    if (titulo) titulo.textContent = 'Encerrando o processo...';
    try {
      const resposta = await fetch('/task/' + encodeURIComponent(taskId) + '/cancelar', {method: 'POST'});
      const dados = await resposta.json().catch(() => ({}));
      if (!resposta.ok || dados.ok === false) {
        if (tarefaAtivaId === taskId) {
          botaoCancelarEspera.disabled = false;
          if (titulo) titulo.textContent = tituloAnterior;
        }
      }
    } catch (_) {
      if (tarefaAtivaId === taskId) {
        botaoCancelarEspera.disabled = false;
        if (titulo) titulo.textContent = tituloAnterior;
      }
    }
  });
}
async function lerEstado() {
  const res=await fetch('/atendimento/estado',{cache:'no-store'});
  if (!res.ok) throw new Error('Não foi possível carregar a sessão.');
  const tabelas=await res.json();
  revisao=res.headers.get('X-Revisao');
  for(const [k,v] of Object.entries(tabelas)) {
    bancoAbas[k.toUpperCase()]=v;
    if(k.toLowerCase()==='ajustes_reserva') {
      bancoAbas.AJUSTES=v;
      ajustesQtdAtiva=!!v.qtd_reserva_ativa;
    }
  }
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
function edicaoAplicada(dataset, invalidarSaldo=false) {
  if(dataset===bancoAbas.SHRPNT){
    dataset.alterado=true;
    if(invalidarSaldo) dataset.saldo_analisado=false;
    dataset.atualizado_em=new Date().toISOString();
    sincronizarIndicadores(); renderRail(false); renderSave();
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
  btn.dataset.tip='SALVAR SOLICITAÇÃO';
  $('#nbDirty').classList.toggle('show',S.dirty);
}
async function salvarHistoricoCompleto(){
  const total=linhasPreenchidasSHRPNT().length;
  if(!total)return toast('Sem linhas','Insira dados na tabela antes de salvar.');
  if(!await confirmarAcao('Salvar todas as '+total+' linhas da tabela VALIDAR no histórico?', 'Salvar histórico', 'Salvar'))return;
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
  $('#btnSave').hidden=!principal; $('#btnSend').hidden=!principal; $('#btnMarkValid').hidden=!principal; $('#btnAjustar').hidden=cur!=='AJUSTES'; if($('#btnImport'))$('#btnImport').hidden=true; $('#btnSync').hidden=true;
  $('#btnSap').hidden=!principal&&!['MB52','CN52N'].includes(cur);
  $('#btnSaldo').hidden=!principal&&cur!=='MB52';
  $('#areaBtn').disabled=!principal;
  $('#empty h3').textContent=principal?'Selecione uma área':'Sem registros em '+moduloAtivo;
  const ajuda={MB52:'Execute a extração de estoque no SAP.',CN52N:'Execute a validação das demandas da página VALIDAR no SAP.',
              ZMM:'Os registros do módulo aparecem nesta tabela.',AJUSTES:'Linhas de VALIDAR com divergências na CN52N, independentemente dos filtros.'};
  $('#empty p').textContent=principal?'Selecione a primeira célula e cole os dados do Excel. A grade criará automaticamente as linhas necessárias.':ajuda[cur];
  $('#q').placeholder=principal?'Buscar material, reserva, PEP…':'Buscar no módulo…';
  $('#tfR').textContent='Duplo clique para editar · Ctrl+C / Ctrl+V · Ctrl+D';
  renderRail(false);renderSave();
  if(!principal){
    $('#areaName').textContent=nomesModulos[cur];
    $('#areaSub').textContent=fmt(d.linhas.length)+' linhas';
    $('#areaBubble').className='bubble';
    $('#areaBubble').innerHTML=cur==='AJUSTES'?'<img class="module-image-icon" src="https://cdn-icons-png.flaticon.com/512/7901/7901516.png" alt="">':ic(({MB52:'stock-stack',CN52N:'list',ZMM:'chart',})[cur],'l');
    if(cur==='AJUSTES'){
      const area=bancoAbas.SHRPNT?.area||'Nenhuma área';
      $('#moduleRail').innerHTML='<div class="rsec">Área vinculada à validação</div><strong>'+esc(area)+'</strong>'+renderControlesAjustes(area);
      ligarControlesAjustes(area);
    }else{
      $('#moduleRail').innerHTML='<div class="rsec">Área vinculada à validação</div><strong>'+esc(bancoAbas.SHRPNT.area||'Nenhuma área')+'</strong>';
    }
  }
  construirCabecalhoEFiltrar();atualizarFiltroVisivel();
}

function formatarDataNecessidadeSAP(valor){
  const texto=String(valor??'').trim();
  if(!texto)return '';
  let m=texto.match(/^(\d{1,2})[/.](\d{1,2})[/.](\d{4})$/);
  if(m)return m[1].padStart(2,'0')+'.'+m[2].padStart(2,'0')+'.'+m[3];
  m=texto.match(/^(\d{4})-(\d{2})-(\d{2})(?:T.*)?$/);
  if(m)return m[3]+'.'+m[2]+'.'+m[1];
  return texto.replaceAll('/','.');
}
function dataNecessidadeParaInput(valor){
  const texto=String(valor??'').trim();
  let m=texto.match(/^(\d{1,2})[/.](\d{1,2})[/.](\d{4})$/);
  if(m)return m[3]+'-'+m[2].padStart(2,'0')+'-'+m[1].padStart(2,'0');
  m=texto.match(/^(\d{4})-(\d{2})-(\d{2})$/);
  return m?m[0]:'';
}


const MESES_AJUSTES=['Janeiro','Fevereiro','Março','Abril','Maio','Junho','Julho','Agosto','Setembro','Outubro','Novembro','Dezembro'];
const DIAS_SEMANA_AJUSTES=['SEG','TER','QUA','QUI','SEX','SÁB','DOM'];

function htmlCalendarioAjustes(){
  const anoAtual=new Date().getFullYear();
  const anos=[anoAtual-1,anoAtual,anoAtual+1];
  const ano=anos.includes(Number(ajustesCalendario.ano))?Number(ajustesCalendario.ano):anoAtual;
  const mes=Math.max(0,Math.min(11,Number(ajustesCalendario.mes)||0));
  const primeiroDia=(new Date(ano,mes,1).getDay()+6)%7;
  const totalDias=new Date(ano,mes+1,0).getDate();
  const hoje=new Date();
  const dataAtual=String(hoje.getFullYear())+'-'+String(hoje.getMonth()+1).padStart(2,'0')+'-'+String(hoje.getDate()).padStart(2,'0');
  let dias='';
  for(let i=0;i<primeiroDia;i++)dias+='<span class="ajuste-calendar-empty"></span>';
  for(let dia=1;dia<=totalDias;dia++){
    const chave=ano+'-'+String(mes+1).padStart(2,'0')+'-'+String(dia).padStart(2,'0');
    dias+='<button type="button" class="ajuste-calendar-day'+(chave===dataAtual?' is-today':'')+'" data-dia="'+dia+'" aria-label="'+dia+' de '+MESES_AJUSTES[mes]+' de '+ano+'">'+dia+'</button>';
  }
  return '<div class="ajuste-calendar-popup">'+
    '<div class="ajuste-calendar-selects">'+
      '<label>ANO<select id="ajDataAno">'+anos.map(a=>'<option value="'+a+'"'+(a===ano?' selected':'')+'>'+a+'</option>').join('')+'</select></label>'+
      '<label>MÊS<select id="ajDataMes">'+MESES_AJUSTES.map((m,i)=>'<option value="'+i+'"'+(i===mes?' selected':'')+'>'+m+'</option>').join('')+'</select></label>'+
    '</div>'+
    '<div class="ajuste-calendar-week">'+DIAS_SEMANA_AJUSTES.map(d=>'<span>'+d+'</span>').join('')+'</div>'+
    '<div class="ajuste-calendar-days">'+dias+'</div>'+
  '</div>';
}

function desenharCalendarioAjustes(){
  const host=document.getElementById('ajCalendarioHost');
  if(!host)return;
  host.innerHTML=htmlCalendarioAjustes();
  const ano=document.getElementById('ajDataAno');
  const mes=document.getElementById('ajDataMes');
  if(ano)ano.addEventListener('change',()=>{
    ajustesCalendario.ano=Number(ano.value);
    desenharCalendarioAjustes();
  });
  if(mes)mes.addEventListener('change',()=>{
    ajustesCalendario.mes=Number(mes.value);
    desenharCalendarioAjustes();
  });
  host.querySelectorAll('[data-dia]').forEach(botao=>botao.addEventListener('click',async()=>{
    const anoSelecionado=Number(ajustesCalendario.ano);
    const mesSelecionado=Number(ajustesCalendario.mes);
    const dia=Number(botao.dataset.dia);
    const anoAtual=new Date().getFullYear();
    if(![anoAtual-1,anoAtual,anoAtual+1].includes(anoSelecionado))return;
    const valorSelecionado=String(dia).padStart(2,'0')+'.'+String(mesSelecionado+1).padStart(2,'0')+'.'+anoSelecionado;
    await executar('Aplicando data de necessidade…',async()=>{
      await api('/ajustes_reserva/aplicar',{coluna:'DT NECESSIDADE',valor:valorSelecionado});
      for(const linha of bancoAbas.AJUSTES.linhas)linha[10]=valorSelecionado;
      mostrarTabela();
      toast('Data aplicada',valorSelecionado+' aplicado em todas as linhas.');
    });
  }));
}

function renderControlesAjustes(area){
  if(!configAjustesReserva) return '<p class="cn-empty">Não foi possível carregar json/ajustes.json.</p>';
  const pares=area==='MANUTENÇÃO AT'
    ? (configAjustesReserva.manutencao_at||[])
    : area==='AUT. REGIONAIS'
      ? (configAjustesReserva.aut_regionais||[])
      : (configAjustesReserva.empreiteiras||[]);
  const valorAtual=(indice)=>{
    const linhas=bancoAbas.AJUSTES?.linhas||[];
    if(!linhas.length)return '';
    const valores=linhas.map(l=>String(l?.[indice]??'').trim());
    return valores.every(v=>v===valores[0])?valores[0]:'';
  };
  const opt=(lista,valor='')=>{
    // O rótulo atual fica separado das opções que aplicam valores à coluna.
    // Assim a mesma escolha dispara change, inclusive após uma edição manual.
    const selecionado=String(valor??'').trim();
    let exibido='Selecione...';
    const itens=(lista||[]).map(x=>{
      const rotulo=Array.isArray(x)?x[0]:x;
      const valorOpcao=Array.isArray(x)?x[1]:x;
      if(selecionado && String(valorOpcao??'').trim()===selecionado)exibido=rotulo;
      return '<option value="'+esc(valorOpcao)+'">'+esc(rotulo)+'</option>';
    }).join('');
    return '<option value="" selected disabled hidden>'+esc(exibido)+'</option>'+itens;
  };
  const campo=(id,nome,lista,indice)=>'<label class="ajuste-field">'+nome+
    '<select id="'+id+'" aria-label="'+nome+'">'+opt(lista,valorAtual(indice))+'</select></label>';
  return '<div class="ajuste-controls">'+
    '<label class="ajuste-switch"><span>QTD. RESERVA</span><input id="ajQtdSwitch" type="checkbox"'+(ajustesQtdAtiva?' checked':'')+'><i></i></label>'+
    campo('ajDeposito','DEPÓSITO',configAjustesReserva.depositos||[],6) +
    campo('ajLote','LOTE',configAjustesReserva.lotes||[],7) +
    campo('ajRecebedor','RECEBEDOR',configAjustesReserva.recebedores||[],8) +
    campo('ajPtDescarga','PT. DESCARGA',pares,9) +
    (()=>{
      const dataAtual=formatarDataNecessidadeSAP(valorAtual(10));
      const dataInput=dataNecessidadeParaInput(dataAtual);
      const partes=dataInput?dataInput.split('-').map(Number):[];
      const anoAtual=new Date().getFullYear();
      ajustesCalendario={
        ano:partes.length===3&&[anoAtual-1,anoAtual,anoAtual+1].includes(partes[0])?partes[0]:anoAtual,
        mes:partes.length===3?Math.max(0,Math.min(11,partes[1]-1)):new Date().getMonth()
      };
      const rotulo=dataAtual?esc(dataAtual):'Selecionar data...';
      return '<div class="ajuste-date-field">'+
        '<span class="ajuste-date-label">DATA NECESSIDADE</span>'+
        '<button type="button" id="ajDataNecessidadeToggle" class="ajuste-date-trigger" aria-expanded="false">'+
          '<span>'+rotulo+'</span><svg viewBox="0 0 24 24" aria-hidden="true"><rect x="3.5" y="5" width="17" height="16" rx="2"/><path d="M7 3v4M17 3v4M3.5 10h17"/></svg>'+
        '</button>'+
        '<div id="ajCalendarioHost" class="ajuste-calendar-host" hidden></div>'+
      '</div>';
    })()+
    '</div>';
}
function ligarControlesAjustes(area){
  const aplicar=(id,coluna,idx)=>{const el=document.getElementById(id);if(!el)return;
    el.addEventListener('change',async()=>{
      if(!el.value)return;
      const valorSelecionado=el.value;
      el.selectedIndex=0; // Em caso de falha, mantém o rótulo anterior e permite tentar novamente.
      await executar('Aplicando '+coluna+'…',async()=>{
        await api('/ajustes_reserva/aplicar',{coluna,valor:valorSelecionado});
        for(const l of bancoAbas.AJUSTES.linhas) l[idx]=valorSelecionado;
        mostrarTabela();
        toast(coluna+' aplicado',bancoAbas.AJUSTES.linhas.length+' linhas atualizadas.');
      });
    });
  };
  aplicar('ajRecebedor','RECEBEDOR',8);
  aplicar('ajPtDescarga','PT DESCARGA',9);
  aplicar('ajDeposito','DEPOSITO',6);
  aplicar('ajLote','LOTE',7);
  const abrirCalendario=document.getElementById('ajDataNecessidadeToggle');
  const calendarioHost=document.getElementById('ajCalendarioHost');
  if(abrirCalendario&&calendarioHost)abrirCalendario.addEventListener('click',()=>{
    calendarioHost.hidden=!calendarioHost.hidden;
    abrirCalendario.setAttribute('aria-expanded',String(!calendarioHost.hidden));
    if(!calendarioHost.hidden)desenharCalendarioAjustes();
  });
  const sw=document.getElementById('ajQtdSwitch');
  if(sw)sw.addEventListener('change',async()=>{
    const novoEstado=sw.checked;
    sw.disabled=true;
    await executar('Ajustando quantidade…',async()=>{
      const resultado=await api('/ajustes_reserva/quantidade',{ativo:novoEstado});
      ajustesQtdAtiva=!!resultado.ativo;
      if(ajustesQtdAtiva)for(const l of bancoAbas.AJUSTES.linhas)l[5]=l[2];
      mostrarTabela();
      toast(ajustesQtdAtiva?'Quantidade ajustada':'Ajuste de quantidade desativado',
        ajustesQtdAtiva?'QTD RESERVA recebeu os valores de QTD SOLICITADA.':'O modo de ajuste foi desativado. Os valores já aplicados foram mantidos.');
    });
    const switchAtual=document.getElementById('ajQtdSwitch');
    if(switchAtual){
      switchAtual.checked=ajustesQtdAtiva;
      switchAtual.disabled=false;
    }
  });
}
async function carregarConfigAjustes(){try{configAjustesReserva=await api('/ajustes_reserva/config');}catch(e){console.warn(e);}}
function reiniciarFiltros() {
  selecaoCelulas=null;arrastandoSelecao=false;
  // Os filtros são mantidos ao navegar entre páginas.
}
function limparTodosFiltros(){
  const filtrosColunaAntes=filtrosListaPorModulo[moduloAtivo]||{};
  const filtrosCorAntes=filtrosCorPorModulo[moduloAtivo]||{};
  const busca=document.getElementById('q');
  const haviaFiltro=!!(busca?.value || filtroStatusRapido ||
    Object.values(filtrosColunaAntes).some(v=>Array.isArray(v)&&v.length) ||
    Object.keys(filtrosCorAntes).length);
  filtroStatusRapido=''; S.filter='';
  if(busca) busca.value='';
  delete filtrosListaPorModulo[moduloAtivo]; delete filtrosCorPorModulo[moduloAtivo];
  // O armazenamento local pode estar indisponível em perfis corporativos/restritos.
  // A limpeza na memória e na grade deve funcionar mesmo assim.
  try { localStorage.setItem('solicitacao_filtros_colunas_v2',JSON.stringify(filtrosListaPorModulo)); } catch(erro) { console.warn('Não foi possível persistir a limpeza dos filtros por coluna:',erro); }
  try { localStorage.setItem('solicitacao_filtros_cor_v2',JSON.stringify(filtrosCorPorModulo)); } catch(erro) { console.warn('Não foi possível persistir a limpeza dos filtros por cor:',erro); }
  if(typeof fecharFiltroLista==='function') fecharFiltroLista();
  if(typeof fecharFiltroCor==='function') fecharFiltroCor();
  construirCabecalhoEFiltrar(); atualizarFiltroVisivel();
  toast(haviaFiltro?'Filtros limpos':'Nenhum filtro ativo',haviaFiltro?'Pesquisa, filtros de coluna e cores foram removidos.':'A área já estava sem filtros aplicados.');
}

function moveLens() {
  const b=$('.nv.on'); if(b) $('#lens').style.setProperty('--y',b.offsetTop+'px');
}
const PAGINA_DESTINO = Object.freeze({
  shrpnt:'pg-shrpnt', MB52:'pg-shrpnt', CN52N:'pg-shrpnt', ZMM:'pg-shrpnt', AJUSTES:'pg-shrpnt',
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
  if(destino==='AJUSTES'){
    await carregarConfigAjustes();
    if(cur!=='shrpnt') { toast('Abra VALIDAR para transferir as linhas com divergências.'); return; }
    const dataset=bancoAbas.SHRPNT||{cabecalhos:[],linhas:[]};
    const normalizados=(dataset.cabecalhos||[]).map(c=>normalizar(c).replace(/[^A-Z0-9]/g,''));
    const localizarIndice=(...nomes)=>normalizados.findIndex(c=>nomes.includes(c));
    const idxMaterial=localizarIndice('MATERIAL');
    const idxDescricao=localizarIndice('DESCRICAO','DESCRICAOMATERIAL');
    const idxQtdSolicitada=localizarIndice('QTDSOLICITADA');
    const idxReserva=localizarIndice('RESERVA');
    const idxItem=localizarIndice('ITEMRESERVA','ITEMDARESERVA');
    const idxQtdReserva=localizarIndice('QTDRESERVA');
    const idxRecebedor=localizarIndice('RECEBEDOR');
    const idxPtDescarga=localizarIndice('PTDESCARGA');
    const idxDeposito=localizarIndice('DEPOSITO');
    const idxLote=localizarIndice('LOTE');
    const obrigatorios=[idxMaterial,idxDescricao,idxQtdSolicitada,idxReserva,idxItem,idxQtdReserva,idxRecebedor,idxPtDescarga,idxDeposito,idxLote];
    if(obrigatorios.some(i=>i<0)){
      toast('Colunas não encontradas','Execute o fluxo CN52N e confirme que VALIDAR contém MATERIAL, DESCRICAO, QTD SOLICITADA, RESERVA, ITEM RESERVA, QTD. RESERVA, RECEBEDOR, PT. DESCARGA, DEPÓSITO e LOTE.');return;
    }
    const inicioValidacao=Number.isInteger(dataset.validacao_inicio)?dataset.validacao_inicio:-1;
    // A grade marca em vermelho somente os resultados booleanos false da CN52N.
    const divergentes=[];
    let temValidacao=false;
    if(inicioValidacao>=0){
      dataset.linhas.forEach((_,i)=>{
        const resultados=dataset.validacoes?.[i];
        if(!Array.isArray(resultados))return;
        if(resultados.some(v=>typeof v==='boolean'))temValidacao=true;
        if(resultados.includes(false))divergentes.push(i);
      });
    }
    if(!temValidacao){
      toast('Validação indisponível','Execute a CN52N em VALIDAR antes de preparar os ajustes.');
      return;
    }
    if(!divergentes.length){
      toast('Nenhuma divergência encontrada para ajuste de reserva.');
      return;
    }
    const indices=[idxMaterial,idxDescricao,idxQtdSolicitada,idxReserva,idxItem,idxQtdReserva,idxDeposito,idxLote,idxRecebedor,idxPtDescarga];
    const cn=bancoAbas.CN52N||{cabecalhos:[],linhas:[]};
    const cnHeaders=(cn.cabecalhos||[]).map(c=>normalizar(c).replace(/[^A-Z0-9]/g,''));
    const idxData=cnHeaders.findIndex(c=>['DATADANECESSIDADE','DATANECESSIDADE'].includes(c));
    const idxChave=cnHeaders.indexOf('CHAVE');
    const datasPorChave=new Map();
    if(idxData>=0&&idxChave>=0) for(const r of cn.linhas||[]){const k=String(r[idxChave]??'').trim().toLowerCase();if(k)datasPorChave.set(k,r[idxData]??'');}
    const linhas=divergentes.map(i=>{
      const base=indices.map(col=>dataset.linhas[i]?.[col]??'');
      const chave=[base[4],base[3],base[0]].map(v=>String(v??'').trim().replace(/\.0+$/,'').toLowerCase()).join('_');
      base.push(formatarDataNecessidadeSAP(datasPorChave.get(chave)||''));return base;
    });
    // Reproduz, coluna a coluna, o resultado visual das validações CN52N
    // nas colunas correspondentes que são copiadas para AJUSTES RESERVA.
    const validacoes=divergentes.map(i=>{
      const origem=dataset.validacoes?.[i]||[];
      return indices.map(col=>(
        inicioValidacao>=0 && col>=inicioValidacao && col<inicioValidacao+10
          ? (origem[col-inicioValidacao] ?? null)
          : null
      ));
    });
    await executar('Transferindo linhas com divergências…',async()=>{
      const resultado=await api('/ajustes_reserva/substituir',{linhas,validacoes});
      await carregarConfigAjustes();
      bancoAbas.AJUSTES={cabecalhos:['MATERIAL','DESCRICAO','QTD SOLICITADA','RESERVA','ITEM RESERVA','QTD RESERVA','DEPOSITO','LOTE','RECEBEDOR','PT DESCARGA','DT NECESSIDADE'],linhas:linhas.map(l=>[...l]) ,validacoes,validacao_inicio:0};
      mostrarPagina(destino);
      toast('AJUSTES RESERVA atualizado',resultado.total===1?'1 linha com divergência transferida.':resultado.total+' linhas com divergências transferidas.');
    });
    return;
  }
  mostrarPagina(destino);
  if(destino==='hist') await executar('Lendo o histórico…',async()=>{
    await carregarHistorico();
    setRange(TODAY,TODAY,false);
  });
  if(destino==='BASE') await carregarAgenda();
}
async function confirmarTroca(){
  return !bancoAbas.SHRPNT.alterado || await confirmarAcao('O lote em VALIDAR contém alterações ainda não salvas no histórico. Substituir esse lote?', 'Substituir lote', 'Substituir');
}
function dialogo(titulo, corpo) {
  closePops();$('#operationTitle').textContent=titulo;$('#operationBody').innerHTML=corpo;
  if(!$('#operation').open) $('#operation').showModal();
}
async function selecionarAreaManual(indice){
  const area=AREAS[indice]?.n;if(!area)return;
  if((bancoAbas.SHRPNT?.alterado || bancoAbas.SHRPNT?.linhas?.length) && !await confirmarAcao('Trocar a área e descartar os dados desta sessão?', 'Trocar área', 'Trocar área'))return;
  await executar('Preparando '+area+'…',async()=>{
    await api('/shrpnt/selecionar-area',{area});await lerEstado();mostrarPagina('shrpnt');
    toast('Área selecionada',area+' · preenchimento manual');
  });
}

async function analisarSaldoLivreAutomatico(){
  const validar=bancoAbas.SHRPNT||{};
  if(!String(validar.area||'').trim() || !(validar.linhas||[]).length) return false;
  try {
    const saldo=await api('/analise_saldo_livre',{});
    await lerEstado(); mostrarPagina('shrpnt');
    const resumo=saldo.resumo||{};
    toast('Saldo livre analisado',fmt(resumo.atendidas ?? resumo.encaminhadas ?? 0)+' atendidas · '+fmt(resumo.parciais||0)+' parciais · '+fmt(resumo.sem_saldo||0)+' sem saldo');
    return true;
  } catch(erroSaldo) {
    // A extração MB52 já concluiu: a falha de análise não deve desfazer a busca.
    console.warn('MB52 concluída, mas a análise automática de SALDO LIVRE não foi executada:',erroSaldo);
    toast('MB52 concluída','Não foi possível analisar SALDO LIVRE: '+erroSaldo.message);
    return false;
  }
}

function abrirSAP(padrao='CN52N'){
  const icones={MB52:'stock-stack',CN52N:'list'};
  dialogo('Executar no SAP','<div class="sap-launchers">'+['MB52','CN52N'].map(k=>'<button type="button" data-sap="'+k+'" class="sap-launcher'+(k===padrao?' is-current':'')+'"><span class="sap-launcher-icon">'+ic(icones[k],'l')+'</span><span class="sap-launcher-label">'+k+'</span></button>').join('')+'</div>');
  $$('[data-sap]').forEach(b=>b.onclick=()=>{
    const k=b.dataset.sap;$('#operation').close();executar('Executando '+k+' no SAP…',async()=>{
      const d=await api(k==='CN52N'?'/cn52n_fiori':'/mb52_fiori',{});
      await lerEstado();mostrarPagina(k==='CN52N'?'shrpnt':'MB52');toast(k+' concluída',fmt(d.total)+' linhas');
      // A extração MB52 segue diretamente para SALDO LIVRE, sem abrir o seletor SALDO LIVRE / SALDO PEP.
      if(k==='MB52') await analisarSaldoLivreAutomatico();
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
      aplicarFiltrosTabela();edicaoAplicada(d,false);
    }catch(err){notificarErro('Falha ao alterar status',err.message)}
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
async function executarAjusteReserva(){
  const linhas=bancoAbas.AJUSTES?.linhas||[];
  if(!linhas.length){
    toast('Sem linhas para ajustar','Transfira ou adicione linhas em AJUSTES RESERVA antes de continuar.');
    return;
  }
  await executar('Atualizando ajustes.xls…',async()=>{
    const resultado=await api('/ajustes_reserva/ajustar',{});
    toast('Comando ZPS0001 acionado',
      `${resultado.total} linhas gravadas. Confira a mensagem de retorno na aba SAP.`);
  });
}
async function limparModulo(){
  const dados=bancoAbas[moduloAtivo]||{linhas:[],cabecalhos:[]};
  if(!(dados.linhas||[]).length && !(dados.cabecalhos||[]).length){
    toast('Nada para limpar','A área atual já está vazia.'); return;
  }
  if(!await confirmarAcao('Limpar os dados de '+moduloAtivo+' da sessão atual?', 'Limpar módulo', 'Limpar'))return;
  await executar('Limpando o módulo…',async()=>{
    const moduloApi=moduloAtivo==='AJUSTES'?'ajustes_reserva':moduloAtivo.toLowerCase();
    await api('/atendimento/limpar',{modulo:moduloApi});
    if(moduloAtivo==='AJUSTES')ajustesQtdAtiva=false;
    await lerEstado();
    mostrarPagina(cur);
    toast('Dados limpos',moduloAtivo+' foi limpo.');
  });
}
async function marcarLinhasVisiveisValidadas(){
  const d=bancoAbas.SHRPNT;
  if(!d?.linhas?.length){toast('Não há linhas para validar');return}
  const idxValidou=d.cabecalhos.findIndex(c=>normalizar(c).replace(/[^A-Z0-9]/g,'')==='VALIDOU');
  if(idxValidou<0){toast('Coluna não encontrada','Não foi possível localizar VALIDOU? na tabela.');return}
  const indices=indicesVisiveis().filter(i=>Number.isInteger(i)&&i>=0&&i<d.linhas.length);
  if(!indices.length){toast('Nenhuma linha visível','Aplique ou remova os filtros e tente novamente.');return}
  const alteracoes=indices
    .filter(i=>normalizar(d.linhas[i]?.[idxValidou])!=='SIM')
    .map(linha=>({linha,coluna:idxValidou,valor:'SIM'}));
  if(!alteracoes.length){toast('Validação confirmada','Todas as linhas visíveis já estão marcadas como SIM.');return}
  const botao=$('#btnMarkValid');
  if(botao)botao.disabled=true;
  try{
    const resultado=await api('/shrpnt/confirmar-validacao',{linhas:indices});
    for(const linha of resultado.linhas||indices){
      if(d.linhas[linha])d.linhas[linha][idxValidou]='SIM';
    }
    aplicarFiltrosTabela();
    edicaoAplicada(d,false);
    toast('Validação confirmada',fmt(alteracoes.length)+' linha(s) visível(is) marcada(s) como SIM.');
  }catch(erro){
    notificarErro('Falha ao confirmar validação',erro.message);
  }finally{
    if(botao)botao.disabled=false;
  }
}

async function enviarSHRPNT(){
  const d=bancoAbas.SHRPNT;
  const inicio=d.cabecalhos.findIndex(c=>normalizar(c)==='PEP');
  const fim=d.cabecalhos.findIndex(c=>normalizar(c)==='AREA');
  const idxValidou=d.cabecalhos.findIndex(c=>normalizar(c).replace(/[^A-Z0-9]/g,'')==='VALIDOU');
  if(inicio<0||fim<inicio||idxValidou<inicio||idxValidou>fim){toast('Estrutura inválida','Não foi possível localizar PEP, VALIDOU? e AREA.');return}
  const indices=indicesVisiveis().filter(i=>Number.isInteger(i)&&i>=0&&i<d.linhas.length);
  if(!indices.length){toast('Nenhuma linha visível','Aplique ou remova os filtros e tente novamente.');return}
  const todasValidadas=indices.every(i=>normalizar(d.linhas[i]?.[idxValidou])==='SIM');
  if(!todasValidadas){toast('CONFIRME VALIDAÇÃO DE TODAS AS LINHAS');return}
  const linhas=indices.map(i=>(d.linhas[i]||[]).slice(inicio,fim+1))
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

$('#btnSap').addEventListener('click',e=>{e.preventDefault();abrirSAP(cur==='MB52'?'MB52':'CN52N')});
$('#btnSaldo').addEventListener('click',e=>{e.preventDefault();abrirSaldo()});
$('#btnSave').addEventListener('click',e=>{e.preventDefault();salvarHistoricoCompleto()});
$('#btnSend').addEventListener('click',e=>{e.preventDefault();enviarSHRPNT()});
$('#btnMarkValid').addEventListener('click',e=>{e.preventDefault();e.stopPropagation();marcarLinhasVisiveisValidadas()});
$('#btnSync').addEventListener('click',e=>{e.preventDefault()});
$('#btnClear').addEventListener('click',e=>{e.preventDefault();e.stopPropagation();limparModulo()}); $('#btnAjustar').addEventListener('click',e=>{e.preventDefault();e.stopPropagation();executarAjusteReserva()});
$('#btnCF').addEventListener('click',e=>{e.preventDefault();e.stopPropagation();limparTodosFiltros()});
$('#clearFilters').addEventListener('click',e=>{e.preventDefault();e.stopPropagation();limparTodosFiltros()});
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
