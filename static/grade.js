let tabelaCompleta=true, colunasVisiveis=[], resumoAtivo=false, indiceItem=-1;
const camposResumo=[
    ['MATERIAL','MATERIAL'],
    ['DESCRICAO','DESCRICAO','DESCRIÇÃO'],
    ['QTD SOLICITADA','QTD SOLICITADA','QTD. SOLICITADA','QUANTIDADE SOLICITADA'],
    ['QTD ATENDIDA','QTD ATENDIDA','QUANTIDADE ATENDIDA'],
    ['STATUS','STATUS'],
    ['RESERVA','RESERVA'],
    ['ITEM RESERVA','ITEM RESERVA','ITEM DA RESERVA','ITEM'],
];

function datasetManualAtivo(){return !!bancoAbas.SHRPNT?.manual;}

// O SALDO LIVRE depende somente de PEP (critério por área), MATERIAL e
// QTD SOLICITADA. STATUS é o resultado usado diretamente pelo percentual;
// editar STATUS recalcula o percentual a partir do status sem apagar a análise.
function colunaAfetaCalculoSaldo(cabecalho){
    const nome=normalizar(cabecalho).replace(/[^A-Z0-9]/g,'');
    return new Set([
        'PEP','ELEMENTOPEP','MATERIAL',
        'QTDSOLICITADA','QUANTIDADESOLICITADA',
        'QTDNECESSARIA','QUANTIDADENECESSARIA'
    ]).has(nome);
}

function definirColunas(cabecalhos) {
    const nomes=cabecalhos.map(c=>normalizar(c).replace(/[^A-Z0-9]/g,''));
    function localizar(aliases){
        for(const nome of aliases){
            const i=nomes.indexOf(nome.replace(/[^A-Z0-9]/g,''));
            if(i>=0)return i;
        }
        return -1;
    }
    const resumo=camposResumo.map(([titulo,...aliases])=>({titulo,indice:localizar(aliases)})).filter(c=>c.indice>=0);
    resumoAtivo=moduloAtivo==='SHRPNT' && !tabelaCompleta && resumo.length>1;
    document.getElementById('tbl')?.classList.toggle('summary-mode', resumoAtivo);
    indiceItem=localizar(['ITEM RESERVA','ITEM DA RESERVA','ITEM']);
    colunasVisiveis=resumoAtivo?resumo:cabecalhos.map((titulo,indice)=>({titulo,indice}));
}
function htmlCadastroSHRPNT(linha, coluna, rowIndex, valor) {
    const d=bancoAbas.SHRPNT, area=d.area||'';
    const idxCentro=d.cabecalhos.findIndex(c=>normalizar(c)==='CENTRO WMS');
    const idxEmp=d.cabecalhos.findIndex(c=>normalizar(c)==='EMPREITEIRA');
    const idxReg=d.cabecalhos.findIndex(c=>normalizar(c)==='REGIONAL/ PARCEIRA');
    const isCentro=coluna===idxCentro;
    if(isCentro) return '<span class="readonly-value" title="Preenchido automaticamente pelo cadastro">'+escaparHTML(valor)+'</span>';
    const idxValidou=d.cabecalhos.findIndex(c=>normalizar(c).replace(/[^A-Z0-9]/g,'')==='VALIDOU');
    if(coluna===idxValidou) {
        const escolha=normalizar(valor)==='SIM'?'SIM':'NÃO';
        return '<button type="button" class="grid-select validou-trigger '+(escolha==='SIM'?'validou-sim':'validou-nao')+'" data-validou="1" data-row="'+rowIndex+'" data-col="'+coluna+'">'+escolha+'</button>';
    }
    if(coluna!==idxEmp && coluna!==idxReg) return null;
    const tipo=idxEmp>=0?'empreiteiras':'regionais_parceiras';
    const campo=idxEmp>=0?'empreiteira':'regional_parceira';
    const chaveArea=normalizar(area);
    const itens=(cadastrosSHRPNT[tipo]||[]).filter(x=>(x.areas||[]).some(a=>normalizar(a)===chaveArea));
    const selecionado=String(valor||'').trim();
    return '<button type="button" class="grid-select cadastro-trigger" data-cadastro="1" data-row="'+rowIndex+'" data-col="'+coluna+'" aria-label="Selecionar '+campo+'">'+(selecionado?escaparHTML(selecionado):'Selecione…')+'</button>';
}


function abrirSeletorValidou(ancora) {
    const d=bancoAbas.SHRPNT;
    const linha=Number(ancora.dataset.row), coluna=Number(ancora.dataset.col);
    const pop=document.getElementById('popStatus');
    closePops();
    pop.innerHTML=
        '<button type="button" class="pi validou-opcao sim" data-validou-valor="SIM">SIM</button>'+
        '<button type="button" class="pi validou-opcao nao" data-validou-valor="NÃO">NÃO</button>';
    pop.querySelectorAll('[data-validou-valor]').forEach(btn=>btn.addEventListener('click',async()=>{
        const valor=btn.dataset.validouValor;
        closePops();
        try {
            const resposta=await api('/editar_celula',{modulo:'SHRPNT',linha,coluna,valor});
            d.linhas[linha][coluna]=resposta.valor||valor;
            edicaoAplicada(d, false);
            aplicarFiltrosTabela();
        } catch(err) { notificarErro('Falha na operação', err.message); }
    }));
    const scroller=document.getElementById('tscroll');
    posicaoSeletorCadastro=[scroller.scrollTop,scroller.scrollLeft];
    pop.classList.add('open');
    placePop(pop,ancora.getBoundingClientRect(),false);
}

