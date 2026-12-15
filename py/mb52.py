# -*- coding: utf-8 -*-
"""Automação MB52 exclusivamente no SAP Fiori usando Edge e Selenium/CDP."""

import os
import time
import socket
import subprocess
import sys
import urllib.request
import ctypes
import zipfile
from ctypes import wintypes
from contextlib import redirect_stdout, redirect_stderr
from pathlib import Path

from selenium import webdriver
from selenium.webdriver.edge.options import Options
from selenium.webdriver.common.by import By
from selenium.webdriver.common.keys import Keys
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC
from selenium.common.exceptions import (
    StaleElementReferenceException,
    NoSuchFrameException,
    WebDriverException,
)


# ============================================================
# CONFIGURAÇÕES
# ============================================================

PASTA_PROJETO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PERFIL_EDGE = os.path.join(PASTA_PROJETO, "edge")
PORTA_EDGE = 9222

HOST_SAP = "fiori-prds4.sap.equatorialenergia.com.br"

URL_BASE = (
    "https://fiori-prds4.sap.equatorialenergia.com.br:44383"
    "/sap/bc/ui2/flp?sap-client=300&sap-language=PT"
)

ROTA_MB52 = "Shell-startGUI?sap-system=FIORI_MENU&sap-ui2-tcode=MB52"
URL_MB52 = URL_BASE + "#" + ROTA_MB52

# Campos e botões da tela MB52
ID_MATERIAL = "M0:46:::1:34"
ID_SELECAO = "M0:46:::1:78"
ID_ELIMINAR = "M1:48::btn[16]"
ID_TRANSFERIR = "M1:48::btn[8]"

ID_CENTRO = "M0:46:::2:34"
ID_DEPOSITO = "M0:46:::3:34"
ID_SELECAO_MULTIPLA_DEPOSITO = "M0:46:::3:78"
ID_UPLOAD_CLIPBOARD = "M1:48::btn[24]"
ID_LOTE = "M0:46:::4:34"
ID_OPCAO = "M0:46:::23:2-buttonin"
ID_LAYOUT = "M0:46:::24:34"
ID_EXECUTAR = "M0:50::btn[8]"
ID_SAIR = "M0:55::btn[15]"

# Controles de exportação
ID_PLANILHA = "M0:48::btn[43]"
ID_NOME_EXPORTACAO = "M1:46:1::1:17"
ID_EXPORTAR = "M1:48::btn[20]"
ID_NOME_ARQUIVO = "popupDialogInputField"
ID_OK_EXPORTACAO = "UpDownDialogChoose"

NOME_ARQUIVO = "TEMP.xlsx"

ARGUMENTO_SEGUNDO_PLANO = "--mb52-background"
PASTA_LOG = os.path.join(PASTA_PROJETO, "log")
ARQUIVO_LOG = os.path.join(PASTA_LOG, "mb52.log")
ARQUIVO_STATUS = os.path.join(PASTA_LOG, "mb52_status.txt")

driver = None
FECHAR_ABA_AUTOMACAO = False
ABA_AUTOMACAO = None


# ============================================================
# DOWNLOAD
# ============================================================

def pasta_downloads():
    usuario = Path(os.environ.get("USERPROFILE", str(Path.home())))
    pasta = usuario / "Downloads"

    if not pasta.exists():
        raise FileNotFoundError(f"Pasta de Downloads não encontrada: {pasta}")

    print(f"USUÁRIO WINDOWS: {usuario.name}")
    print(f"PASTA DE DESTINO: {pasta}")
    return pasta


def preparar_arquivo():
    pasta = pasta_downloads()
    arquivo = pasta / NOME_ARQUIVO

    if not arquivo.exists():
        print("NENHUM ARQUIVO TEMP.xlsx ANTERIOR ENCONTRADO.")
        return arquivo

    print("ARQUIVO TEMP.xlsx JÁ EXISTE. TENTANDO REMOVER...")

    try:
        arquivo.unlink()
        print("ARQUIVO ANTERIOR REMOVIDO.")
        return arquivo

    except PermissionError as erro:
        print(f"TEMP.xlsx ESTÁ EM USO POR OUTRO PROCESSO ({erro}).")

    except OSError as erro:
        if getattr(erro, "winerror", None) not in (5, 32):
            raise
        print(f"TEMP.xlsx ESTÁ BLOQUEADO (WinError {getattr(erro, 'winerror', 'desconhecido')}).")

    marca_tempo = time.strftime("%Y%m%d_%H%M%S")
    nome_alternativo = f"TEMP_{marca_tempo}.xlsx"
    arquivo_alternativo = pasta / nome_alternativo
    sequencia = 1

    while arquivo_alternativo.exists():
        nome_alternativo = f"TEMP_{marca_tempo}_{sequencia:02d}.xlsx"
        arquivo_alternativo = pasta / nome_alternativo
        sequencia += 1

    print(f"NOVO NOME DE SAÍDA: {nome_alternativo}")
    return arquivo_alternativo


