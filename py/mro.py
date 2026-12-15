# -*- coding: utf-8 -*-
"""Cola os dados de FINALIZAR na lista MRO do SharePoint usando o Edge do Equatorial BI."""

import os
import sys
import time
import json
import glob
import shutil
import subprocess
import ctypes
import traceback
from ctypes import wintypes
from pathlib import Path
from contextlib import redirect_stdout, redirect_stderr
from urllib.request import Request, urlopen
from urllib.parse import quote

from selenium import webdriver
from selenium.webdriver.edge.options import Options
from selenium.webdriver.edge.service import Service
from selenium.webdriver.common.by import By
from selenium.webdriver.common.keys import Keys
from selenium.webdriver.support.ui import WebDriverWait
from selenium.common.exceptions import (
    WebDriverException,
    StaleElementReferenceException,
)


# ============================================================
# CONFIGURAÇÕES
# ============================================================

PASTA_PROJETO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PORTA_EDGE = 9222
URL_LISTA_SHAREPOINT = (
    "https://mroativa-my.sharepoint.com/personal/"
    "bruno_rocha_mroativa_com_br/Lists/"
    "Atendimento%20de%20Reservas%20%20EQTL%20%20GO/AllItems.aspx"
    "?viewid=6358127f-b62f-41ed-9715-47453e8882cf"
    "&sharingv2=true&fromShare=true&at=9&CID=cce9afb8-0dca-43d9-ad0c-434394e70b69"
)
DOMINIO_LISTA = "mroativa-my.sharepoint.com"
VALOR_PESQUISA = "9999999999"
PASTA_LOG = os.path.join(PASTA_PROJETO, "log")
ARQUIVO_LOG = os.path.join(PASTA_LOG, "mro.log")


def log(mensagem):
    print(mensagem, flush=True)


# ============================================================
# EDGE — SEM INICIAR, FECHAR OU ALTERAR OUTRAS JANELAS
# ============================================================

def obter_edge_debug():
    try:
        with urlopen(f"http://127.0.0.1:{PORTA_EDGE}/json/version", timeout=2) as resposta:
            dados = json.loads(resposta.read().decode("utf-8", errors="replace"))
        navegador = str(dados.get("Browser", ""))
        if dados.get("webSocketDebuggerUrl") and "Edg/" in navegador:
            return dados
    except Exception:
        pass
    return None


def localizar_driver_edge():
    """Prioriza msedgedriver já baixado pelo Selenium Manager para evitar espera de download."""
    candidatos = []
    executavel = shutil.which("msedgedriver.exe") or shutil.which("msedgedriver")
    if executavel:
        candidatos.append(executavel)

    raiz = Path.home() / ".cache" / "selenium" / "msedgedriver" / "win64"
    if raiz.is_dir():
        # Itera cada versão disponível no cache do Selenium Manager.
        for pasta in raiz.iterdir():
            arquivo = pasta / "msedgedriver.exe"
            if arquivo.is_file():
                candidatos.append(str(arquivo))

    unicos = {}
    for caminho in candidatos:
        if caminho and os.path.isfile(caminho):
            unicos[os.path.normcase(os.path.abspath(caminho))] = os.path.abspath(caminho)
    if not unicos:
        return None

    def chave_versao(caminho):
        pasta = Path(caminho).parent.name
        numeros = []
        for parte in pasta.split("."):
            try:
                numeros.append(int(parte))
            except ValueError:
                numeros.append(0)
        return tuple(numeros)

    return max(unicos.values(), key=chave_versao)


