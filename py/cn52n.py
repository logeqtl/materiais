# -*- coding: utf-8 -*-
"""Automação CN52N no SAP Fiori usando o Edge com depuração remota (Ultra-Rápida)."""

import os
import sys
import time
import socket
import subprocess
import ctypes
from ctypes import wintypes
from pathlib import Path
from contextlib import redirect_stdout, redirect_stderr

from selenium import webdriver
from selenium.webdriver.edge.options import Options
from selenium.webdriver.common.by import By
from selenium.webdriver.common.keys import Keys
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC
from selenium.common.exceptions import (
    WebDriverException,
    TimeoutException,
    NoSuchFrameException,
    StaleElementReferenceException,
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

ROTA_CN52N = "Shell-startGUI?sap-system=FIORI_MENU&sap-ui2-tcode=CN52N"
URL_CN52N = URL_BASE + "#" + ROTA_CN52N

# Controles SAP da CN52N
ID_PERFIL_BANCO = "M1:46:::0:16"
ID_AVANCAR = "M1:50::btn[0]"
ID_ELEMENTO_PEP = "M0:46:::2:78"
ID_LIMPAR_SELECAO = "M1:48::btn[16]"
ID_UPLOAD_CLIPBOARD = "M1:48::btn[24]"
ID_CONFIRMAR_SELECAO = "M1:48::btn[8]"
ID_CAMPO_PROJETO = "M0:46:::1:34"
ID_CAMPO_ORDEM = "M0:46:::3:34"
ID_CAMPO_MATERIAL = "M0:46:::5:34"
ID_CAMPO_VARIANTE = "M0:46:::12:34"
ID_EXECUTAR_CN52N = "M0:50::btn[8]"
ID_MENU_EXPORTAR = "_MB_EXPORT105"
ID_NOME_ARQUIVO_EXPORTAR = "M1:46:1::1:17"
ID_CONFIRMAR_EXPORTACAO = "M1:48::btn[20]"
ID_CONFIRMAR_SOBRESCRITA = "UpDownDialogChoose"
ID_SAIR_CN52N = "M0:55::btn[15]"

ARQUIVO_PEP = os.path.join(PASTA_PROJETO, "txt", "pep.txt")

ARGUMENTO_SEGUNDO_PLANO = "--cn52n-background"
PASTA_LOG = os.path.join(PASTA_PROJETO, "log")
ARQUIVO_LOG = os.path.join(PASTA_LOG, "cn52n.log")

driver = None
FECHAR_ABA_AUTOMACAO = False
ABA_AUTOMACAO = None


# ============================================================
# GERENCIAMENTO ULTRA-RÁPIDO DO EDGE (SEM ITERAR ABAS)
# ============================================================

def edge_aberto():
    """Verifica instantaneamente se o Edge está ouvindo na porta 9222."""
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
    Quando o Edge já está aberto no perfil SAP_EDGE, acionar o msedge.exe
    passando o mesmo --user-data-dir e a URL abre uma nova aba imediatamente
    em 1º plano na mesma velocidade de quando o navegador está fechado.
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
    print("INICIANDO EDGE DIRETO NA CN52N...")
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
        URL_CN52N,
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
    Conecta ao Edge por CDP e identifica a aba correta do Fiori.
    Com o Edge aberto, registra as abas existentes antes de criar a nova.
    Com o Edge fechado, inicia diretamente na rota Fiori da CN52N.
    """
    global FECHAR_ABA_AUTOMACAO, ABA_AUTOMACAO

    ja_estava_aberto = edge_aberto()
    abas_anteriores = set()

    options = Options()
    options.page_load_strategy = "none"
    options.add_experimental_option("debuggerAddress", f"127.0.0.1:{PORTA_EDGE}")

    if ja_estava_aberto:
        print("EDGE JÁ ESTÁ ABERTO. CONECTANDO À SESSÃO EXISTENTE...")
        nav = webdriver.Edge(options=options)
        nav.set_page_load_timeout(30)
        nav.set_script_timeout(20)
        abas_anteriores = set(nav.window_handles)

        print("ABRINDO NOVA ABA DIRETAMENTE NA CN52N PELO FIORI...")
        abrir_aba_via_processo_edge(URL_CN52N)
        FECHAR_ABA_AUTOMACAO = True
    else:
        print("EDGE FECHADO. INICIANDO DIRETAMENTE NA CN52N PELO FIORI...")
        iniciar_edge()
        nav = webdriver.Edge(options=options)
        nav.set_page_load_timeout(30)
        nav.set_script_timeout(20)
        FECHAR_ABA_AUTOMACAO = False

    print("AGUARDANDO E IDENTIFICANDO A ABA FIORI...")
    limite = time.time() + 25
    aba_escolhida = None

    while time.time() < limite:
        try:
            abas_atuais = nav.window_handles
            candidatas = (
                [a for a in abas_atuais if a not in abas_anteriores]
                if ja_estava_aberto else list(abas_atuais)
            )

            for aba in reversed(candidatas):
                try:
                    nav.switch_to.window(aba)
                    url_atual = nav.current_url.lower()
                    if "/sap/bc/ui2/flp" in url_atual:
                        aba_escolhida = aba
                        if "sap-ui2-tcode=cn52n" in url_atual:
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
            "Não foi possível identificar a aba do Fiori da CN52N em 25 segundos."
        )

    nav.switch_to.window(aba_escolhida)
    ABA_AUTOMACAO = aba_escolhida
    print(f"ABA CN52N IDENTIFICADA: {nav.current_url}")
    return nav


def destravar_fiori_instantaneo(navegador, segundos_decorridos):
    """
    Recupera a navegação somente dentro do Fiori Launchpad.
    Não utiliza rotas externas ao Fiori nem redirecionamentos alternativos.
    """
    try:
        navegador.switch_to.default_content()
        estado = navegador.execute_script(
            """
            const rota = arguments[0];
            const hash = window.location.hash || "";
            const href = window.location.href || "";

            if (!href.toLowerCase().includes("/sap/bc/ui2/flp")) {
                return "URL_FORA_DO_FIORI";
            }

            const frames = document.querySelectorAll("iframe");
            for (const frame of frames) {
                const src = frame.getAttribute("src") || "";
                if (src && src !== "about:blank" &&
                    (src.includes("sap") || src.includes("gui"))) {
                    return "APLICACAO_FIORI_CARREGANDO";
                }
            }

            if (window.sap && sap.ushell && sap.ushell.Container) {
                try {
                    if (hash.toLowerCase().includes("sap-ui2-tcode=cn52n")) {
                        return "ROTA_CN52N_PRESENTE";
                    }

                    sap.ushell.Container.getServiceAsync("CrossApplicationNavigation")
                        .then(service => service.toExternal({
                            target: { shellHash: rota }
                        }));
                    return "ROTA_DISPARADA_PELO_USHELL";
                } catch (e) {
                    window.location.hash = "#" + rota;
                    return "ROTA_REAPLICADA_NO_FIORI";
                }
            }

            if (!hash.toLowerCase().includes("sap-ui2-tcode=cn52n")) {
                window.location.hash = "#" + rota;
                return "HASH_FIORI_REAPLICADO";
            }

            return "AGUARDANDO_SHELL";
            """,
            ROTA_CN52N,
        )
        if estado and estado not in ("AGUARDANDO_SHELL", "ROTA_CN52N_PRESENTE"):
            print(f"RECUPERAÇÃO FIORI: {estado}")
    except WebDriverException:
        pass


# ============================================================
# CONTEXTO DA CN52N (VARREDURA ULTRA-RÁPIDA VIA JS)
# ============================================================

def verificar_controles_iniciais_js(navegador):
    """
    Identifica a tela inicial da CN52N ou a etapa de Perfil de Banco.
    """
    try:
        return navegador.execute_script(
            """
            const ids = arguments;
            const visivel = id => {
                const el = document.getElementById(id);
                return !!(el && el.offsetWidth > 0 && el.offsetHeight > 0);
            };

            if (visivel(ids[0]) || visivel(ids[1])) return "PRINCIPAL";
            if (visivel(ids[2])) return "PERFIL";
            return null;
            """,
            ID_ELEMENTO_PEP,
            ID_CAMPO_PROJETO,
            ID_PERFIL_BANCO,
        )
    except WebDriverException:
        return None


def procurar_tela_cn52n_em_frames(navegador, nivel=0, limite=10):
    """
    Procura a tela CN52N em iframes aninhados.
    Ao encontrar a tela, mantém o WebDriver no frame correspondente.
    """
    tipo = verificar_controles_iniciais_js(navegador)
    if tipo:
        return tipo

    if nivel >= limite:
        return None

    try:
        quantidade = len(navegador.find_elements(By.CSS_SELECTOR, "iframe, frame"))
    except WebDriverException:
        return None

    for indice in range(quantidade):
        entrou = False
        try:
            frames = navegador.find_elements(By.CSS_SELECTOR, "iframe, frame")
            if indice >= len(frames):
                break

            navegador.switch_to.frame(frames[indice])
            entrou = True

            tipo = procurar_tela_cn52n_em_frames(navegador, nivel + 1, limite)
            if tipo:
                return tipo

            navegador.switch_to.parent_frame()
            entrou = False
        except (
            StaleElementReferenceException,
            NoSuchFrameException,
            WebDriverException,
        ):
            if entrou:
                try:
                    navegador.switch_to.parent_frame()
                except WebDriverException:
                    navegador.switch_to.default_content()

    return None


def localizar_frame_cn52n(navegador, tempo_limite=90):
    print("AGUARDANDO A INICIALIZAÇÃO DA CN52N NO FIORI...")
    inicio = time.time()
    limite = inicio + tempo_limite
    ultimo_destrave = 0

    while time.time() < limite:
        try:
            navegador.switch_to.default_content()
            tipo_tela = procurar_tela_cn52n_em_frames(navegador)

            if tipo_tela:
                print(f"CN52N ({tipo_tela}) LOCALIZADA NO FIORI.")
                return tipo_tela

            agora = time.time()
            if agora - ultimo_destrave >= 2:
                destravar_fiori_instantaneo(navegador, agora - inicio)
                ultimo_destrave = agora

        except WebDriverException:
            pass

        time.sleep(0.2)

    navegador.switch_to.default_content()
    raise TimeoutError(
        "A rota Fiori da CN52N abriu, mas os controles da aplicação não foram "
        f"localizados após {tempo_limite} segundos. Consulte o log."
    )


# ============================================================
# AÇÕES DIRETAS NO FRAME ATIVO (COM FALLBACK SE O FRAME MUDAR)
# ============================================================

def procurar_id_em_frames(navegador, elemento_id, nivel=0):
    if nivel > 6:
        return None
    try:
        el = navegador.execute_script(
            """
            const e = document.getElementById(arguments[0]);
            return (e && e.offsetWidth > 0 && !e.disabled) ? e : null;
            """,
            elemento_id,
        )
        if el:
            return el

        frames = navegador.find_elements(By.CSS_SELECTOR, "iframe, frame")
        for indice in range(len(frames)):
            entrou = False
            try:
                frames_atuais = navegador.find_elements(By.CSS_SELECTOR, "iframe, frame")
                if indice >= len(frames_atuais):
                    continue
                navegador.switch_to.frame(frames_atuais[indice])
                entrou = True
                achado = procurar_id_em_frames(navegador, elemento_id, nivel + 1)
                if achado:
                    return achado
            except (StaleElementReferenceException, NoSuchFrameException, WebDriverException):
                pass

            if entrou:
                try:
                    navegador.switch_to.parent_frame()
                except WebDriverException:
                    navegador.switch_to.default_content()
    except WebDriverException:
        return None
    return None


def localizar(elemento_id, tempo_limite=15):
    """
    Tenta localizar o elemento primeiro diretamente no frame atual (instantâneo).
    Só faz varredura de frames se não encontrar no contexto atual.
    """
    limite = time.time() + tempo_limite
    while time.time() < limite:
        try:
            el = driver.execute_script(
                """
                const e = document.getElementById(arguments[0]);
                return (e && e.offsetWidth > 0 && !e.disabled) ? e : null;
                """,
                elemento_id,
            )
            if el:
                return el
        except WebDriverException:
            pass

        try:
            driver.switch_to.default_content()
            el = procurar_id_em_frames(driver, elemento_id)
            if el:
                return el
        except WebDriverException:
            pass

        time.sleep(0.15)

    raise TimeoutException(f"Controle SAP não localizado: {elemento_id}")


def clicar(elemento_id, tempo_limite=15):
    ultimo_erro = None
    limite = time.time() + tempo_limite

    while time.time() < limite:
        try:
            elemento = localizar(elemento_id, 4)
            try:
                elemento.click()
            except WebDriverException:
                driver.execute_script("arguments[0].click();", elemento)
            return
        except Exception as erro:
            ultimo_erro = erro
            time.sleep(0.15)

    raise RuntimeError(f"Não foi possível clicar em {elemento_id}: {ultimo_erro}")


def preencher(elemento_id, valor, tempo_limite=15):
    campo = localizar(elemento_id, tempo_limite)
    campo.click()
    campo.send_keys(Keys.CONTROL, "a")
    campo.send_keys(Keys.BACKSPACE)

    if valor:
        campo.send_keys(valor)

    campo.send_keys(Keys.TAB)

    WebDriverWait(driver, 8, poll_frequency=0.15).until(
        lambda d: (localizar(elemento_id, 2).get_attribute("value") or "").strip() == valor
    )


# ============================================================
# CLIPBOARD E IMPORTAÇÃO DE PEPs
# ============================================================

def copiar_para_clipboard(texto):
    """Grava texto Unicode na área de transferência do Windows."""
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
        raise ctypes.WinError(ctypes.get_last_error())

    ctypes.memmove(ponteiro, dados, len(dados))
    kernel32.GlobalUnlock(memoria)

    if not user32.OpenClipboard(None):
        raise ctypes.WinError(ctypes.get_last_error())

    try:
        if not user32.EmptyClipboard():
            raise ctypes.WinError(ctypes.get_last_error())
        if not user32.SetClipboardData(CF_UNICODETEXT, memoria):
            raise ctypes.WinError(ctypes.get_last_error())
        memoria = None
    finally:
        user32.CloseClipboard()

    if memoria:
        kernel32.GlobalFree(memoria)


def ler_peps_do_arquivo():
    if not os.path.isfile(ARQUIVO_PEP):
        raise FileNotFoundError(f"ARQUIVO NÃO ENCONTRADO: {ARQUIVO_PEP}")

    with open(ARQUIVO_PEP, "r", encoding="utf-8-sig") as arquivo:
        conteudo = arquivo.read().strip()

    if not conteudo:
        raise RuntimeError("O ARQUIVO PEP.TXT ESTÁ VAZIO.")

    valores = [linha.strip() for linha in conteudo.splitlines() if linha.strip()]
    if not valores:
        raise RuntimeError("NENHUM PEP VÁLIDO FOI ENCONTRADO NO TXT.")

    return valores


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


def executar_fluxo_cn52n():
    # Já deixa os PEPs na área de transferência antes mesmo de abrir o popup
    valores = ler_peps_do_arquivo()
    print(f"PEPs LIDOS DO TXT: {len(valores)}")
    copiar_para_clipboard("\r\n".join(valores))

    tipo_tela = localizar_frame_cn52n(driver, tempo_limite=90)

    if tipo_tela == "PERFIL":
        print("PREENCHENDO PERFIL DE BANCO DE DADOS INICIAL...")
        preencher(ID_PERFIL_BANCO, "000000000001")
        clicar(ID_AVANCAR, 15)

    print("ABRINDO SELEÇÃO MÚLTIPLA DE ELEMENTO PEP...")
    clicar(ID_ELEMENTO_PEP, 25)

    print("LIMPANDO SELEÇÃO ANTERIOR...")
    clicar(ID_LIMPAR_SELECAO, 20)
    time.sleep(0.4)

    print("IMPORTANDO PEPs PELO CLIPBOARD...")
    clicar(ID_UPLOAD_CLIPBOARD, 20)
    time.sleep(0.5)

    print("CONFIRMANDO SELEÇÃO DE PEPs (F8)...")
    clicar(ID_CONFIRMAR_SELECAO, 20)

    # Aguarda o fechamento da seleção múltipla
    WebDriverWait(driver, 10, poll_frequency=0.15).until(
        lambda d: not any(
            el.is_displayed() for el in d.find_elements(By.ID, ID_CONFIRMAR_SELECAO)
        )
    )

    print("LIMPANDO CAMPOS PROJETO, ORDEM E MATERIAL...")
    for campo_id in (ID_CAMPO_PROJETO, ID_CAMPO_ORDEM, ID_CAMPO_MATERIAL):
        preencher(campo_id, "")

    print("DEFININDO VARIANTE /LOG_AT...")
    preencher(ID_CAMPO_VARIANTE, "/LOG_AT")

    print("EXECUTANDO CONSULTA CN52N (F8)...")
    clicar(ID_EXECUTAR_CN52N, 25)

    print("AGUARDANDO MENU DE EXPORTAÇÃO...")
    clicar(ID_MENU_EXPORTAR, 60)
    time.sleep(0.3)

    print("CONFIRMANDO OPÇÃO PLANILHA ELETRÔNICA...")
    driver.execute_script(
        """
        var el = document.activeElement;
        if (el) {
            el.dispatchEvent(new KeyboardEvent('keydown', {key: 'Enter', code: 'Enter', keyCode: 13, which: 13, bubbles: true}));
            el.dispatchEvent(new KeyboardEvent('keyup', {key: 'Enter', code: 'Enter', keyCode: 13, which: 13, bubbles: true}));
        }
        """
    )

    print("PREENCHENDO NOME DO ARQUIVO TEMP...")
    preencher(ID_NOME_ARQUIVO_EXPORTAR, "TEMP", 20)

    print("CONFIRMANDO EXPORTAÇÃO...")
    clicar(ID_CONFIRMAR_EXPORTACAO, 20)
    time.sleep(0.8)

    try:
        clicar(ID_CONFIRMAR_SOBRESCRITA, 2)
        print("CONFIRMAÇÃO ADICIONAL ACIONADA.")
    except Exception:
        pass

    time.sleep(1.0)

    print("ENCERRANDO A CN52N...")
    try:
        clicar(ID_SAIR_CN52N, 15)
    except Exception:
        try:
            driver.switch_to.active_element.send_keys(Keys.SHIFT, Keys.F3)
        except Exception:
            pass

    fechar_aba_automacao()


def executar_automacao():
    global driver

    try:
        inicio_total = time.time()
        print("PREPARANDO E CONECTANDO AO EDGE...")
        driver = preparar_e_conectar_edge()
        print(f"CONECTADO EM {time.time() - inicio_total:.2f}s.")

        executar_fluxo_cn52n()
        print(f"\nAUTOMAÇÃO CN52N CONCLUÍDA EM {time.time() - inicio_total:.2f}s!")

    except Exception as erro:
        print(f"\nERRO: {type(erro).__name__}: {erro}")
        raise
    finally:
        print("EDGE PERMANECERÁ ABERTO.")


# ============================================================
# EXECUÇÃO EM SEGUNDO PLANO / LOG
# ============================================================

def iniciar_em_segundo_plano():
    if ARGUMENTO_SEGUNDO_PLANO in sys.argv:
        return False

    os.makedirs(PASTA_PROJETO, exist_ok=True)
    interpretador = Path(sys.executable)
    pythonw = interpretador.with_name("pythonw.exe")
    executavel = pythonw if pythonw.exists() else interpretador

    subprocess.Popen(
        [str(executavel), str(Path(__file__).resolve()), ARGUMENTO_SEGUNDO_PLANO],
        cwd=PASTA_PROJETO,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        creationflags=(
            getattr(subprocess, "DETACHED_PROCESS", 0x00000008)
            | getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
        ),
        close_fds=True,
    )
    return True


def main():
    if iniciar_em_segundo_plano():
        return

    os.makedirs(PASTA_LOG, exist_ok=True)
    with open(ARQUIVO_LOG, "w", encoding="utf-8", buffering=1) as log:
        with redirect_stdout(log), redirect_stderr(log):
            print("\n" + "=" * 65)
            print("INÍCIO DA AUTOMAÇÃO CN52N - ALTA VELOCIDADE")
            print(time.strftime("DATA/HORA: %d/%m/%Y %H:%M:%S"))
            executar_automacao()


if __name__ == "__main__":
    main()