def aguardar_download(arquivo, tempo_limite=1200):
    """Aguarda o XLSX terminar, tolerando processamento lento do SAP/Edge."""
    print(f"AGUARDANDO CONCLUSÃO DO DOWNLOAD (ATÉ {tempo_limite // 60} MINUTOS)...")

    limite = time.time() + tempo_limite
    tamanho_anterior = -1
    leituras_estaveis = 0
    ultimo_aviso = 0

    while time.time() < limite:
        # Trata caixas de confirmação que possam aparecer durante a espera.
        tratar_dialogos_pendentes()

        temporarios = [
            arquivo.with_name(arquivo.name + ".crdownload"),
            arquivo.with_name(arquivo.name + ".tmp"),
            arquivo.with_name(arquivo.name + ".part"),
            arquivo.with_name(arquivo.name + ".download"),
        ]
        download_em_andamento = any(t.exists() for t in temporarios)

        if arquivo.exists() and not download_em_andamento:
            try:
                tamanho_atual = arquivo.stat().st_size
            except OSError:
                tamanho_atual = 0

            if tamanho_atual > 0 and tamanho_atual == tamanho_anterior:
                leituras_estaveis += 1
            else:
                leituras_estaveis = 0

            tamanho_anterior = tamanho_atual

            # XLSX é um arquivo ZIP. Só considera pronto quando o arquivo
            # estabilizou e a estrutura ZIP pode ser aberta.
            if leituras_estaveis >= 4:
                try:
                    if zipfile.is_zipfile(arquivo):
                        with zipfile.ZipFile(arquivo, "r") as planilha:
                            arquivo_corrompido = planilha.testzip()
                        if arquivo_corrompido is None:
                            print(f"DOWNLOAD CONCLUÍDO E VALIDADO: {arquivo}")
                            return arquivo
                except (OSError, zipfile.BadZipFile):
                    pass
        else:
            tamanho_anterior = -1
            leituras_estaveis = 0

        agora = time.time()
        if agora - ultimo_aviso >= 15:
            decorrido = int(agora - (limite - tempo_limite))
            print(f"DOWNLOAD AINDA EM PROCESSAMENTO... {decorrido}s decorridos.")
            atualizar_status("EM_EXECUCAO", f"Aguardando download do arquivo. {decorrido}s decorridos.")
            ultimo_aviso = agora

        time.sleep(1)

    raise TimeoutError(
        f"Download não concluído após {tempo_limite // 60} minutos. "
        f"Verifique o SAP e a pasta: {arquivo.parent}"
    )


# ============================================================
# GERENCIAMENTO ULTRA-RÁPIDO DO EDGE (SEM ITERAR ABAS)
# ============================================================

def edge_aberto():
    try:
        with socket.create_connection(("127.0.0.1", PORTA_EDGE), timeout=0.3):
            return True
    except OSError:
        return False


def localizar_edge():
    caminhos = [
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
    ]
    for caminho in caminhos:
        if os.path.exists(caminho):
            return caminho
    raise FileNotFoundError("Microsoft Edge não encontrado.")


def abrir_aba_via_processo_edge(url):
    """
    Se o Edge já está aberto no perfil SAP_EDGE, chamar o executável msedge.exe
    passando o mesmo --user-data-dir e a URL faz o próprio Windows abrir uma nova
    aba instantaneamente (0.05s) e já focada na URL da MB52, exatamente na mesma
    velocidade de quando o navegador estava fechado!
    """
    print("ABRINDO NOVA ABA INSTANTÂNEA DIRETO PELO EXECUTÁVEL DO EDGE...")
    subprocess.Popen([
        localizar_edge(),
        f"--remote-debugging-port={PORTA_EDGE}",
        f"--user-data-dir={PERFIL_EDGE}",
        "--no-first-run",
        "--no-default-browser-check",
        url,
    ])