function abrirSeletorCadastro(ancora) {
    const d=bancoAbas.SHRPNT;
    const linha=Number(ancora.dataset.row), coluna=Number(ancora.dataset.col);
    const idxEmp=d.cabecalhos.findIndex(c=>normalizar(c)==='EMPREITEIRA');
    const tipo=idxEmp>=0?'empreiteiras':'regionais_parceiras';
    const campo=idxEmp>=0?'empreiteira':'regional_parceira';
    const area=normalizar(d.area||'');
    const itens=(cadastrosSHRPNT[tipo]||[]).filter(x=>(x.areas||[]).some(a=>normalizar(a)===area));
    const pop=document.getElementById('popStatus');
    closePops();
    pop.innerHTML='<div class="hd">Selecionar '+(idxEmp>=0?'empreiteira':'regional / parceira')+'</div>'+
        itens.map((x,i)=>'<button type="button" class="pi" data-cadastro-valor="'+i+'">'+escaparHTML(x[campo])+'</button>').join('')+
        (itens.length?'':'<div class="hd">Nenhuma opção cadastrada para esta área</div>');
    pop.querySelectorAll('[data-cadastro-valor]').forEach(btn=>btn.addEventListener('click',async()=>{
        const valor=itens[Number(btn.dataset.cadastroValor)]?.[campo]||'';
        closePops();
        try {
            const resp=await api('/shrpnt/selecionar-cadastro',{linha,valor});
            d.linhas[linha][coluna]=resp.valor;
            const ci=d.cabecalhos.findIndex(c=>normalizar(c)==='CENTRO WMS');
            if(ci>=0)d.linhas[linha][ci]=resp.centro_wms;
            edicaoAplicada(d);
            aplicarFiltrosTabela();
        } catch(err) { notificarErro('Falha na operação', err.message); }
    }));
    const scroller=document.getElementById('tscroll');
    posicaoSeletorCadastro=[scroller.scrollTop,scroller.scrollLeft];
    pop.classList.add('open');
    placePop(pop,ancora.getBoundingClientRect(),false);
}
let posicaoSeletorCadastro=null;

function celulaCN(validacoes){
    const regras=(validacoes||[]).slice(0,10);
    if(!regras.some(v=>typeof v==='boolean'))return '<td><span class="dots none">—</span></td>';
    const falhas=REGRAS.filter((_,i)=>regras[i]===false);
    return '<td><span class="dots" title="'+(falhas.length?'Divergências: '+falhas.join(', '):'Sem divergências nas regras avaliadas')+'">'+
        regras.map(v=>'<i class="'+(v===true?'':v===false?'bad':'nd')+'"></i>').join('')+'</span></td>';
}

async function editarCelula(td, forcarTexto) {
    if (!td || td.classList.contains("cell-editing")) return;
    // A coluna STATUS do SHRPNT só aceita ENCAMINHAR, SEM SALDO ou ANALISAR.
    if (!forcarTexto && celulaEhStatus(td) && !datasetManualAtivo()) { abrirSeletorStatus(td); return; }
    if (datasetManualAtivo() && celulaEhStatus(td)) return;
    var modulo = moduloAtivo;
    var linha = Number(td.getAttribute("data-row"));
    var coluna = Number(td.getAttribute("data-col"));
    var dataset = bancoAbas[modulo];
    if (!dataset || !dataset.linhas || !dataset.linhas[linha]) return;

    var original = String(dataset.linhas[linha][coluna] ?? "");
    var editor = document.createElement("input");
    editor.type = "text";
    editor.className = "cell-editor";
    editor.value = original;
    editor.setAttribute("aria-label", "Editar célula");
    td.classList.add("cell-editing");
    td.replaceChildren(editor);
    editor.focus();
    editor.select();

    var finalizado = false;
    async function concluir(salvar) {
        if (finalizado) return;
        finalizado = true;
        var novoValor = editor.value;
        if (!salvar || novoValor === original) {
            td.classList.remove("cell-editing");
            aplicarFiltrosTabela();
            return;
        }

        editor.disabled = true;
        try {
            var resposta = await requisicaoEdicao("/editar_celula", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ modulo: modulo, linha: linha, coluna: coluna, valor: novoValor })
            });
            var resultado = await resposta.json();
            if (!resposta.ok) throw new Error(resultado.erro || "Não foi possível salvar a alteração.");

            dataset.linhas[linha][coluna] = novoValor;
            if (Array.isArray(resultado.validacoes)) dataset.validacoes = resultado.validacoes;
            td.classList.remove("cell-editing");
            aplicarFiltrosTabela();
            const invalidarSaldo=modulo==='SHRPNT' && colunaAfetaCalculoSaldo(dataset.cabecalhos?.[coluna]||'');
            edicaoAplicada(dataset,invalidarSaldo);
            document.getElementById("statusBar").innerText = "Alteração salva na sessão atual.";
        } catch (erro) {
            td.classList.remove("cell-editing");
            aplicarFiltrosTabela();
            notificarErro('Falha ao salvar a célula', erro.message);
        }
    }

    editor.addEventListener("keydown", function(evento) {
        if (evento.key === "Enter") { evento.preventDefault(); editor.blur(); }
        if (evento.key === "Escape") { evento.preventDefault(); concluir(false); }
    });
    editor.addEventListener("blur", function() { concluir(true); });
}

// =========================================================================
// SELEÇÃO DE CÉLULAS, CTRL+C / CTRL+V E PREENCHIMENTO EM MASSA
// =========================================================================
function iniciarSelecaoCelula(evento, td) {
    if (!td || td.classList.contains("cell-editing") || evento.button !== 0) return;
    var linha = Number(td.dataset.row);
    var coluna = Number(td.dataset.col);
    if (evento.shiftKey && selecaoCelulas) {
        selecaoCelulas.endRow = linha;
        selecaoCelulas.endCol = coluna;
    } else {
        selecaoCelulas = { anchorRow: linha, anchorCol: coluna, endRow: linha, endCol: coluna, rowIds: [linha] };
    }
    arrastandoSelecao = true;
    capturarLinhasSelecaoVisiveis();
    atualizarDestaqueSelecao();
    evento.preventDefault();
}

function estenderSelecaoCelula(evento, td) {
    if (!arrastandoSelecao || !selecaoCelulas || !td) return;
    selecaoCelulas.endRow = Number(td.dataset.row);
    selecaoCelulas.endCol = Number(td.dataset.col);
    capturarLinhasSelecaoVisiveis();
    atualizarDestaqueSelecao();
}

function capturarLinhasSelecaoVisiveis() {
    if (!selecaoCelulas) return;
    var trs = Array.from(document.querySelectorAll("#tbody tr"));
    var indiceAncora = trs.findIndex(function(tr) { return Number(tr.dataset.rowIndex) === selecaoCelulas.anchorRow; });
    var indiceFinal = trs.findIndex(function(tr) { return Number(tr.dataset.rowIndex) === selecaoCelulas.endRow; });
    if (indiceAncora < 0 || indiceFinal < 0) return;
    var inicio = Math.min(indiceAncora, indiceFinal);
    var fim = Math.max(indiceAncora, indiceFinal);
    selecaoCelulas.rowIds = trs.slice(inicio, fim + 1).map(function(tr) { return Number(tr.dataset.rowIndex); });
    selecaoCelulas.pasteStartRow = selecaoCelulas.rowIds[0];
}

document.addEventListener("mouseup", function() { arrastandoSelecao = false; });