def conectar_edge():
    """Anexa o WebDriver à sessão CDP aberta pelo Equatorial BI."""
    dados = obter_edge_debug()
    if not dados:
        raise RuntimeError(
            "SESSÃO EDGE DO EQUATORIAL BI NÃO ENCONTRADA NA PORTA 9222. "
            "INICIE O APLICATIVO PELO EQTL.VBS ATUALIZADO E TENTE NOVAMENTE. "
            "NENHUMA JANELA EDGE SERÁ FECHADA OU REINICIADA PELO MRO."
        )

    options = Options()
    options.add_experimental_option("debuggerAddress", f"127.0.0.1:{PORTA_EDGE}")
    options.page_load_strategy = "eager"

    caminho_driver = localizar_driver_edge()
    if caminho_driver:
        log(f"MSEDGEDRIVER LOCALIZADO NO CACHE: {caminho_driver}")
        try:
            navegador = webdriver.Edge(service=Service(caminho_driver), options=options)
        except WebDriverException as erro:
            log(f"DRIVER EM CACHE NÃO COMPATÍVEL; TENTANDO SELENIUM MANAGER: {erro}")
            navegador = webdriver.Edge(options=options)
    else:
        log("DRIVER NÃO ENCONTRADO NO CACHE; UTILIZANDO SELENIUM MANAGER.")
        navegador = webdriver.Edge(options=options)

    navegador.set_page_load_timeout(45)
    navegador.implicitly_wait(0)
    log(f"CONECTADO AO EDGE {dados.get('Browser', '')} — PORTA {PORTA_EDGE}.")
    return navegador


# ============================================================
# ÁREA DE TRANSFERÊNCIA
# ============================================================

def ler_clipboard():
    CF_UNICODETEXT = 13
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

    user32.OpenClipboard.argtypes = [wintypes.HWND]
    user32.OpenClipboard.restype = wintypes.BOOL
    user32.GetClipboardData.argtypes = [wintypes.UINT]
    user32.GetClipboardData.restype = wintypes.HANDLE
    user32.CloseClipboard.restype = wintypes.BOOL
    kernel32.GlobalLock.argtypes = [wintypes.HGLOBAL]
    kernel32.GlobalLock.restype = ctypes.c_void_p
    kernel32.GlobalUnlock.argtypes = [wintypes.HGLOBAL]
    kernel32.GlobalUnlock.restype = wintypes.BOOL

    if not user32.OpenClipboard(None):
        raise RuntimeError("NÃO FOI POSSÍVEL ABRIR A ÁREA DE TRANSFERÊNCIA DO WINDOWS.")
    try:
        handle = user32.GetClipboardData(CF_UNICODETEXT)
        if not handle:
            return ""
        ponteiro = kernel32.GlobalLock(handle)
        if not ponteiro:
            return ""
        try:
            return ctypes.wstring_at(ponteiro)
        finally:
            kernel32.GlobalUnlock(handle)
    finally:
        user32.CloseClipboard()


def validar_clipboard():
    conteudo = ler_clipboard()
    if not conteudo or not conteudo.strip():
        raise RuntimeError("ÁREA DE TRANSFERÊNCIA VAZIA: NENHUM DADO COPIADO DO FINALIZAR.")
    linhas = [linha for linha in conteudo.splitlines() if linha.strip()]
    colunas = max((len(linha.split("\t")) for linha in linhas), default=0)
    log(f"CLIPBOARD VALIDADO: {len(linhas)} LINHA(S), ATÉ {colunas} COLUNA(S).")


# ============================================================
# ABA SHAREPOINT — CRIA DIRETAMENTE A ABA E A URL CORRETAS
# ============================================================

