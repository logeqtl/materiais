'use strict';
(() => {
  const botao = document.getElementById('btnAtualizacao');
  const indicador = document.getElementById('nbUpdate');
  if (!botao) return;

  let ultimaConsulta = null;
  let dialogoAbertoAutomaticamente = false;

  const escapar = (valor) => String(valor ?? '').replace(/[&<>"']/g, (c) => ({
    '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'
  })[c]);
  const tamanho = (bytes) => {
    const n = Number(bytes || 0);
    if (n < 1024) return n + ' B';
    if (n < 1024 * 1024) return (n / 1024).toFixed(1).replace('.', ',') + ' KB';
    return (n / (1024 * 1024)).toFixed(2).replace('.', ',') + ' MB';
  };

  async function consultar() {
    const resposta = await fetch('/atualizacao/consultar', { cache: 'no-store' });
    const dados = await resposta.json();
    if (!resposta.ok || !dados.ok) throw new Error(dados.erro || 'Não foi possível consultar o repositório.');
    ultimaConsulta = dados;
    botao.classList.toggle('update-available', !!dados.disponivel);
    if (indicador) indicador.classList.toggle('show', !!dados.disponivel);
    botao.dataset.tip = dados.disponivel
      ? 'ATUALIZAÇÃO DISPONÍVEL · VERSÃO ' + dados.versao_remota
      : 'ATUALIZAÇÃO DO SISTEMA';
    return dados;
  }

  function abrirDetalhes(dados) {
    const notas = (dados.notas || []).map(n => '<li>' + escapar(n) + '</li>').join('');
    const arquivos = (dados.arquivos || []).map(a => escapar(a.path)).join('<br>');
    const disponivel = !!dados.disponivel;
    const resumo = disponivel
      ? (dados.quantidade || 0) + ' arquivo(s) para atualizar · ' + tamanho(dados.bytes) + ' para baixar'
      : 'Nenhuma alteração pendente neste computador.';
    const corpo = `
      <div class="update-panel">
        <div class="update-version">
          <span class="sub">VERSÃO INSTALADA</span>
          <strong>${escapar(dados.versao_local)}</strong>
          ${disponivel ? '<span class="sub">Nova versão disponível: <b>' + escapar(dados.versao_remota) + '</b></span>' : '<span class="sub">Você já está utilizando a versão mais recente.</span>'}
        </div>
        ${notas ? '<div><b>O que mudou</b><ul class="update-notes">' + notas + '</ul></div>' : ''}
        <div class="sub">${escapar(resumo)}</div>
        ${arquivos ? '<details><summary>Arquivos que serão atualizados</summary><div class="update-files">' + arquivos + '</div></details>' : ''}
        ${disponivel ? '<div class="update-actions"><button type="button" class="btn pri" id="btnAplicarAtualizacao"><svg class="ic"><use href="#i-cloud-download"/></svg> BAIXAR E INSTALAR</button></div>' : ''}
      </div>`;
    dialogo('Atualização do sistema', corpo);
    const aplicar = document.getElementById('btnAplicarAtualizacao');
    if (aplicar) aplicar.addEventListener('click', iniciar);
  }

  async function iniciar() {
    if (typeof operacoes !== 'undefined' && operacoes > 0) {
      if (typeof toast === 'function') toast('Aguarde', 'Conclua a operação em andamento antes de atualizar.');
      return;
    }
    const aplicar = document.getElementById('btnAplicarAtualizacao');
    if (aplicar) { aplicar.disabled = true; aplicar.textContent = 'PREPARANDO ATUALIZAÇÃO…'; }
    try {
      const resposta = await fetch('/atualizacao/iniciar', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: '{}',
        cache: 'no-store'
      });
      const dados = await resposta.json();
      if (!resposta.ok || !dados.ok) throw new Error(dados.erro || 'Não foi possível iniciar a atualização.');
      const corpo = '<div class="update-panel"><p>A atualização foi preparada. O painel será fechado e reaberto automaticamente.</p><p class="sub">Se o Edge não retornar sozinho, abra novamente o atalho SOLICITAÇÃO DE MATERIAIS.</p></div>';
      dialogo('Instalando atualização', corpo);
    } catch (erro) {
      if (aplicar) { aplicar.disabled = false; aplicar.textContent = 'TENTAR NOVAMENTE'; }
      notificarErro('Falha na atualização', erro.message);
    }
  }

  botao.addEventListener('click', async () => {
    if (typeof operacoes !== 'undefined' && operacoes > 0) {
      if (typeof toast === 'function') toast('Aguarde', 'Conclua a operação em andamento antes de atualizar.');
      return;
    }
    botao.disabled = true;
    try {
      const dados = await consultar();
      abrirDetalhes(dados);
    } catch (erro) {
      dialogo('Atualização do sistema', '<p>Não foi possível consultar o GitHub agora.</p><p class="sub">' + escapar(erro.message) + '</p><p class="sub">O sistema continuará funcionando normalmente com a versão instalada.</p>');
    } finally {
      botao.disabled = false;
    }
  });

  // A consulta é feita em segundo plano, sem bloquear a abertura do painel.
  window.setTimeout(async () => {
    try {
      const dados = await consultar();
      if (dados.disponivel && !dialogoAbertoAutomaticamente) {
        dialogoAbertoAutomaticamente = true;
        abrirDetalhes(dados);
      }
    } catch (erro) {
      // Sem conexão ou GitHub indisponível: não interrompe o uso do sistema.
      console.info('Consulta de atualização indisponível:', erro.message);
    }
  }, 2200);
})();