function obterIntervaloSelecionado() {
    if (!painelTabela() || !selecaoCelulas || !Array.isArray(selecaoCelulas.rowIds) || !selecaoCelulas.rowIds.length) return null;
    return {
        linhas: selecaoCelulas.rowIds.slice(),
        colIni: Math.min(selecaoCelulas.anchorCol, selecaoCelulas.endCol),
        colFim: Math.max(selecaoCelulas.anchorCol, selecaoCelulas.endCol),
        inicioVisual: 0,
        pasteStartRow: selecaoCelulas.pasteStartRow
    };
}

function atualizarDestaqueSelecao() {
    var tbody = document.getElementById("tbody");
    if (!tbody) return;
    tbody.querySelectorAll("td.cell-selected,td.cell-selection-anchor").forEach(function(td) {
        td.classList.remove("cell-selected", "cell-selection-anchor");
    });
    var intervalo = obterIntervaloSelecionado();
    if (!intervalo) return;
    intervalo.linhas.forEach(function(linha) {
        for (var col = intervalo.colIni; col <= intervalo.colFim; col++) {
            var td = tbody.querySelector('td[data-row="' + linha + '"][data-col="' + colunasVisiveis[col].indice + '"]');
            if (td) td.classList.add("cell-selected");
        }
    });
    var ancora = tbody.querySelector('td[data-row="' + selecaoCelulas.anchorRow + '"][data-col="' + colunasVisiveis[selecaoCelulas.anchorCol].indice + '"]');
    if (ancora) ancora.classList.add("cell-selection-anchor");
    var total = intervalo.linhas.length * (intervalo.colFim - intervalo.colIni + 1);
    document.getElementById("statusBar").innerText = total + " célula(s) selecionada(s) · Ctrl+C copiar · Ctrl+V colar · Ctrl+D preencher abaixo";
}

document.addEventListener("copy", function(evento) {
    var ativo = document.activeElement;
    if (ativo && (ativo.tagName === "INPUT" || ativo.tagName === "TEXTAREA" || ativo.isContentEditable)) return;
    var intervalo = obterIntervaloSelecionado();
    if (!intervalo || !intervalo.linhas.length || !evento.clipboardData) return;
    var dataset = bancoAbas[moduloAtivo];
    var texto = intervalo.linhas.map(function(linha) {
        var dados = dataset.linhas[linha] || [];
        var celulas = [];
        for (var col = intervalo.colIni; col <= intervalo.colFim; col++) {
            celulas.push(String(dados[colunasVisiveis[col].indice] ?? ""));
        }
        return celulas.join("\t");
    }).join("\r\n");
    evento.clipboardData.setData("text/plain", texto);
    evento.preventDefault();
    document.getElementById("statusBar").innerText = intervalo.linhas.length * (intervalo.colFim - intervalo.colIni + 1) + " célula(s) copiadas.";
});

document.addEventListener("paste", async function(evento) {
    var ativo = document.activeElement;
    if (ativo && (ativo.tagName === "INPUT" || ativo.tagName === "TEXTAREA" || ativo.isContentEditable)) return;
    var intervalo = obterIntervaloSelecionado();
    if (!intervalo || !evento.clipboardData) return;
    var texto = evento.clipboardData.getData("text/plain");
    if (texto === "") return;
    evento.preventDefault();
    var matriz = texto.replace(/\r\n/g, "\n").replace(/\r/g, "\n").split("\n");
    if (matriz.length && matriz[matriz.length - 1] === "") matriz.pop();
    matriz = matriz.map(function(linha) { return linha.split("\t"); });
    var valorUnico = matriz.length === 1 && matriz[0].length === 1;
    var dataset = bancoAbas[moduloAtivo];
    var trs = Array.from(document.querySelectorAll("#tbody tr"));
    var inicioVisual = trs.findIndex(function(tr) { return Number(tr.dataset.rowIndex) === intervalo.pasteStartRow; });
    var colInicial = intervalo.colIni;
    if (inicioVisual < 0) {
        notificarErro('Seleção indisponível','A célula inicial da seleção não está visível. Selecione novamente após aplicar os filtros.');
        return;
    }
    var destinos = [];

    if (valorUnico && intervalo.linhas.length * (intervalo.colFim - intervalo.colIni + 1) > 1) {
        intervalo.linhas.forEach(function(linha) {
            for (var col = intervalo.colIni; col <= intervalo.colFim; col++) {
                destinos.push({ linha: linha, coluna: colunasVisiveis[col].indice, valor: matriz[0][0] });
            }
        });
    } else {
        for (var r = 0; r < matriz.length; r++) {
            var tr = trs[inicioVisual + r];
            var linhaDestino = datasetManualAtivo()
                ? intervalo.pasteStartRow + r
                : (tr ? Number(tr.dataset.rowIndex) : -1);
            if (linhaDestino < 0) break;
            for (var c = 0; c < matriz[r].length; c++) {
                var colDestino = colInicial + c;
                if (colDestino >= colunasVisiveis.length) break;
                destinos.push({ linha: linhaDestino, coluna: colunasVisiveis[colDestino].indice, valor: matriz[r][c] });
            }
        }
    }
    await salvarEdicaoEmMassa(destinos);
});

async function salvarEdicaoEmMassa(alteracoes) {
    if (!alteracoes.length) return;
    var dataset = bancoAbas[moduloAtivo];
    try {
        var resposta = await requisicaoEdicao("/editar_celulas", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ modulo: moduloAtivo, alteracoes: alteracoes })
        });
        var resultado = await resposta.json();
        if (!resposta.ok) throw new Error(resultado.erro || "Não foi possível aplicar a colagem.");
        resultado.alteracoes.forEach(function(item) {
            if (dataset.linhas[item.linha]) dataset.linhas[item.linha][item.coluna] = item.valor;
        });
        if (Array.isArray(resultado.validacoes)) dataset.validacoes = resultado.validacoes;
        if (datasetManualAtivo() && dataset.linhas.length < Math.max(...alteracoes.map(a=>a.linha))+1) {
            dataset.linhas.length = Math.max(...alteracoes.map(a=>a.linha))+1;
        }
        // Atualiza o estado local incluindo as linhas que o servidor criou durante a colagem.
        if (datasetManualAtivo() && resultado.total) {
            await lerEstado();
            dataset = bancoAbas[moduloAtivo];
        }
        aplicarFiltrosTabela();
        const loteAfetaSaldo=moduloAtivo==='SHRPNT' && alteracoes.some(a=>
            colunaAfetaCalculoSaldo(dataset.cabecalhos?.[Number(a.coluna)]||'')
        );
        edicaoAplicada(dataset,loteAfetaSaldo);
        atualizarDestaqueSelecao();
        document.getElementById("statusBar").innerText = resultado.total + " célula(s) atualizadas.";
    } catch (erro) {
        notificarErro('Falha ao colar os dados', erro.message);
    }
}