def preparar_aba_lista(navegador):
    """Cria uma nova aba pelo próprio Selenium e navega para a lista MRO."""
    log("CRIANDO NOVA ABA NA SESSÃO EDGE COMPARTILHADA...")
    abas_anteriores = set(navegador.window_handles)

    # A criação de aba pelo Selenium mantém o controle do WebDriver no novo alvo.
    navegador.switch_to.new_window("tab")
    nova_aba = navegador.current_window_handle
    if nova_aba in abas_anteriores:
        raise RuntimeError("O EDGE NÃO CRIOU UMA NOVA ABA PARA O SHAREPOINT.")

    log(f"NOVA ABA CRIADA: {nova_aba}. NAVEGANDO PARA O SHAREPOINT...")
    navegador.set_page_load_timeout(60)
    try:
        navegador.get(URL_LISTA_SHAREPOINT)
    except Exception as erro:
        # Algumas páginas SharePoint mantêm requisições longas; continuar somente
        # se a navegação realmente chegou ao domínio esperado.
        url_parcial = (navegador.current_url or "").lower()
        if DOMINIO_LISTA not in url_parcial:
            raise RuntimeError(f"FALHA AO ABRIR A URL DO SHAREPOINT: {erro}") from erro
        log(f"CARREGAMENTO COMPLETO DEMOROU; URL DO SHAREPOINT JÁ FOI ABERTA: {erro}")

    WebDriverWait(navegador, 45, poll_frequency=0.25).until(
        lambda driver: (
            DOMINIO_LISTA in (driver.current_url or "").lower()
            and driver.execute_script("return document.readyState") in ("interactive", "complete")
        )
    )
    log(f"SHAREPOINT CARREGADO: {navegador.current_url}")
    log("ABAS ORIGINAIS DO EQUATORIAL BI E SAP PRESERVADAS.")


# ============================================================
# AÇÕES NO SHAREPOINT
# ============================================================

def clicar_elemento(navegador, elemento):
    navegador.execute_script(
        "arguments[0].scrollIntoView({block:'center', inline:'nearest'});", elemento
    )
    try:
        elemento.click()
    except WebDriverException:
        navegador.execute_script("arguments[0].click();", elemento)


def editar_modo_grade(navegador):
    log("LOCALIZANDO COMANDO EDITAR NO MODO DE EXIBIÇÃO DE GRADE...")

    def localizar(driver):
        seletores = [
            "button[data-id='editInGridView'][data-automationid='gridCommand']",
            "button[data-id='editInGridView']",
            "[data-id='editInGridView']",
        ]
        for seletor in seletores:
            for elemento in driver.find_elements(By.CSS_SELECTOR, seletor):
                try:
                    if elemento.is_displayed() and elemento.is_enabled():
                        return elemento
                except StaleElementReferenceException:
                    continue
        spans = driver.find_elements(
            By.XPATH,
            "//span[contains(normalize-space(.), 'Editar no modo de exibição de grade')]"
        )
        for span in spans:
            try:
                if span.is_displayed():
                    botoes = span.find_elements(By.XPATH, "./ancestor::button[1]")
                    alvo = botoes[0] if botoes else span
                    if alvo.is_displayed() and alvo.is_enabled():
                        return alvo
            except StaleElementReferenceException:
                continue
        return False

    botao = WebDriverWait(navegador, 25, poll_frequency=0.25).until(localizar)
    clicar_elemento(navegador, botao)
    log("MODO DE EDIÇÃO EM GRADE ATIVADO.")
    WebDriverWait(navegador, 12, poll_frequency=0.25).until(
        lambda d: bool(d.find_elements(By.CSS_SELECTOR, "div[role='gridcell']"))
    )


def pesquisar_valor_na_grade(navegador, texto_pesquisa):
    log(f"PESQUISANDO O IDENTIFICADOR {texto_pesquisa} NA GRADE...")

    def localizar(driver):
        campos = driver.find_elements(
            By.CSS_SELECTOR,
            "input[type='search'][placeholder='Pesquisar'], input[role='combobox'][placeholder='Pesquisar']",
        )
        for campo in campos:
            try:
                if campo.is_displayed() and campo.is_enabled():
                    return campo
            except StaleElementReferenceException:
                continue
        return False

    campo = WebDriverWait(navegador, 20, poll_frequency=0.25).until(localizar)
    clicar_elemento(navegador, campo)
    campo.send_keys(Keys.CONTROL, "a")
    campo.send_keys(Keys.BACKSPACE)
    campo.send_keys(texto_pesquisa)
    campo.send_keys(Keys.ENTER)
    log("PESQUISA ENVIADA.")
    time.sleep(1.5)


