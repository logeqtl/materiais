'use strict';
let filaAtual=null;
const filtrosFila=new Map(), paginasFila=new Map(), POR_PAGINA=35;
const isoDia=k=>new Date(k*864e5).toISOString().slice(0,10);
const diaISO=s=>Math.round(Date.parse(s+'T00:00:00Z')/864e5);
const dataBR=s=>s.split('-').reverse().join('/');

function botaoArea(nome, quant, icone, indice){
  return '<button class="areaLista" data-indice="'+indice+'"><span class="lic l-tot">'+ic(icone,'s')+'</span><strong>'+esc(nome)+'</strong><span>'+esc(quant)+'</span></button>';
}
function ligarAncoras(lista,painel){
  $$(lista+' [data-indice]').forEach(b=>b.onclick=()=>{
    const card=$(painel+' [data-card="'+b.dataset.indice+'"]');
    if(card) card.scrollIntoView({block:'start',behavior:reduce?'auto':'smooth'});
  });
}
async function carregarFila(atualizar){
  await executar('Consultando as demandas da agenda…',async()=>{
    try{
      const dados=await api(atualizar?'/fila/importar':'/fila',atualizar?{}:undefined);
      if(filaAtual?.data!==dados.data){filtrosFila.clear();paginasFila.clear()}
      filaAtual=dados;desenharFila();
    }catch(erro){
      filaAtual=null;$('#cardsFila').replaceChildren();$('#filaAreas').replaceChildren();
      $('#filaResumo').textContent='Não foi possível carregar a fila. Use Atualizar do SharePoint para tentar novamente.';
      throw erro;
    }
  });
}
function desenharFila(){
  const {data,cards}=filaAtual;
  $('#filaData').textContent=dlabelL(diaISO(data));
  const total=cards.reduce((a,c)=>a+c.linhas.length,0);
  const falhas=cards.filter(c=>c.erro).length;
  $('#filaResumo').textContent=cards.length?fmt(total)+' linhas pendentes · '+cards.length+' áreas na agenda'+(falhas?' · '+falhas+' com falha de importação':''):'Sem áreas programadas para este dia.';
  $('#filaAreas').innerHTML=cards.map((c,i)=>botaoArea(c.area,c.erro?'!':c.linhas.length,AREAS.find(a=>a.n===c.area)?.ic||'grid',i)).join('');
  $('#cardsFila').innerHTML=cards.map((c,i)=>{
    const ar=AREAS.find(a=>a.n===c.area);
    return '<article class="panel queueCard" data-card="'+i+'"><header class="cardHead"><span class="bubble small '+esc(c.cor||'')+'">'+ic(ar?.ic||'grid')+'</span><div><h3>'+esc(c.area)+'</h3><p class="sub">'+esc((c.itens||[]).join(' · ')||c.grupo||'')+'</p></div><span class="qtyBadge">'+(c.erro?'Indisponível':fmt(c.linhas.length)+(c.linhas.length===1?' linha':' linhas'))+'</span></header>'+
      (c.erro?'<p class="cardErro" role="alert">Falha ao importar esta área. '+esc(c.erro)+'</p>':!c.linhas.length?'<p class="semLinhas">Nenhuma demanda pendente para esta área.</p>':
      '<div class="cardControls"><label class="search">'+ic('search','s')+'<input class="cardSearch" aria-label="Filtrar linhas de '+esc(c.area)+'" placeholder="Filtrar linhas deste card…" value="'+esc(filtrosFila.get(c.area)||'')+'"></label></div>'+
      '<div class="cardRows"></div><footer class="cardActions"><span class="cardCount sub"></span><button class="btn ghost filtradas">Encaminhar filtradas</button><button class="btn pri todas">'+ic('send','s')+'Encaminhar todas</button></footer>')+'</article>';
  }).join('')||'<div class="panel semLinhas">'+ic('calendar')+' Nenhuma área na agenda deste dia.</div>';
  cards.forEach((c,i)=>{
    const card=$('#cardsFila [data-card="'+i+'"]'), busca=$('.cardSearch',card);
    if(!busca)return;
    const atualizar=()=>desenharLinhasCard(card,c);
    busca.oninput=()=>{filtrosFila.set(c.area,busca.value);paginasFila.set(c.area,0);atualizar()};
    $('.todas',card).onclick=()=>encaminharCard(c,c.linhas);
    $('.filtradas',card).onclick=()=>encaminharCard(c,linhasDoFiltro(c));
    atualizar();
  });
  ligarAncoras('#filaAreas','#cardsFila');
}
function linhasDoFiltro(card){
  const texto=normalizar(filtrosFila.get(card.area));
  return texto?card.linhas.filter(r=>r.valores.some(v=>normalizar(v).includes(texto))):card.linhas;
}
function desenharLinhasCard(elCard,c){
  const filtradas=linhasDoFiltro(c);
  const pagina=Math.min(paginasFila.get(c.area)||0,Math.max(0,Math.ceil(filtradas.length/POR_PAGINA)-1));
  const inicio=pagina*POR_PAGINA, recorte=filtradas.slice(inicio,inicio+POR_PAGINA);
  const bloco=$('.cardRows',elCard);
  bloco.innerHTML=recorte.length?'<div class="dataScroll"><table class="t compact"><thead><tr>'+c.cabecalhos.map(x=>'<th>'+esc(x)+'</th>').join('')+'</tr></thead><tbody>'+recorte.map(r=>'<tr>'+r.valores.map(v=>'<td>'+esc(v??'')+'</td>').join('')+'</tr>').join('')+'</tbody></table></div>':'<p class="semLinhas">Nenhuma linha corresponde ao filtro.</p>';
  if(filtradas.length>POR_PAGINA){
    const controle=criarPaginador(pagina,filtradas.length,POR_PAGINA,n=>{paginasFila.set(c.area,n);desenharLinhasCard(elCard,c)});
    bloco.append(controle);
  }
  $('.cardCount',elCard).textContent=fmt(filtradas.length)+' de '+fmt(c.linhas.length)+(c.linhas.length===1?' linha':' linhas');
  $('.filtradas',elCard).hidden=!normalizar(filtrosFila.get(c.area));
  $('.filtradas',elCard).disabled=!filtradas.length;
}
function criarPaginador(pagina,total,tamanho,ir){
  const nav=el('div','paginador'), max=Math.ceil(total/tamanho);
  const anterior=el('button','chip','Anterior'), proximo=el('button','chip','Próxima');
  anterior.disabled=pagina<=0;proximo.disabled=pagina>=max-1;
  anterior.onclick=()=>ir(pagina-1);proximo.onclick=()=>ir(pagina+1);
  nav.append(anterior,el('span','sub',(pagina+1)+' / '+max),proximo);return nav;
}
async function encaminharCard(c,linhas){
  if(!linhas.length||!await confirmarTroca())return;
  await executar('Encaminhando para VALIDAR…',async()=>{
    await api('/fila/encaminhar',{versao:filaAtual.versao,area:c.area,chaves:linhas.map(r=>r.chave)});
    await lerEstado();mostrarPagina('shrpnt');toast('Lote aberto em VALIDAR',fmt(linhas.length)+' linhas · '+c.area);
  });
}
async function carregarAgenda(){
  await executar('Lendo a grade semanal…',async()=>{
    const d=await api('/agenda_atendimento');
    $('#baseDias').innerHTML=d.dias.map((dia,i)=>botaoArea(dia.nome||dia.codigo,dia.areas.length,'calendar',i)).join('');
    // A coluna ATENDIMENTO acompanha a agenda real, sem duplicar sua configuração.
    $$('#baseRegional tbody tr').forEach(linha=>{
      const chave=normalizar(linha.dataset.match);
      const dia=d.dias.find(item=>item.areas.some(area=>
        ['MANUTENCAO AT','AUT. REGIONAIS'].includes(normalizar(area.area)) &&
        area.itens.some(nome=>normalizar(nome).includes(chave))
      ));
      $('[data-atendimento]',linha).textContent=dia?.codigo||'—';
    });
    $('#baseAgenda').innerHTML=d.dias.map((dia,i)=>'<article class="panel agendaDay" data-card="'+i+'"><h3>'+esc(dia.nome||dia.codigo)+'</h3>'+
      dia.areas.map(c=>'<div class="agendaRow"><b>'+esc(c.area)+'</b><span>'+esc(c.itens.join(' · ')||c.grupo)+'</span></div>').join('')+'</article>').join('');
    ligarAncoras('#baseDias','#baseAgenda');
  });
}
if($('#reimportar'))$('#reimportar').onclick=()=>carregarFila(true);
$('#reloadAgenda').onclick=carregarAgenda;