async function preencherSelecaoParaBaixo() {
    var intervalo = obterIntervaloSelecionado();
    if (!intervalo || intervalo.linhas.length < 2) return;
    var dataset = bancoAbas[moduloAtivo];
    var linhaBase = intervalo.linhas[0];
    var alteracoes = [];
    for (var r = 1; r < intervalo.linhas.length; r++) {
        for (var col = intervalo.colIni; col <= intervalo.colFim; col++) {
            alteracoes.push({
                linha: intervalo.linhas[r],
                coluna: colunasVisiveis[col].indice,
                valor: String(dataset.linhas[linhaBase][colunasVisiveis[col].indice] ?? "")
            });
        }
    }
    await salvarEdicaoEmMassa(alteracoes);
}

document.addEventListener("keydown", function(evento) {
    var ativo = document.activeElement;
    if (ativo && (ativo.tagName === "INPUT" || ativo.tagName === "TEXTAREA" || ativo.isContentEditable)) return;
    var tecla = String(evento.key || "").toLowerCase();
    if ((evento.ctrlKey || evento.metaKey) && tecla === "d" && obterIntervaloSelecionado()) {
        evento.preventDefault();
        preencherSelecaoParaBaixo();
    }
});

// =========================================================================
// FILTRO MULTI-SELEÇÃO POR COLUNA, NO ESTILO DO EXCEL
function abrirFiltroLista(evento,botao){evento.preventDefault();evento.stopPropagation();document.getElementById('colorFilterMenu')?.classList.remove('open');colunaFiltroMenuAberta=Number(botao.dataset.col);buscaFiltroMenu='';renderizarMenuFiltroLista(botao);}
function valoresUnicosColunaFiltro(col){
 const d=bancoAbas[moduloAtivo]||{};
 return [...new Set((d.linhas||[]).map(l=>String(l?.[Number(col)]??'').trim()))]
  .sort((a,b)=>a.localeCompare(b,'pt-BR',{numeric:true,sensitivity:'base'}));
}
function atualizarSelecionarTudoFiltroMenu(){
 const check=document.querySelector('#columnFilterMenu #filterSelectAll');
 if(!check || colunaFiltroMenuAberta===null)return;
 const valores=valoresUnicosColunaFiltro(colunaFiltroMenuAberta);
 const excluidos=(filtrosListaPorModulo[moduloAtivo]||{})[String(colunaFiltroMenuAberta)]||[];
 const excluidosSet=new Set(excluidos);
 const selecionados=valores.reduce((n,v)=>n+(excluidosSet.has(v)?0:1),0);
 check.checked=valores.length>0 && selecionados===valores.length;
 check.indeterminate=selecionados>0 && selecionados<valores.length;
 check.disabled=valores.length===0;
 document.querySelectorAll('#columnFilterMenu .column-filter-options input[type=checkbox]').forEach(input=>{
  input.checked=!excluidosSet.has(input.value);
 });
}
function renderizarMenuFiltroLista(ancora){
 const col=colunaFiltroMenuAberta,menu=document.getElementById('columnFilterMenu');
 const valores=valoresUnicosColunaFiltro(col);
 const excluidos=(filtrosListaPorModulo[moduloAtivo]||{})[String(col)]||[];
 const termo=normalizar(buscaFiltroMenu),itens=valores.filter(v=>normalizar(v).includes(termo));
 menu.innerHTML='<div class="column-filter-head"><b>Filtrar valores</b><button type="button" class="column-filter-close" onclick="fecharFiltroLista()">×</button></div>'+ 
 '<input class="column-filter-search" type="search" placeholder="Buscar..." value="'+escaparHTML(buscaFiltroMenu)+'" oninput="buscaFiltroMenu=this.value;filtrarOpcoesMenu(this.value)">'+
 '<label class="column-filter-select-all"><input id="filterSelectAll" type="checkbox" onchange="selecionarValoresFiltro(this.checked)"><span>(Selecionar Tudo)</span></label>'+ 
 '<div class="column-filter-options">'+(itens.map(v=>'<label><input type="checkbox" value="'+escaparHTML(v)+'" '+(!excluidos.includes(v)?'checked':'')+' onchange="alternarValorFiltro(this)"><span>'+escaparHTML(v)+'</span></label>').join('')||'<small>Nenhum valor encontrado</small>')+'</div>'+ 
 '<div class="column-filter-foot"><button type="button" class="column-filter-clear" onclick="limparFiltroColuna()">Limpar filtros desta coluna</button><button type="button" class="column-filter-done" onclick="fecharFiltroLista()">Concluir</button></div>';
 atualizarSelecionarTudoFiltroMenu();
 const rect=ancora?.getBoundingClientRect()||{left:10,bottom:50};menu.classList.add('open');menu.style.left=Math.max(8,Math.min(rect.left,window.innerWidth-280))+'px';menu.style.top=Math.max(8,Math.min(rect.bottom+5,window.innerHeight-390))+'px';
}
function salvarFiltrosLista(){try{localStorage.setItem('solicitacao_filtros_colunas_v2',JSON.stringify(filtrosListaPorModulo));}catch(erro){console.warn('Não foi possível persistir os filtros de coluna neste perfil:',erro);}}
function filtrarOpcoesMenu(termo){
 const q=normalizar(termo),col=String(colunaFiltroMenuAberta);
 const valores=valoresUnicosColunaFiltro(col);
 const correspondentes=valores.filter(v=>normalizar(v).includes(q));
 // Ao pesquisar, restringe a seleção aos resultados encontrados. Valores fora
 // da busca ficam excluídos, evitando que a tabela continue mostrando tudo.
 if(q && colunaFiltroMenuAberta!==null){
  if(!filtrosListaPorModulo[moduloAtivo])filtrosListaPorModulo[moduloAtivo]={};
  const encontrados=new Set(correspondentes);
  const excluidos=valores.filter(v=>!encontrados.has(v));
  if(excluidos.length)filtrosListaPorModulo[moduloAtivo][col]=excluidos;
  else delete filtrosListaPorModulo[moduloAtivo][col];
  salvarFiltrosLista();
  const b=document.querySelector('.color-filter-trigger[data-col="'+col+'"]');
  if(b)b.classList.toggle('active',excluidos.length>0);
  aplicarFiltrosTabela();
  atualizarFiltroVisivel();
 }
 document.querySelectorAll('#columnFilterMenu .column-filter-options label').forEach(el=>{
  el.hidden=!normalizar(el.textContent).includes(q);
 });
 atualizarSelecionarTudoFiltroMenu();
}
function alternarValorFiltro(input){
 const col=String(colunaFiltroMenuAberta);
 if(!filtrosListaPorModulo[moduloAtivo])filtrosListaPorModulo[moduloAtivo]={};
 let excluidos=filtrosListaPorModulo[moduloAtivo][col]||[];
 excluidos=input.checked?excluidos.filter(v=>v!==input.value):[...new Set([...excluidos,input.value])];
 if(excluidos.length)filtrosListaPorModulo[moduloAtivo][col]=excluidos;else delete filtrosListaPorModulo[moduloAtivo][col];
 salvarFiltrosLista();
 const b=document.querySelector('.color-filter-trigger[data-col="'+col+'"]');if(b)b.classList.toggle('active',excluidos.length>0);
 aplicarFiltrosTabela();atualizarFiltroVisivel();atualizarSelecionarTudoFiltroMenu();
}
function selecionarValoresFiltro(todos){
 const col=String(colunaFiltroMenuAberta),vals=valoresUnicosColunaFiltro(col);
 if(!filtrosListaPorModulo[moduloAtivo])filtrosListaPorModulo[moduloAtivo]={};
 if(todos)delete filtrosListaPorModulo[moduloAtivo][col];
 else if(vals.length)filtrosListaPorModulo[moduloAtivo][col]=vals;
 else delete filtrosListaPorModulo[moduloAtivo][col];
 salvarFiltrosLista();aplicarFiltrosTabela();atualizarFiltroVisivel();
 const b=document.querySelector('.color-filter-trigger[data-col="'+col+'"]');if(b)b.classList.toggle('active',!!filtrosListaPorModulo[moduloAtivo][col]?.length);
 atualizarSelecionarTudoFiltroMenu();
}
function limparFiltroColuna(){const col=String(colunaFiltroMenuAberta);if(filtrosListaPorModulo[moduloAtivo])delete filtrosListaPorModulo[moduloAtivo][col];salvarFiltrosLista();fecharFiltroLista();construirCabecalhoEFiltrar();atualizarFiltroVisivel();toast('Filtro removido','O filtro desta coluna foi limpo.');}
function fecharFiltroLista(){const m=document.getElementById('columnFilterMenu');if(m)m.classList.remove('open');colunaFiltroMenuAberta=null;}
document.addEventListener('click',e=>{if(!e.target.closest('#columnFilterMenu')&&!e.target.closest('.color-filter-trigger'))fecharFiltroLista();});