def colar_na_primeira_celula_disponivel(navegador):
    log("LOCALIZANDO PRIMEIRA CÉLULA DISPONÍVEL (field-Datasolici)...")

    def localizar(driver):
        celulas = driver.find_elements(
            By.CSS_SELECTOR,
            "div[role='gridcell'][data-automationid='field-Datasolici']",
        )
        for celula in celulas:
            try:
                if celula.is_displayed():
                    return celula
            except StaleElementReferenceException:
                continue
        return False

    celula = WebDriverWait(navegador, 20, poll_frequency=0.25).until(localizar)
    clicar_elemento(navegador, celula)
    time.sleep(0.3)
    ativo = navegador.switch_to.active_element
    log(f"CÉLULA ATIVADA. ELEMENTO EM FOCO: {ativo.tag_name}.")
    ativo.send_keys(Keys.CONTROL, "v")
    log("COMANDO CTRL+V ENVIADO PARA O SHAREPOINT.")
    time.sleep(2)


def executar_automacao():
    navegador = None
    try:
        validar_clipboard()
        if not obter_edge_debug():
            raise RuntimeError("EDGE DO EQUATORIAL BI NÃO ESTÁ DISPONÍVEL NA PORTA 9222.")
        log("CONECTANDO AO EDGE DO EQUATORIAL BI; NENHUMA JANELA SERÁ FECHADA...")
        navegador = conectar_edge()
        preparar_aba_lista(navegador)
        pesquisar_valor_na_grade(navegador, VALOR_PESQUISA)
        editar_modo_grade(navegador)
        colar_na_primeira_celula_disponivel(navegador)
        log("PROCESSO MRO CONCLUÍDO. EQUATORIAL BI, SAP E OUTRAS ABAS PERMANECEM ABERTOS.")
    except Exception as erro:
        log(f"FALHA NO MRO: {type(erro).__name__}: {erro}")
        if navegador is not None:
            try:
                log(f"URL NO MOMENTO DA FALHA: {navegador.current_url}")
                log(f"TÍTULO NO MOMENTO DA FALHA: {navegador.title}")
                pasta_diag = os.path.join(PASTA_LOG, "mro_falha.png")
                navegador.save_screenshot(pasta_diag)
                log(f"CAPTURA DE DIAGNÓSTICO: {pasta_diag}")
            except Exception as diag_erro:
                log(f"NÃO FOI POSSÍVEL GERAR DIAGNÓSTICO DO NAVEGADOR: {diag_erro}")
        log(traceback.format_exc())
        raise
    finally:
        # Encerrar apenas o serviço local do WebDriver; não fechar a sessão Edge.
        # Apenas encerra o serviço do WebDriver; a sessão Edge anexada continua aberta.
        if navegador is not None:
            try:
                navegador.service.stop()
                log("SERVIÇO WEBDRIVER ENCERRADO; EDGE E TODAS AS ABAS FORAM PRESERVADOS.")
            except Exception as erro:
                log(f"AVISO AO ENCERRAR DRIVER (EDGE PRESERVADO): {erro}")


def main():
    os.makedirs(PASTA_LOG, exist_ok=True)
    with open(ARQUIVO_LOG, "w", encoding="utf-8", buffering=1) as arquivo_log:
        with redirect_stdout(arquivo_log), redirect_stderr(arquivo_log):
            log("=" * 68)
            log("MRO — AUTOMAÇÃO SHAREPOINT NA SESSÃO DO EQUATORIAL BI")
            log(time.strftime("INÍCIO: %d/%m/%Y %H:%M:%S"))
            log(f"PYTHON: {sys.executable}")
            executar_automacao()


if __name__ == "__main__":
    main()