def iniciar_edge():
    print("INICIANDO EDGE DIRETO NA MB52...")
    os.makedirs(PERFIL_EDGE, exist_ok=True)

    subprocess.Popen([
        localizar_edge(),
        f"--remote-debugging-port={PORTA_EDGE}",
        f"--user-data-dir={PERFIL_EDGE}",
        "--no-first-run",
        "--no-default-browser-check",
        "--disable-background-timer-throttling",
        "--disable-backgrounding-occluded-windows",
        "--disable-renderer-backgrounding",
        "--new-window",
        URL_MB52,
    ])

    limite = time.time() + 15
    while time.time() < limite:
        if edge_aberto():
            print("EDGE INICIADO NA PORTA 9222.")
            return
        time.sleep(0.15)

    raise RuntimeError("Não foi possível iniciar o Edge na porta 9222.")


def preparar_e_conectar_edge():
    """
    Conecta ao Edge e identifica a aba recém-criada pela diferença de handles.
    Não seleciona abas antigas apenas por estarem no final da lista.
    """
    global FECHAR_ABA_AUTOMACAO, ABA_AUTOMACAO

    ja_estava_aberto = edge_aberto()
    abas_anteriores = set()

    if ja_estava_aberto:
        options = Options()
        options.page_load_strategy = "none"
        options.add_experimental_option("debuggerAddress", f"127.0.0.1:{PORTA_EDGE}")
        nav = webdriver.Edge(options=options)
        abas_anteriores = set(nav.window_handles)

        abrir_aba_via_processo_edge(URL_MB52)
        FECHAR_ABA_AUTOMACAO = True
    else:
        iniciar_edge()
        options = Options()
        options.page_load_strategy = "none"
        options.add_experimental_option("debuggerAddress", f"127.0.0.1:{PORTA_EDGE}")
        nav = webdriver.Edge(options=options)
        FECHAR_ABA_AUTOMACAO = False

    nav.set_page_load_timeout(30)
    nav.set_script_timeout(20)

    print("AGUARDANDO A NOVA ABA DO FIORI...")
    limite = time.time() + 20
    aba_escolhida = None

    while time.time() < limite:
        try:
            abas_atuais = nav.window_handles
            novas_abas = [aba for aba in abas_atuais if aba not in abas_anteriores]

            for aba in reversed(novas_abas):
                try:
                    nav.switch_to.window(aba)
                    url_atual = nav.current_url.lower()
                    if "/sap/bc/ui2/flp" in url_atual:
                        aba_escolhida = aba
                        if "sap-ui2-tcode=mb52" in url_atual:
                            break
                except WebDriverException:
                    continue

            if aba_escolhida:
                break

        except WebDriverException:
            pass

        time.sleep(0.2)

    if not aba_escolhida:
        raise TimeoutError(
            "O Edge não disponibilizou uma nova aba do Fiori dentro de 20 segundos."
        )

    nav.switch_to.window(aba_escolhida)
    ABA_AUTOMACAO = aba_escolhida
    print(f"ABA DO FIORI IDENTIFICADA: {nav.current_url}")
    return nav


def destravar_fiori_instantaneo(navegador, segundos_decorridos):
    """
    Recupera a navegação exclusivamente pelo Fiori Launchpad.
    Nunca utiliza rota alternativa ao Fiori.
    """
    try:
        navegador.switch_to.default_content()
        estado = navegador.execute_script(
            """
            const rota = arguments[0];
            const urlMb52 = arguments[1];
            const href = window.location.href || "";
            const hash = window.location.hash || "";

            // Garante que a automação permaneça no Fiori Launchpad.
            if (!href.includes("/sap/bc/ui2/flp")) {
                window.location.replace(urlMb52);
                return "RETORNO_AO_FIORI";
            }

            // Aguarda o Shell do Fiori ficar disponível.
            if (!(window.sap && sap.ushell && sap.ushell.Container)) {
                return "AGUARDANDO_SHELL_FIORI";
            }

            // Se a rota da MB52 ainda não estiver definida, solicita a navegação
            // pelo serviço oficial de navegação do Fiori.
            if (!hash.toLowerCase().includes("sap-ui2-tcode=mb52")) {
                window.location.hash = "#" + rota;
                sap.ushell.Container.getServiceAsync("CrossApplicationNavigation")
                    .then(servico => servico.toExternal({ target: { shellHash: rota } }));
                return "NAVEGACAO_FIORI_MB52";
            }

            return "ROTA_FIORI_MB52_ATIVA";
            """,
            ROTA_MB52,
            URL_MB52,
        )
        if estado and estado not in ("AGUARDANDO_SHELL_FIORI", "ROTA_FIORI_MB52_ATIVA"):
            print(f"AÇÃO DE ROTEAMENTO: {estado}")
    except WebDriverException:
        pass