// FILTRO POR COR NAS COLUNAS DE VALIDAÇÃO W:AD
// =========================================================================
function abrirFiltroCor(evento, botao) {
    evento.preventDefault();
    evento.stopPropagation();
    var col = Number(botao.dataset.col);
    fecharFiltroLista();
    colunaFiltroCorAberta = col;
    var menu = document.getElementById("colorFilterMenu");
    var rect = botao.getBoundingClientRect();
    menu.classList.add("open");
    menu.style.left = Math.max(8, Math.min(rect.left - 118, window.innerWidth - 172)) + "px";
    menu.style.top = Math.min(rect.bottom + 5, window.innerHeight - 150) + "px";
    var atual = (filtrosCorPorModulo[moduloAtivo] || {})[col] || "";
    menu.querySelectorAll("button").forEach(function(btn) {
        var valor = btn.getAttribute("data-color") || "";
        btn.classList.toggle("is-active", valor === atual);
    });
}

function definirFiltroCor(evento, cor) {
    evento.preventDefault();
    evento.stopPropagation();
    if (colunaFiltroCorAberta === null) return;
    if (!filtrosCorPorModulo[moduloAtivo]) filtrosCorPorModulo[moduloAtivo] = {};
    if (!cor) delete filtrosCorPorModulo[moduloAtivo][colunaFiltroCorAberta];
    else filtrosCorPorModulo[moduloAtivo][colunaFiltroCorAberta] = cor;
    localStorage.setItem('solicitacao_filtros_cor_v2',JSON.stringify(filtrosCorPorModulo));
    fecharFiltroCor();
    document.querySelectorAll(".color-filter-trigger").forEach(function(btn) {
        btn.classList.toggle("active", Object.prototype.hasOwnProperty.call(filtrosCorPorModulo[moduloAtivo] || {}, btn.dataset.col));
    });
    aplicarFiltrosTabela();
}

function fecharFiltroCor() {
    var menu = document.getElementById("colorFilterMenu");
    if (menu) menu.classList.remove("open");
    colunaFiltroCorAberta = null;
}

document.addEventListener("click", function(evento) {
    if (!evento.target.closest("#colorFilterMenu") && !evento.target.closest(".color-filter-trigger")) fecharFiltroCor();
});
document.addEventListener("keydown", function(evento) {
    if (evento.key === "Escape") fecharFiltroCor();
});

// =========================================================================
// CONSTRUÇÃO DE CABEÇALHO + FILTROS INDIVIDUAIS POR COLUNA (TODAS AS ABAS)
// =========================================================================
function construirCabecalhoEFiltrar() {
    
    var dataset = bancoAbas[moduloAtivo] || { cabecalhos: [], linhas: [], parciais: [] };
    var cabecalhos = dataset.cabecalhos || [];
    var linhas = dataset.linhas || [];
    var permiteAcoesLinha = moduloAtivo === 'AJUSTES' || (moduloAtivo === 'SHRPNT' && dataset.manual);

    var emptyState = document.getElementById('empty');
    var grid = document.getElementById('tbl');
    var thead = document.getElementById('thead');

    if (linhas.length === 0 && !dataset.manual && moduloAtivo !== "AJUSTES") {
        grid.style.display = "none";
        emptyState.classList.add("show"); tbodyVazio();
        document.getElementById('tfL').innerText = "0 linhas exibidas";
        return;
    }

    emptyState.classList.remove("show");
    grid.style.display = "table";

    // TÍTULOS + FILTRO DE TEXTO. W:AD TAMBÉM RECEBE FILTRO POR COR.
    var trTitulos = '<tr class="header-titles">';
    var inicioValidacaoCab = Number.isInteger(dataset.validacao_inicio) ? dataset.validacao_inicio : -1;
    var mapaCor = filtrosCorPorModulo[moduloAtivo] || {};
    definirColunas(cabecalhos);
    const filtrosLista=filtrosListaPorModulo[moduloAtivo]||{};
    for (const campo of colunasVisiveis) {
        const c=campo.indice;
        const ehValidacaoCor = moduloAtivo === "SHRPNT" && inicioValidacaoCab >= 0 && c >= inicioValidacaoCab && c < inicioValidacaoCab + 9;
        const ativo=ehValidacaoCor ? Object.prototype.hasOwnProperty.call(mapaCor,c) : (filtrosLista[c]||[]).length>0;
        const handler=ehValidacaoCor?'abrirFiltroCor':'abrirFiltroLista';
        const titulo=ehValidacaoCor?'Filtrar por validação':'Filtrar '+campo.titulo;
        const botao='<button type="button" class="color-filter-trigger'+(ativo?' active':'')+'" data-col="'+c+'" onclick="'+handler+'(event,this)" title="'+escaparHTML(titulo)+'" aria-label="'+escaparHTML(titulo)+'"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><path d="M4 5h16l-6.2 7.1v5.3l-3.6 1.9v-7.2L4 5Z"/></svg></button>';
        trTitulos+='<th><div class="th-inner"><span>'+escaparHTML(campo.titulo)+'</span>'+botao+'</div></th>';
    }
    if(permiteAcoesLinha)trTitulos=trTitulos.replace('<tr class="header-titles">','<tr class="header-titles"><th class="row-action-head"></th>');
    if(resumoAtivo)trTitulos+='<th class="cn-summary-head">CN52N</th>';
    trTitulos+='</tr>'; thead.innerHTML=trTitulos;

    if(!linhas.length) document.getElementById('tfL').innerText = '0 linhas exibidas';
    aplicarFiltrosTabela();
}