let historicoLinhas=[], paginaHistorico=0;
const chaveCabHist=v=>String(v??'').normalize('NFD').replace(/[\u0300-\u036f]/g,'').toLowerCase().replace(/[^a-z0-9]/g,'');
function valorColunaSalva(registro,aliases){
  const titulos=registro.cabecalhos||[];
  const valores=registro.linha||[];
  const procurados=aliases.map(chaveCabHist);
  const indice=titulos.findIndex(c=>procurados.includes(chaveCabHist(c)));
  return indice>=0?String(valores[indice]??'').trim():'';
}
async function carregarHistorico(){
  const dados=await api('/historico');
  const anterior=TODAY; TODAY=diaISO(dados.hoje);
  if(H.e===anterior && TODAY!==anterior)H.e=TODAY;
  H0=TODAY;
  const grupos=new Map(), materiais=new Map(MAT.map((m,i)=>[String(m[0]),i]));
  historicoLinhas=dados.registros.map(orig=>{
    const r={...orig};
    r.pep=String(r.pep??'').trim()||valorColunaSalva(r,['PEP','ELEMENTO PEP']);
    r.obra=String(r.obra??'').trim()||valorColunaSalva(r,['DESCRICAO OBRA / PEP','DESCRICAO OBRA/ PEP','DESCRIÇÃO OBRA / PEP']);
    r.material=String(r.material??'').trim()||valorColunaSalva(r,['MATERIAL']);
    r.descricao=String(r.descricao??'').trim()||valorColunaSalva(r,['DESCRICAO','DESCRIÇÃO','TEXTO MATERIAL','DESCRIÇÃO MATERIAL']);
    const d=diaISO(r.data),areaHistorico=r.area==='AUT. AT'?'AUTOMAÇÃO AT':r.area,a=AREAS.findIndex(x=>x.n===areaHistorico);
    const codigo=r.material||'—',descricao=r.descricao||codigo;
    if(!materiais.has(codigo)){materiais.set(codigo,MAT.length);MAT.push([codigo,descricao])}
    const m=materiais.get(codigo);
    H0=Math.min(H0,d);
    const chave=[d,a,m,r.pep,r.obra].join('/');
    if(!grupos.has(chave))grupos.set(chave,{d,a,m,pep:r.pep,obra:r.obra,material:codigo,descricao,e:0,s:0,c:0,g:0});
    grupos.get(chave)[r.resultado]=(grupos.get(chave)[r.resultado]||0)+1;
    return {...r,area:areaHistorico,d,a,m};
  }).reverse();
  HIST=Array.from(grupos.values());
  $('#fromDate').max=$('#toDate').max=dados.hoje;
}
function registrosVisiveis(){return historicoLinhas.filter(r=>inScope(r,true))}
function valorHistorico(r,k){
  if(k==='data')return dataBR(r[k]);
  if(k==='hora')return new Date(r[k]).toLocaleString('pt-BR');
  return r[k];
}
const VALIDACAO_NOMES=['STATUS','DIAG. REDE','D/C','TIPO MOV.','PERMITIDO MOV.','QTD. RESERVA','RECEBEDOR','PT. DESCARGA','DEPÓSITO'];
function renderDemandas(lista){
  const grupos=new Map();
  for(const r of lista){
    if(!r.demanda_id)continue;
    if(!grupos.has(r.demanda_id))
      grupos.set(r.demanda_id,{id:r.demanda_id,data:r.data,hora:r.hora,total:0});
    grupos.get(r.demanda_id).total++;
  }
  const rows=[...grupos.values()].sort((a,b)=>b.hora.localeCompare(a.hora));
  $('#historyDemands').innerHTML=rows.length
    ? '<div class="dataScroll demand-scroll"><table class="t compact"><thead><tr><th>DATA</th><th>LINHAS</th><th></th></tr></thead><tbody>'+
      rows.map(g=>'<tr><td>'+esc(dataBR(g.data))+'</td><td>'+fmt(g.total)+'</td><td><button class="btn pri btn-load-demand" data-demanda="'+esc(g.id)+'">Abrir demanda</button></td></tr>').join('')+
      '</tbody></table></div>'
    : '<p class="semLinhas">Nenhuma demanda corresponde aos filtros aplicados.</p>';
}
async function carregarDemandaSalva(id){
  if(bancoAbas.SHRPNT?.linhas?.length && bancoAbas.SHRPNT.alterado &&
     !await confirmarAcao('Há alterações não salvas em VALIDAR. Deseja substituir a tabela pela demanda histórica?', 'Substituir por demanda histórica', 'Substituir'))return;
  await executar('Carregando demanda salva…',async()=>{
    const res=await api('/historico/carregar',{demanda_id:id});
    await lerEstado();
    mostrarPagina('shrpnt');
    toast('Demanda carregada',fmt(res.linhas)+' linhas restauradas em VALIDAR.');
  });
}
function renderDetalhes(reiniciar=true){
  if(reiniciar)paginaHistorico=0;
  const lista=registrosVisiveis(),base=$('#historyRows');
  renderDemandas(lista);
  const cabecalhos=[...new Set(lista.flatMap(r=>r.cabecalhos||[]))];
  const paginas=lista.slice(paginaHistorico*POR_PAGINA,(paginaHistorico+1)*POR_PAGINA);
  const head=['DATA','ÁREA','SALVO EM',...cabecalhos,'CN52N'];
  const td=(v)=>'<td>'+esc(v==null?'':String(v))+'</td>';
  const linhas=paginas.map(r=>{
    const vals=cabecalhos.map(c=>{const i=(r.cabecalhos||[]).indexOf(c);return i>=0?(r.linha?.[i]??''):''});
    const statusIdx=cabecalhos.findIndex(c=>String(c).trim().toUpperCase()==='STATUS');
    const cn=r.validacoes?.length?'<span class="cn-dots">'+r.validacoes.map((v,i)=>'<i class="cn-dot '+(v===true?'ok':v===false?'bad':'na')+'" title="'+esc(VALIDACAO_NOMES[i]||('Critério '+(i+1)))+'"></i>').join('')+'</span>':'—';
    return '<tr>'+td(dataBR(r.data))+td(r.area)+td(new Date(r.hora).toLocaleString('pt-BR'))+
      vals.map((v,i)=>i===statusIdx?'<td>'+badgeStatusHTML(v)+'</td>':td(v)).join('')+'<td>'+cn+'</td></tr>';
  }).join('');
  base.innerHTML=lista.length?
    '<div class="dataScroll"><table class="t compact"><thead><tr>'+head.map(x=>'<th>'+esc(x)+'</th>').join('')+'</tr></thead><tbody>'+linhas+'</tbody></table></div>':
    '<p class="semLinhas">Nenhuma solicitação salva neste período.</p>';
  if(lista.length>POR_PAGINA)base.append(criarPaginador(paginaHistorico,lista.length,POR_PAGINA,n=>{paginaHistorico=n;renderDetalhes(false)}));
  $('#fromDate').value=isoDia(H.s);$('#toDate').value=isoDia(H.e);
  $('#btnExport').disabled=!lista.length;
}
function exportarHistorico(){
  const lista=registrosVisiveis();if(!lista.length)return;
  const cabecalhos=[...new Set(lista.flatMap(r=>r.cabecalhos||[]))];
  const titulos=['DATA','ÁREA','SALVO EM',...cabecalhos,'CN52N'];
  const matriz=[titulos,...lista.map(r=>[
    dataBR(r.data),r.area,new Date(r.hora).toLocaleString('pt-BR'),
    ...cabecalhos.map(c=>{const i=(r.cabecalhos||[]).indexOf(c);return i>=0?(r.linha?.[i]??''):''}),
    (r.validacoes||[]).map(v=>v===true?'SIM':v===false?'NÃO':'—').join(' | ')
  ])];
  const celula=v=>{let s=String(v??'');if(/^[=+@\\-\\t\\r]/.test(s))s="'"+s;return '"'+s.replaceAll('"','""')+'"';};
  const arquivo=new Blob(['\\ufeff',matriz.map(l=>l.map(celula).join(';')).join('\\r\\n')],{type:'text/csv;charset=utf-8'});
  const link=el('a');link.href=URL.createObjectURL(arquivo);link.download='atendimentos_'+isoDia(H.s)+'_'+isoDia(H.e)+'.csv';
  link.click();setTimeout(()=>URL.revokeObjectURL(link.href),1000);
}