# ============================================================
# CONTEXTO DA MB52 (VARREDURA ULTRA-RÁPIDA)
# ============================================================

def controle_existe_js(navegador):
    try:
        return bool(
            navegador.execute_script(
                "return !!(document.getElementById(arguments[0]) || document.getElementById(arguments[1]));",
                ID_SELECAO,
                ID_MATERIAL,
            )
        )
    except WebDriverException:
        return False


def procurar_controles_em_iframes(navegador, profundidade=0, limite_profundidade=10):
    """
    Procura os campos da MB52 no documento atual e em iframes aninhados.
    Quando encontra os controles, mantém o Selenium no frame correto.
    """
    if controle_existe_js(navegador):
        return True

    if profundidade >= limite_profundidade:
        return False

    try:
        quantidade = len(navegador.find_elements(By.TAG_NAME, "iframe"))
    except WebDriverException:
        return False

    for indice in range(quantidade):
        entrou_no_frame = False
        try:
            frames = navegador.find_elements(By.TAG_NAME, "iframe")
            if indice >= len(frames):
                break

            navegador.switch_to.frame(frames[indice])
            entrou_no_frame = True

            if procurar_controles_em_iframes(
                navegador, profundidade + 1, limite_profundidade
            ):
                return True

            navegador.switch_to.parent_frame()
            entrou_no_frame = False

        except (
            StaleElementReferenceException,
            NoSuchFrameException,
            WebDriverException,
        ):
            if entrou_no_frame:
                try:
                    navegador.switch_to.parent_frame()
                except WebDriverException:
                    pass
            continue

    return False


def localizar_frame_mb52(navegador, tempo_limite=90):
    print("AGUARDANDO A INICIALIZAÇÃO DA MB52 NO FIORI...")
    inicio = time.time()
    limite = inicio + tempo_limite
    ultimo_destrave = 0

    while time.time() < limite:
        try:
            navegador.switch_to.default_content()

            if procurar_controles_em_iframes(navegador):
                print("CONTROLES DA MB52 LOCALIZADOS.")
                return

            agora = time.time()
            if agora - ultimo_destrave >= 2:
                destravar_fiori_instantaneo(navegador, agora - inicio)
                ultimo_destrave = agora

        except WebDriverException:
            pass

        time.sleep(0.25)

    navegador.switch_to.default_content()
    raise TimeoutError(
        "A rota Fiori da MB52 abriu, mas os campos da aplicação não foram encontrados "
        f"após {tempo_limite} segundos. Consulte o log para verificar a navegação."
    )


# ============================================================
# AÇÕES DIRETAS PELOS IDs HTML
# ============================================================

def localizar(elemento_id, tempo_limite=15):
    """Localiza um controle no frame SAP atualmente selecionado."""
    return WebDriverWait(driver, tempo_limite, poll_frequency=0.2).until(
        EC.presence_of_element_located((By.ID, elemento_id))
    )


def clicar_botao_dialogo(rotulos):
    """Clica em um botão visível de diálogo pelo texto/acessibilidade exatos."""
    try:
        botao = driver.execute_script(
            """
            const rotulos = arguments[0].map(v => String(v).trim().toLocaleUpperCase());
            const visivel = el => {
                if (!el) return false;
                const r = el.getBoundingClientRect();
                const s = getComputedStyle(el);
                return r.width > 0 && r.height > 0 && s.display !== 'none' &&
                       s.visibility !== 'hidden' && Number(s.opacity || 1) > 0;
            };
            const candidatos = Array.from(document.querySelectorAll(
                'button,[role="button"],input[type="button"],input[type="submit"],a,div.lsButton,span.lsButton'
            ));
            // Prioriza elementos dentro de uma janela/modal visível.
            const modais = Array.from(document.querySelectorAll(
                '[role="dialog"],[aria-modal="true"],.lsDialog,.lsPopup,.urPopup'
            )).filter(visivel);
            const ordenados = [];
            for (const modal of modais) {
                ordenados.push(...candidatos.filter(el => modal.contains(el)));
            }
            ordenados.push(...candidatos.filter(el => !ordenados.includes(el)));

            for (const el of ordenados) {
                if (!visivel(el)) continue;
                const texto = String(
                    el.innerText || el.textContent || el.value ||
                    el.getAttribute('aria-label') || el.getAttribute('title') || ''
                ).replace(/\\s+/g, ' ').trim().toLocaleUpperCase();
                const aria = String(el.getAttribute('aria-label') || '').trim().toLocaleUpperCase();
                const title = String(el.getAttribute('title') || '').trim().toLocaleUpperCase();
                if (rotulos.includes(texto) || rotulos.includes(aria) || rotulos.includes(title)) {
                    return el;
                }
            }
            return null;
            """,
            list(rotulos),
        )
        if not botao:
            return False

        identificacao = (
            botao.text.strip()
            or botao.get_attribute("aria-label")
            or botao.get_attribute("title")
            or "BOTÃO DE DIÁLOGO"
        )
        driver.execute_script("arguments[0].click();", botao)
        print(f"DIÁLOGO CONFIRMADO: {identificacao}")
        time.sleep(0.25)
        return True
    except WebDriverException:
        return False