function aplicarFiltrosTabela() {
    var dataset = bancoAbas[moduloAtivo] || { cabecalhos: [], linhas: [], parciais: [] };
    var cabecalhos = dataset.cabecalhos || [];
    var linhas = dataset.linhas || [];
    var permiteAcoesLinha = moduloAtivo === 'AJUSTES' || (moduloAtivo === 'SHRPNT' && dataset.manual);
    var parciais = (moduloAtivo === "SHRPNT") ? (dataset.parciais || []) : [];

    if (linhas.length === 0 && !dataset.manual && moduloAtivo !== "AJUSTES") return;

    var termoGlobal = document.getElementById('q').value.toLowerCase().trim();

    // Coleta os filtros preenchidos em cada coluna
    var inputsColuna = document.querySelectorAll('#thead .col-filter-input');
    var filtrosAtivos = [];
    inputsColuna.forEach(function(inp) {
        var val = inp.value.toLowerCase().trim();
        if (val !== "") {
            filtrosAtivos.push({ colIndex: parseInt(inp.getAttribute('data-col'), 10), texto: val });
        }
    });
    var filtrosCorAtivos = filtrosCorPorModulo[moduloAtivo] || {};

    var idxStatus = -1;
    var idxQtdAtendida = -1;
    for (var c = 0; c < cabecalhos.length; c++) {
        var nomeCol = String(cabecalhos[c]).toUpperCase();
        if (nomeCol === "STATUS" && idxStatus === -1) idxStatus = c;
        if (nomeCol === "QTD ATENDIDA") idxQtdAtendida = c;
    }

    var tbody = document.getElementById('tbody');
    var htmlLinhas = "";
    var exibidas = 0;

    for (var r = 0; r < linhas.length; r++) {
        var linha = linhas[r];

        // 1. Verifica busca global
        if (termoGlobal !== "") {
            var bateuGlobal = linha.some(function(cel) {
                return String(cel !== null && cel !== undefined ? cel : "").toLowerCase().indexOf(termoGlobal) !== -1;
            });
            if (!bateuGlobal) continue;
        }

        // 2. Verifica filtros individuais de cada coluna
        var bateuColunas = true;
        for (var f = 0; f < filtrosAtivos.length; f++) {
            var filtro = filtrosAtivos[f];
            var valorCelula = String(linha[filtro.colIndex] !== null && linha[filtro.colIndex] !== undefined ? linha[filtro.colIndex] : "").toLowerCase();
            if (valorCelula.indexOf(filtro.texto) === -1) {
                bateuColunas = false;
                break;
            }
        }
        if (!bateuColunas) continue;
        var filtrosListaAtivos=filtrosListaPorModulo[moduloAtivo]||{},bateuLista=true;
        for(var colunaLista in filtrosListaAtivos){var selecionados=filtrosListaAtivos[colunaLista]||[];if(selecionados.includes(String(linha[Number(colunaLista)]??'').trim())){bateuLista=false;break;}}
        if(!bateuLista)continue;

        // FILTRO POR COR: TRUE=VERDE, FALSE=VERMELHO, NULL/UNDEFINED=SEM VALIDAÇÃO.
        var bateuCor = true;
        var validacoesParaFiltro = (dataset.validacoes && dataset.validacoes[r]) ? dataset.validacoes[r] : [];
        var inicioParaFiltro = Number.isInteger(dataset.validacao_inicio) ? dataset.validacao_inicio : -1;
        for (var chaveCor in filtrosCorAtivos) {
            if (!Object.prototype.hasOwnProperty.call(filtrosCorAtivos, chaveCor)) continue;
            var indiceColunaCor = Number(chaveCor) - inicioParaFiltro;
            var valorValidacao = indiceColunaCor >= 0 ? validacoesParaFiltro[indiceColunaCor] : null;
            var corSolicitada = filtrosCorAtivos[chaveCor];
            if ((corSolicitada === "green" && valorValidacao !== true) ||
                (corSolicitada === "red" && valorValidacao !== false) ||
                (corSolicitada === "none" && typeof valorValidacao === "boolean")) {
                bateuCor = false;
                break;
            }
        }
        if (!bateuCor) continue;

        // FILTRO RÁPIDO POR STATUS (pílulas da tabela / painel Status das Demandas)
        if (filtroStatusRapido && moduloAtivo === "SHRPNT" && idxStatus !== -1) {
            const statusAtual = classificarStatus(linha[idxStatus]);
            const correspondeStatus = filtroStatusRapido === "ag"
                ? (statusAtual === "ag" || statusAtual === "partial")
                : statusAtual === filtroStatusRapido;
            if (!correspondeStatus) continue;
        }

        exibidas++;
        var isParcial = parciais[r] === true;
        var validacoesLinha = (dataset.validacoes && dataset.validacoes[r]) ? dataset.validacoes[r] : [];
        var inicioValidacao = Number.isInteger(dataset.validacao_inicio) ? dataset.validacao_inicio : -1;

        htmlLinhas += '<tr data-row-index="' + r + '">';
        if (permiteAcoesLinha) htmlLinhas += '<td class="row-action-cell"><button type="button" class="row-delete-btn" data-delete-row="' + r + '" title="Excluir esta linha" aria-label="Excluir linha ' + (r + 1) + '">×</button></td>';
        for (const campo of colunasVisiveis) {
            const j=campo.indice;
            var val = (linha[j] !== null && linha[j] !== undefined) ? linha[j] : "";
            var conteudo = escaparHTML(val);
            var classesCelula = ["cell-editable"];
            const idxValidouCol=dataset.cabecalhos.findIndex(c=>normalizar(c).replace(/[^A-Z0-9]/g,'')==='VALIDOU');
            if(moduloAtivo==='SHRPNT' && j===idxValidouCol) classesCelula.push('cell-validou');
            if(moduloAtivo==='SHRPNT' && datasetManualAtivo()) {
                const cadastro=htmlCadastroSHRPNT(linha,j,r,val);
                if(cadastro!==null) { conteudo=cadastro; classesCelula.push('cell-cadastro'); }
            }
            if(resumoAtivo && campo.titulo==='Reserva' && indiceItem>=0)
                conteudo+='<span class="sm">'+esc(linha[indiceItem]??'')+'</span>';
            if(resumoAtivo && campo.titulo==='Descrição') classesCelula.push('desc');
            if(resumoAtivo && campo.titulo.startsWith('Qtd.')) classesCelula.push('num');
            var indiceValidacao = j - inicioValidacao;
            if (moduloAtivo === "SHRPNT" && j === idxStatus) classesCelula.push("cell-status");
            const ehCelulaMaterial = moduloAtivo === "SHRPNT" && normalizar(cabecalhos[j]) === "MATERIAL";
            if (ehCelulaMaterial && String(val).trim()) classesCelula.push("material-saldo-hover");
            const atributoSaldoMaterial = ehCelulaMaterial && String(val).trim()
                ? ' data-saldo-material="' + escaparHTML(String(val).trim()) + '"'
                : "";
            const tituloCelula = atributoSaldoMaterial ? "" : ' title="Arraste para selecionar · Ctrl+C copiar · Ctrl+V colar · Duplo clique editar"';

            if ((moduloAtivo === "SHRPNT" || moduloAtivo === "AJUSTES") && inicioValidacao >= 0 && indiceValidacao >= 0 && indiceValidacao < validacoesLinha.length && typeof validacoesLinha[indiceValidacao] === "boolean") {
                classesCelula.push(validacoesLinha[indiceValidacao] ? "cn52n-valid-cell" : "cn52n-invalid-cell");
            } else if (moduloAtivo === "SHRPNT" && j === idxStatus && val !== "") {
                conteudo = badgeStatusHTML(val);
            } else if (moduloAtivo === "SHRPNT" && j === idxQtdAtendida && val !== "" &&
                       idxStatus >= 0 && normalizar(linha[idxStatus]) === "ANALISAR" && isParcial) {
                classesCelula.push("qtd-parcial-alerta");
            }

            htmlLinhas += '<td class="' + classesCelula.join(" ") + '" data-row="' + r + '" data-col="' + j + '"' + atributoSaldoMaterial + tituloCelula + ' onmousedown="iniciarSelecaoCelula(event,this)" onmouseover="estenderSelecaoCelula(event,this)" onclick="if(this.classList.contains(&quot;cell-status&quot;)){event.stopPropagation();abrirSeletorStatus(this)}" ondblclick="editarCelula(this)">' + conteudo + '</td>';
        }
        if(resumoAtivo) htmlLinhas+=celulaCN(validacoesLinha).replace('<td>','<td class="cn-summary-cell">');
        htmlLinhas += "</tr>";
    }

    if (permiteAcoesLinha) {
        const colspanRodape=Math.max(1,colunasVisiveis.length)+1+(resumoAtivo?1:0);
        htmlLinhas += '<tr class="add-line-row"><td colspan="' + colspanRodape + '"><div class="add-line-actions">' +
          '<button type="button" class="add-line-btn" title="Adicionar linha" aria-label="Adicionar linha">+</button>' +
          '<button type="button" class="clear-visible-btn" data-clear-visible title="Limpar linhas visíveis" aria-label="Limpar linhas visíveis" style="display:' + (exibidas>0?'inline-flex':'none') + '">' +
          '<img src="https://cdn-icons-png.flaticon.com/512/626/626185.png" alt="" aria-hidden="true"></button>' +
          '</div></td></tr>';
    }
    tbody.innerHTML = htmlLinhas;
    tbody.querySelectorAll('button[data-cadastro]').forEach(btn=>btn.addEventListener('click',function(){
        abrirSeletorCadastro(this);
    }));
    tbody.querySelectorAll('button[data-validou]').forEach(btn=>btn.addEventListener('click',function(){
        abrirSeletorValidou(this);
    }));
    const addLine = tbody.querySelector('.add-line-btn');
    if (addLine) addLine.onclick = async function() {
        addLine.disabled = true;
        try {
            const emAjustes = moduloAtivo === 'AJUSTES';
            await api(emAjustes ? '/ajustes_reserva/adicionar-linha' : '/shrpnt/adicionar-linha', {});
            await lerEstado();
            if (!emAjustes) edicaoAplicada(bancoAbas.SHRPNT);
            aplicarFiltrosTabela();
            const datasetAtual = emAjustes ? bancoAbas.AJUSTES : bancoAbas.SHRPNT;
            const nova = tbody.querySelector('tr[data-row-index="' + (datasetAtual.linhas.length - 1) + '"]');
            if (nova) {
                nova.scrollIntoView({behavior: 'smooth', block: 'nearest'});
            }
        } catch (erro) {
            notificarErro('Não foi possível adicionar a linha', erro.message);
            addLine.disabled = false;
        }
    };
    if (selecaoCelulas && !(selecaoCelulas.rowIds || []).every(i => tbody.querySelector('tr[data-row-index="'+i+'"]'))) selecaoCelulas = null;
    atualizarFiltroVisivel();
    document.getElementById('tfL').innerText = exibidas + " de " + linhas.length + " linhas";
    atualizarDestaqueSelecao();
}

