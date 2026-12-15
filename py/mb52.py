# -*- coding: utf-8 -*-
"""Automação MB52 exclusivamente no SAP Fiori usando Edge e Selenium/CDP."""

import os
import time
import socket
import subprocess
import sys
import urllib.request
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


def aguardar_download(arquivo, tempo_limite=180):
    print("AGUARDANDO CONCLUSÃO DO DOWNLOAD...")

    limite = time.time() + tempo_limite
    tamanho_anterior = -1
    leituras_estaveis = 0

    while time.time() < limite:
        temporarios = [
            arquivo.with_name(arquivo.name + ".crdownload"),
            arquivo.with_name(arquivo.name + ".tmp"),
            arquivo.with_name(arquivo.name + ".part"),
        ]

        download_em_andamento = any(t.exists() for t in temporarios)

        if arquivo.exists() and not download_em_andamento:
            tamanho_atual = arquivo.stat().st_size

            if tamanho_atual > 0 and tamanho_atual == tamanho_anterior:
                leituras_estaveis += 1
            else:
                leituras_estaveis = 0

            tamanho_anterior = tamanho_atual

            if leituras_estaveis >= 2:
                print(f"DOWNLOAD CONCLUÍDO: {arquivo}")
                return

        time.sleep(0.3)

    raise TimeoutError(f"Download não concluído dentro do prazo. Verifique: {arquivo.parent}")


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

def localizar(elemento_id, tempo_limite=10):
    return WebDriverWait(driver, tempo_limite, poll_frequency=0.15).until(
        EC.presence_of_element_located((By.ID, elemento_id))
    )


def clicar(elemento_id, tempo_limite=10):
    elemento = WebDriverWait(driver, tempo_limite, poll_frequency=0.15).until(
        EC.element_to_be_clickable((By.ID, elemento_id))
    )

    try:
        elemento.click()
    except WebDriverException:
        driver.execute_script("arguments[0].click();", elemento)


def preencher(elemento_id, valor):
    campo = WebDriverWait(driver, 10, poll_frequency=0.15).until(
        EC.element_to_be_clickable((By.ID, elemento_id))
    )

    campo.click()
    campo.send_keys(Keys.CONTROL, "a")
    campo.send_keys(Keys.BACKSPACE)

    if valor:
        campo.send_keys(valor)

    campo.send_keys(Keys.TAB)

    WebDriverWait(driver, 10, poll_frequency=0.15).until(
        lambda d: d.find_element(By.ID, elemento_id).get_attribute("value") == valor
    )


def transferir():
    time.sleep(0.4)
    print("CLICANDO EM TRANSFERIR (F8)...")
    clicar(ID_TRANSFERIR, 10)

    WebDriverWait(driver, 10, poll_frequency=0.15).until(
        lambda d: not any(
            elemento.is_displayed()
            for elemento in d.find_elements(By.ID, ID_TRANSFERIR)
        )
    )

    localizar(ID_CENTRO, 10)
    print("SELEÇÃO MÚLTIPLA FECHADA.")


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

def confirmar_exportacao():
    print("CONFIRMANDO EXPORTAÇÃO (CTRL+ENTER)...")
    try:
        elemento_ativo = driver.switch_to.active_element
        elemento_ativo.send_keys(Keys.CONTROL, Keys.ENTER)
    except WebDriverException:
        pass

    time.sleep(0.6)

    # Se o botão OK ainda estiver visível na tela, clica nele diretamente
    try:
        botoes_ok = driver.find_elements(By.ID, ID_OK_EXPORTACAO)
        if botoes_ok and botoes_ok[0].is_displayed():
            driver.execute_script("arguments[0].click();", botoes_ok[0])
    except WebDriverException:
        pass


def exportar_planilha():
    print("\nINICIANDO EXPORTAÇÃO DA MB52...")

    clicar(ID_PLANILHA, 120)
    print("JANELA DE EXPORTAÇÃO ABERTA.")

    preencher(ID_NOME_EXPORTACAO, "TEMP")
    clicar(ID_EXPORTAR, 30)

    arquivo = preparar_arquivo()
    nome_final = arquivo.name

    campo_nome = localizar(ID_NOME_ARQUIVO, 30)
    campo_nome.click()
    campo_nome.send_keys(Keys.CONTROL, "a")
    campo_nome.send_keys(Keys.BACKSPACE)
    campo_nome.send_keys(nome_final)
    campo_nome.send_keys(Keys.TAB)

    confirmar_exportacao()

    aguardar_download(arquivo)
    print(f"ARQUIVO BAIXADO COM SUCESSO: {arquivo}")

    try:
        clicar(ID_SAIR, 10)
    except Exception:
        pass

    fechar_aba_automacao()


# ============================================================
# EXECUÇÃO DA AUTOMAÇÃO
# ============================================================

def executar_automacao():
    global driver

    try:
        inicio_total = time.time()
        print("PREPARANDO E CONECTANDO AO EDGE...")
        driver = preparar_e_conectar_edge()
        print(f"CONECTADO EM {time.time() - inicio_total:.2f}s.")

        localizar_frame_mb52(driver, tempo_limite=90)

        print("PREENCHENDO TELA MB52...")
        preencher(ID_MATERIAL, "")

        clicar(ID_SELECAO)
        localizar(ID_ELIMINAR, 30)
        clicar(ID_ELIMINAR)
        transferir()

        preencher(ID_CENTRO, "RCG1")
        preencher(ID_DEPOSITO, "")
        preencher(ID_LOTE, "")
        clicar(ID_OPCAO)
        preencher(ID_LAYOUT, "/LOG_AT")

        print("EXECUTANDO CONSULTA (F8)...")
        clicar(ID_EXECUTAR, 30)

        exportar_planilha()
        print(f"\nAUTOMAÇÃO CONCLUÍDA EM {time.time() - inicio_total:.2f}s!")

    except Exception as erro:
        print(f"\nERRO: {type(erro).__name__}")
        print(erro)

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

    with open(ARQUIVO_LOG, "w", encoding="utf-8", buffering=1) as arquivo_log:
        with redirect_stdout(arquivo_log), redirect_stderr(arquivo_log):
            print("\n" + "=" * 65)
            print("INÍCIO DA AUTOMAÇÃO MB52 - ALTA VELOCIDADE")
            print(time.strftime("DATA/HORA: %d/%m/%Y %H:%M:%S"))
            executar_automacao()


if __name__ == "__main__":
    main()