$('#rangeForm').onsubmit=e=>{
  e.preventDefault();let a=diaISO($('#fromDate').value),b=diaISO($('#toDate').value);
  if(!Number.isFinite(a)||!Number.isFinite(b)||a>b||b>TODAY){notificarErro('Intervalo inválido','Informe um intervalo válido até hoje.');return}
  setRange(a,b,true);
};
$('#mesHistorico').onchange=e=>{
  if(!e.target.value)return;
  const [ano,mes]=e.target.value.split('-').map(Number);
  const inicio=dk(ano,mes-1,1);
  if(inicio>TODAY){notificarErro('Mês inválido','Escolha um mês até a data atual.');return}
  setRange(inicio,Math.min(TODAY,dk(ano,mes,0)),true);
};

function opcoesFiltroHistorico(campo){
  const mapa=new Map();
  if(campo==='material'){
    historicoLinhas.forEach(r=>{
      const codigo=String(r.material||'').trim();
      if(codigo&&!mapa.has(codigo))mapa.set(codigo,String(r.descricao||'').trim());
    });
    return [...mapa.entries()].sort((a,b)=>a[0].localeCompare(b[0],'pt-BR'));
  }
  return [...new Set(historicoLinhas.map(r=>String(r[campo]||'').trim()).filter(Boolean))]
    .sort((a,b)=>a.localeCompare(b,'pt-BR',{sensitivity:'base'}));
}
function atualizarLimpezaBusca(){
  [['pepSearch',H.pep],['obraSearch',H.obra],['mq',H.material]].forEach(([id,valor])=>{
    const botao=document.querySelector('[data-search-clear="'+id+'"]');
    if(botao)botao.style.display=String(valor||'').trim()?'grid':'none';
  });
}
function vincularFiltroHistorico(campo){
  const id=campo==='pep'?'pepSearch':campo==='obra'?'obraSearch':'mq';
  const sugId=campo==='pep'?'pepSug':campo==='obra'?'obraSug':'msug';
  const input=$('#'+id),box=$('#'+sugId);
  const chaveExata=campo==='pep'?'pepExato':campo==='obra'?'obraExata':'materialExato';
  const filtrarOpcoes=q=>{
    const termo=normBusca(q);
    const opcoes=opcoesFiltroHistorico(campo);
    if(campo==='material'){
      return opcoes.filter(([codigo,descricao])=>!termo||normBusca(codigo).includes(termo)||normBusca(descricao).includes(termo))
        .map(([codigo,descricao])=>({valor:codigo,label:codigo,sub:descricao}));
    }
    return opcoes.filter(valor=>!termo||normBusca(valor).includes(termo))
      .map(valor=>({valor,label:valor,sub:''}));
  };
  const abrir=()=>{
    const resultados=filtrarOpcoes(input.value);
    box.innerHTML=resultados.length
      ? resultados.map(o=>'<button type="button" data-value="'+esc(o.valor)+'">'+esc(o.label)+(o.sub?'<small>'+esc(o.sub)+'</small>':'')+'</button>').join('')
      : '<div style="padding:10px;color:var(--ink-3);font-size:12.5px">Nenhum registro encontrado.</div>';
    box.classList.add('open');
  };
  const atualizarDigitacao=()=>{
    H[campo]=input.value.trim();
    H[chaveExata]=false;
    if(campo==='material')H.m=-1;
    abrir();atualizarLimpezaBusca();renderHist(true);
  };
  input.addEventListener('focus',abrir);
  input.addEventListener('input',atualizarDigitacao);
  input.addEventListener('keydown',e=>{
    if(e.key==='Enter'){e.preventDefault();box.classList.remove('open');renderHist(true)}
    if(e.key==='Escape'){
      input.value=H[campo]||'';
      box.classList.remove('open');atualizarLimpezaBusca();
    }
  });
  box.addEventListener('pointerdown',e=>{
    const botao=e.target.closest('button[data-value]');
    if(!botao)return;
    e.preventDefault();
    H[campo]=botao.dataset.value;
    H[chaveExata]=true;
    if(campo==='material')H.m=-1;
    input.value=botao.dataset.value;
    box.classList.remove('open');
    atualizarLimpezaBusca();
    renderHist(true);
  });
  input.addEventListener('blur',()=>setTimeout(()=>box.classList.remove('open'),140));
}
vincularFiltroHistorico('pep');
vincularFiltroHistorico('obra');
vincularFiltroHistorico('material');
document.querySelectorAll('[data-search-clear]').forEach(botao=>{
  botao.addEventListener('click',e=>{
    e.preventDefault();e.stopPropagation();
    const id=botao.dataset.searchClear,input=$('#'+id);
    input.value='';
    if(id==='pepSearch'){H.pep='';H.pepExato=false;$('#pepSug').classList.remove('open')}
    else if(id==='obraSearch'){H.obra='';H.obraExata=false;$('#obraSug').classList.remove('open')}
    else {H.material='';H.materialExato=false;H.m=-1;$('#msug').classList.remove('open')}
    atualizarLimpezaBusca();renderHist(true);
  });
});
$('#pepSearch').value=H.pep;$('#obraSearch').value=H.obra;$('#mq').value=H.material;
atualizarLimpezaBusca();

async function iniciar(){
  await executar('Carregando o atendimento…',async()=>{
    await lerEstado();mostrarPagina('shrpnt');await carregarHistorico();renderHstat();
    document.documentElement.dataset.ready='1';
  });
}
iniciar();

$('#historyDemands').addEventListener('click',e=>{
  const b=e.target.closest('[data-demanda]');if(b)carregarDemandaSalva(b.dataset.demanda);
});