// =========================================================================
// TOOLTIP DISCRETO DE SALDO POR MATERIAL (SHRPNT)
// =========================================================================
(function inicializarTooltipSaldoMaterial(){
    let celulaAtiva = null;
    let requisicaoAtual = 0;
    const cache = new Map();
    const validadeCacheMs = 15000;

    const tooltip = document.createElement("div");
    tooltip.id = "saldoMaterialTooltip";
    tooltip.className = "saldo-material-tooltip";
    tooltip.hidden = true;
    document.body.appendChild(tooltip);

    function escapar(valor){
        return String(valor ?? "").replace(/[&<>"']/g, caractere => ({
            "&":"&amp;", "<":"&lt;", ">":"&gt;", '"':"&quot;", "'":"&#39;"
        }[caractere]));
    }

    function posicionar(celula){
        if(!celula || !document.contains(celula)) return;
        const rect = celula.getBoundingClientRect();
        const largura = tooltip.offsetWidth || 208;
        const altura = tooltip.offsetHeight || 150;
        const margem = 10;
        let esquerda = rect.left;
        if(esquerda + largura > window.innerWidth - margem)
            esquerda = window.innerWidth - largura - margem;
        esquerda = Math.max(margem, esquerda);
        let topo = rect.bottom + 7;
        if(topo + altura > window.innerHeight - margem)
            topo = rect.top - altura - 7;
        topo = Math.max(margem, Math.min(topo, window.innerHeight - altura - margem));
        tooltip.style.left = esquerda + "px";
        tooltip.style.top = topo + "px";
    }

    function mostrar(celula, html){
        if(celulaAtiva !== celula || !document.contains(celula)) return;
        tooltip.innerHTML = html;
        tooltip.hidden = false;
        posicionar(celula);
    }

    function renderizarDados(dados){
        if(!dados || !dados.ok || !dados.depositos){
            return '<div class="smt-title">SALDO DO MATERIAL</div>' +
                   '<div class="smt-error">' + escapar(dados?.erro || "SALDO INDISPONÍVEL") + '</div>';
        }
        const linhas = ["CD01","CD03","CD07"].map(deposito =>
            '<div class="smt-row"><span>' + deposito + '</span><strong>' +
            escapar(new Intl.NumberFormat("pt-BR",{maximumFractionDigits:3}).format(Number(dados.depositos[deposito] ?? 0))) +
            '</strong></div>'
        ).join("");
        return '<div class="smt-title">SALDO LIVRE</div>' + linhas;
    }

    async function consultar(celula, material, token){
        const chave = String(material).trim();
        const entrada = cache.get(chave);
        if(entrada && Date.now() - entrada.quando < validadeCacheMs){
            mostrar(celula, renderizarDados(entrada.dados));
            return;
        }
        mostrar(celula, '<div class="smt-title">SALDO LIVRE</div><div class="smt-loading">Consultando depósitos...</div>');
        try{
            const resposta = await fetch('/saldo_por_material?material=' + encodeURIComponent(chave), {cache:'no-store'});
            const dados = await resposta.json();
            if(!resposta.ok) throw new Error(dados.erro || "Não foi possível consultar o saldo.");
            cache.set(chave,{dados,quando:Date.now()});
            if(token === requisicaoAtual && celulaAtiva === celula)
                mostrar(celula,renderizarDados(dados));
        }catch(erro){
            if(token === requisicaoAtual && celulaAtiva === celula)
                mostrar(celula,'<div class="smt-title">SALDO LIVRE</div><div class="smt-error">' + escapar(erro.message) + '</div>');
        }
    }

    document.addEventListener("mouseover", evento => {
        const celula = evento.target.closest?.('#tbody td[data-saldo-material]');
        if(!celula || celula === celulaAtiva) return;
        const anterior = evento.relatedTarget?.closest?.('#tbody td[data-saldo-material]');
        if(anterior === celula) return;
        celulaAtiva = celula;
        const token = ++requisicaoAtual;
        consultar(celula, celula.dataset.saldoMaterial, token);
    });

    document.addEventListener("mouseout", evento => {
        const celula = evento.target.closest?.('#tbody td[data-saldo-material]');
        if(!celula) return;
        const destino = evento.relatedTarget?.closest?.('#tbody td[data-saldo-material]');
        if(destino === celula) return;
        if(celulaAtiva === celula){
            celulaAtiva = null;
            requisicaoAtual++;
            tooltip.hidden = true;
        }
    });

    window.addEventListener("scroll", () => {
        if(celulaAtiva){
            tooltip.hidden = true;
            celulaAtiva = null;
            requisicaoAtual++;
        }
    }, true);
})();