def tratar_dialogos_pendentes():
    """Confirma diálogos simples que bloqueiam a sequência do SAP."""
    return clicar_botao_dialogo([
        "OK", "CONTINUAR", "CONFIRMAR", "PROSSEGUIR", "SIM",
        "YES", "CONTINUE", "CONFIRM", "SUBSTITUIR", "REPLACE"
    ])


def clicar(elemento_id, tempo_limite=30, tratar_apos=True):
    """Espera o controle ficar disponível, cuidando de diálogos intermediários."""
    limite = time.time() + tempo_limite
    ultimo_erro = None
    ultimo_status = time.time()

    while time.time() < limite:
        if time.time() - ultimo_status >= 20:
            atualizar_status("EM_EXECUCAO", f"Aguardando controle SAP: {elemento_id}")
            ultimo_status = time.time()
        try:
            elemento = driver.find_element(By.ID, elemento_id)
            if elemento.is_displayed() and elemento.is_enabled():
                try:
                    elemento.click()
                except WebDriverException:
                    driver.execute_script("arguments[0].click();", elemento)
                time.sleep(0.2)
                if tratar_apos:
                    tratar_dialogos_pendentes()
                return
        except WebDriverException as erro:
            ultimo_erro = erro

        # Só confirma um diálogo quando o controle esperado não está disponível.
        tratar_dialogos_pendentes()
        time.sleep(0.35)

    raise TimeoutError(
        f"Não foi possível clicar no controle {elemento_id} após {tempo_limite}s. "
        f"Último erro: {ultimo_erro}"
    )


def preencher(elemento_id, valor, tempo_limite=30):
    limite = time.time() + tempo_limite
    ultimo_erro = None

    while time.time() < limite:
        tratar_dialogos_pendentes()
        try:
            campo = driver.find_element(By.ID, elemento_id)
            if campo.is_displayed() and campo.is_enabled():
                campo.click()
                campo.send_keys(Keys.CONTROL, "a")
                campo.send_keys(Keys.BACKSPACE)
                if valor:
                    campo.send_keys(valor)
                campo.send_keys(Keys.TAB)

                WebDriverWait(driver, 10, poll_frequency=0.2).until(
                    lambda d: (d.find_element(By.ID, elemento_id).get_attribute("value") or "").strip() == valor
                )
                tratar_dialogos_pendentes()
                return
        except Exception as erro:
            ultimo_erro = erro
        time.sleep(0.35)

    raise TimeoutError(
        f"Não foi possível preencher {elemento_id} após {tempo_limite}s. "
        f"Último erro: {ultimo_erro}"
    )


def transferir():
    print("CLICANDO EM TRANSFERIR (F8)...")
    clicar(ID_TRANSFERIR, 60)

    limite = time.time() + 90
    while time.time() < limite:
        tratar_dialogos_pendentes()
        try:
            botoes = driver.find_elements(By.ID, ID_TRANSFERIR)
            botao_visivel = any(el.is_displayed() for el in botoes)
            centro_visivel = any(
                el.is_displayed() for el in driver.find_elements(By.ID, ID_CENTRO)
            )
            if not botao_visivel and centro_visivel:
                print("SELEÇÃO MÚLTIPLA FECHADA.")
                return
        except WebDriverException:
            pass
        time.sleep(0.3)

    raise TimeoutError("A seleção múltipla não fechou após confirmar com TRANSFERIR (F8).")