// Ações de exclusão da grade: delegação estável, instalada uma única vez.
// Os botões são recriados quando filtros/ordenação redesenham o tbody.
(function instalarAcoesExclusaoGrade(){
    const tbody = document.getElementById('tbody');
    if (!tbody || tbody.dataset.acoesExclusaoInstaladas === '1') return;
    tbody.dataset.acoesExclusaoInstaladas = '1';

    tbody.addEventListener('click', async function(evento){
        const botaoLote = evento.target.closest('[data-clear-visible]');
        const botaoLinha = evento.target.closest('[data-delete-row]');
        const botao = botaoLote || botaoLinha;
        if (!botao || !tbody.contains(botao)) return;
        evento.preventDefault();
        evento.stopPropagation();

        const emLote = !!botaoLote;
        const indices = emLote
            ? Array.from(tbody.querySelectorAll('tr[data-row-index]'))
                .map(tr => Number(tr.dataset.rowIndex)).filter(Number.isInteger)
            : [Number(botao.dataset.deleteRow)];
        if (!indices.length || indices.some(i => !Number.isInteger(i) || i < 0)) return;
        const emAjustes = moduloAtivo === 'AJUSTES';
        if (!emAjustes && !bancoAbas?.SHRPNT?.manual) {
            notificarErro('Exclusão indisponível','A exclusão está disponível somente para linhas inseridas manualmente em VALIDAR.');
            return;
        }
        // Exclusão de linhas é imediata, sem confirmação. A confirmação fica
        // reservada ao botão LIMPAR, conforme solicitado para evitar cliques extras.
        botao.disabled = true;
        try {
            const prefixo = emAjustes ? '/ajustes_reserva' : '/shrpnt';
            const resultado = emLote
                ? await api(prefixo + '/excluir-linhas', {linhas: indices})
                : await api(prefixo + '/excluir-linha', {linha: indices[0]});
            await lerEstado();
            mostrarTabela();
            if (emLote) {
                toast('Linhas removidas', `${resultado.excluidas || indices.length} linha(s) excluída(s).`);
            } else {
                toast('Linha excluída', emAjustes ? 'A linha foi removida de AJUSTES RESERVA.' : 'A demanda original permanece no histórico.');
            }
        } catch (erro) {
            notificarErro(emLote ? 'Não foi possível excluir as linhas visíveis' : 'Não foi possível excluir a linha', erro.message);
        } finally {
            if (botao.isConnected) botao.disabled = false;
        }
    });
})();