def copiar_para_clipboard(texto):
    """Copia texto Unicode para a área de transferência do Windows."""
    CF_UNICODETEXT = 13
    GMEM_MOVEABLE = 0x0002

    user32 = ctypes.WinDLL("user32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

    user32.OpenClipboard.argtypes = [wintypes.HWND]
    user32.OpenClipboard.restype = wintypes.BOOL
    user32.EmptyClipboard.restype = wintypes.BOOL
    user32.SetClipboardData.argtypes = [wintypes.UINT, wintypes.HANDLE]
    user32.SetClipboardData.restype = wintypes.HANDLE
    user32.CloseClipboard.restype = wintypes.BOOL

    kernel32.GlobalAlloc.argtypes = [wintypes.UINT, ctypes.c_size_t]
    kernel32.GlobalAlloc.restype = wintypes.HGLOBAL
    kernel32.GlobalLock.argtypes = [wintypes.HGLOBAL]
    kernel32.GlobalLock.restype = ctypes.c_void_p
    kernel32.GlobalUnlock.argtypes = [wintypes.HGLOBAL]
    kernel32.GlobalUnlock.restype = wintypes.BOOL
    kernel32.GlobalFree.argtypes = [wintypes.HGLOBAL]
    kernel32.GlobalFree.restype = wintypes.HGLOBAL

    dados = (texto + "\0").encode("utf-16-le")
    memoria = kernel32.GlobalAlloc(GMEM_MOVEABLE, len(dados))
    if not memoria:
        raise ctypes.WinError(ctypes.get_last_error())

    ponteiro = kernel32.GlobalLock(memoria)
    if not ponteiro:
        kernel32.GlobalFree(memoria)
        raise ctypes.WinError(ctypes.get_last_error())

    ctypes.memmove(ponteiro, dados, len(dados))
    kernel32.GlobalUnlock(memoria)

    if not user32.OpenClipboard(None):
        kernel32.GlobalFree(memoria)
        raise ctypes.WinError(ctypes.get_last_error())

    try:
        if not user32.EmptyClipboard():
            raise ctypes.WinError(ctypes.get_last_error())
        if not user32.SetClipboardData(CF_UNICODETEXT, memoria):
            raise ctypes.WinError(ctypes.get_last_error())
        # A partir daqui, o Windows é responsável por liberar a memória.
        memoria = None
    finally:
        user32.CloseClipboard()
        if memoria:
            kernel32.GlobalFree(memoria)


def selecionar_depositos():
    """Define CD01, CD03 e CD07 usando a importação por clipboard do SAP."""
    print("ABRINDO SELEÇÃO MÚLTIPLA DE DEPÓSITO...")
    clicar(ID_SELECAO_MULTIPLA_DEPOSITO, 15)

    print("LIMPANDO SELEÇÃO ANTERIOR DE DEPÓSITOS...")
    clicar(ID_ELIMINAR, 15)
    time.sleep(0.4)

    depositos = ["CD01", "CD03", "CD07"]
    print("COPIANDO DEPÓSITOS PARA A ÁREA DE TRANSFERÊNCIA...")
    copiar_para_clipboard("\r\n".join(depositos))

    print("IMPORTANDO DEPÓSITOS PELO BOTÃO DE CLIPBOARD DO SAP...")
    clicar(ID_UPLOAD_CLIPBOARD, 20)
    time.sleep(0.6)

    print("CONFIRMANDO SELEÇÃO DE DEPÓSITOS (F8)...")
    transferir()


def fechar_aba_automacao():
    global FECHAR_ABA_AUTOMACAO, ABA_AUTOMACAO

    if not FECHAR_ABA_AUTOMACAO or not ABA_AUTOMACAO:
        return

    try:
        abas = driver.window_handles
        if len(abas) > 1 and ABA_AUTOMACAO in abas:
            driver.switch_to.window(ABA_AUTOMACAO)
            driver.close()
            restantes = driver.window_handles
            if restantes:
                driver.switch_to.window(restantes[0])
            print("ABA DA AUTOMAÇÃO FECHADA.")
    except WebDriverException:
        pass
    finally:
        FECHAR_ABA_AUTOMACAO = False
        ABA_AUTOMACAO = None


# ============================================================
# EXPORTAÇÃO RÁPIDA (SEM VARREDURA PESADA DE DIAGNÓSTICO)
# ============================================================

def localizar_aguardando_dialogos(elemento_id, tempo_limite=120):
    """Aguarda um controle surgir sem deixar diálogos intermediários bloquearem."""
    limite = time.time() + tempo_limite
    ultimo_status = time.time()
    while time.time() < limite:
        try:
            elementos = driver.find_elements(By.ID, elemento_id)
            elemento = next((el for el in elementos if el.is_displayed()), None)
            if elemento:
                return elemento
        except WebDriverException:
            pass

        clicar_botao_dialogo([
            "CONTINUAR", "CONFIRMAR", "PROSSEGUIR", "SIM", "YES",
            "CONTINUE", "CONFIRM", "SUBSTITUIR", "REPLACE"
        ])
        if time.time() - ultimo_status >= 20:
            atualizar_status("EM_EXECUCAO", f"Aguardando janela SAP: {elemento_id}")
            ultimo_status = time.time()
        time.sleep(0.35)

    raise TimeoutError(f"Janela/controle SAP não apareceu: {elemento_id}")


def confirmar_exportacao():
    """Confirma o diálogo de gravação pelo botão OK, com fallback por Enter."""
    print("AGUARDANDO A JANELA 'INSERIR NOME DE ARQUIVO PARA GRAVAR'...")
    limite = time.time() + 90
    campo_encontrado = False
    confirmacao_enviada = False

    while time.time() < limite:
        try:
            campos = driver.find_elements(By.ID, ID_NOME_ARQUIVO)
            campo = next((el for el in campos if el.is_displayed()), None)
        except WebDriverException:
            campo = None

        if campo:
            campo_encontrado = True
            if clicar_botao_dialogo(["OK"]):
                confirmacao_enviada = True
                break
            if not confirmacao_enviada:
                try:
                    campo.send_keys(Keys.ENTER)
                    confirmacao_enviada = True
                except WebDriverException:
                    try:
                        driver.switch_to.active_element.send_keys(Keys.ENTER)
                        confirmacao_enviada = True
                    except WebDriverException:
                        pass
        else:
            # Antes da janela de gravação, permite somente confirmações que
            # não sejam OK para não fechar um diálogo diferente por engano.
            clicar_botao_dialogo([
                "CONTINUAR", "CONFIRMAR", "PROSSEGUIR", "SIM", "YES",
                "CONTINUE", "CONFIRM", "SUBSTITUIR", "REPLACE"
            ])
            if campo_encontrado and confirmacao_enviada:
                print("JANELA DE GRAVAÇÃO FECHADA.")
                return

        time.sleep(0.35)

    if not campo_encontrado:
        raise TimeoutError("A janela de gravação do arquivo não foi localizada.")

    # Aguarda o fechamento da janela e confirma diálogos adicionais, se houver.
    limite_fechamento = time.time() + 90
    while time.time() < limite_fechamento:
        tratar_dialogos_pendentes()
        try:
            campos = driver.find_elements(By.ID, ID_NOME_ARQUIVO)
            if not any(el.is_displayed() for el in campos):
                print("CONFIRMAÇÃO DE GRAVAÇÃO CONCLUÍDA.")
                return
        except WebDriverException:
            print("DIÁLOGO DE GRAVAÇÃO FECHADO.")
            return
        time.sleep(0.4)

    raise TimeoutError("A janela de gravação não fechou após a confirmação.")


def exportar_planilha():
    print("\nINICIANDO EXPORTAÇÃO DA MB52...")

    # A exportação pode demorar bastante quando o SAP está processando o relatório.
    clicar(ID_PLANILHA, 1200)
    print("JANELA DE EXPORTAÇÃO ABERTA.")

    preencher(ID_NOME_EXPORTACAO, "TEMP", 120)
    # Não confirma automaticamente o diálogo recém-aberto. Primeiro informa o nome.
    clicar(ID_EXPORTAR, 120, tratar_apos=False)

    arquivo = preparar_arquivo()
    nome_final = arquivo.name

    print(f"INFORMANDO NOME DO ARQUIVO: {nome_final}")
    campo_nome = localizar_aguardando_dialogos(ID_NOME_ARQUIVO, 120)
    campo_nome.click()
    campo_nome.send_keys(Keys.CONTROL, "a")
    campo_nome.send_keys(Keys.BACKSPACE)
    campo_nome.send_keys(nome_final)

    # Confere se o nome foi realmente recebido antes de confirmar.
    WebDriverWait(driver, 20, poll_frequency=0.2).until(
        lambda d: (d.find_element(By.ID, ID_NOME_ARQUIVO).get_attribute("value") or "").strip() == nome_final
    )
    confirmar_exportacao()

    # Até 20 minutos para o SAP preparar e o Edge concluir o arquivo.
    aguardar_download(arquivo, tempo_limite=1200)
    print(f"ARQUIVO BAIXADO COM SUCESSO: {arquivo}")

    try:
        clicar(ID_SAIR, 30)
    except Exception as erro:
        print(f"AVISO: NÃO FOI POSSÍVEL FECHAR A TELA MB52: {erro}")

    fechar_aba_automacao()


# ============================================================
# EXECUÇÃO DA AUTOMAÇÃO
# ============================================================

def atualizar_status(status, detalhe=""):
    """Grava estado simples para diagnóstico e eventual leitura pelo painel."""
    try:
        os.makedirs(PASTA_LOG, exist_ok=True)
        with open(ARQUIVO_STATUS, "w", encoding="utf-8") as arquivo_status:
            arquivo_status.write(f"{status}\n{time.strftime('%d/%m/%Y %H:%M:%S')}\n{detalhe}")
    except OSError as erro:
        print(f"AVISO: NÃO FOI POSSÍVEL ATUALIZAR STATUS: {erro}")


def executar_automacao():
    global driver
    inicio_total = time.time()
    atualizar_status("EM_EXECUCAO", "Inicializando Edge e SAP Fiori")

    try:
        print("PREPARANDO E CONECTANDO AO EDGE...")
        driver = preparar_e_conectar_edge()
        print(f"CONECTADO EM {time.time() - inicio_total:.2f}s.")
        atualizar_status("EM_EXECUCAO", "Conectado ao SAP Fiori")

        localizar_frame_mb52(driver, tempo_limite=180)

        print("PREENCHENDO TELA MB52...")
        preencher(ID_MATERIAL, "")

        clicar(ID_SELECAO, 60)
        localizar(ID_ELIMINAR, 60)
        clicar(ID_ELIMINAR, 60)
        transferir()

        preencher(ID_CENTRO, "RCG1")
        selecionar_depositos()
        preencher(ID_LOTE, "")
        clicar(ID_OPCAO, 60)
        preencher(ID_LAYOUT, "/LOG_AT")

        print("EXECUTANDO CONSULTA (F8)...")
        atualizar_status("EM_EXECUCAO", "Consulta MB52 enviada. Aguardando processamento e exportação.")
        clicar(ID_EXECUTAR, 120)

        exportar_planilha()
        duracao = time.time() - inicio_total
        print(f"\nAUTOMAÇÃO CONCLUÍDA EM {duracao:.2f}s!")
        atualizar_status("CONCLUIDO", f"Arquivo gerado com sucesso em {duracao:.1f}s")

    except Exception as erro:
        detalhe = f"{type(erro).__name__}: {erro}"
        print(f"\nERRO: {detalhe}")
        atualizar_status("ERRO", detalhe)
        raise

    finally:
        print("FIM DO PROCESSO.")


def iniciar_em_segundo_plano():
    if ARGUMENTO_SEGUNDO_PLANO in sys.argv:
        return False

    os.makedirs(PASTA_PROJETO, exist_ok=True)
    interpretador = Path(sys.executable)
    pythonw = interpretador.with_name("pythonw.exe")
    executavel = pythonw if pythonw.exists() else interpretador

    comando = [
        str(executavel),
        str(Path(__file__).resolve()),
        ARGUMENTO_SEGUNDO_PLANO,
    ]

    flags = (
        getattr(subprocess, "DETACHED_PROCESS", 0x00000008)
        | getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
    )

    subprocess.Popen(
        comando,
        cwd=PASTA_PROJETO,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        creationflags=flags,
        close_fds=True,
    )

    return True


def main():
    if iniciar_em_segundo_plano():
        return

    os.makedirs(PASTA_LOG, exist_ok=True)

    atualizar_status("INICIANDO", "Processo MB52 iniciado")

    with open(ARQUIVO_LOG, "w", encoding="utf-8", buffering=1) as arquivo_log:
        with redirect_stdout(arquivo_log), redirect_stderr(arquivo_log):
            print("\n" + "=" * 65)
            print("INÍCIO DA AUTOMAÇÃO MB52 - ALTA VELOCIDADE")
            print(time.strftime("DATA/HORA: %d/%m/%Y %H:%M:%S"))
            executar_automacao()


if __name__ == "__main__":
    main()