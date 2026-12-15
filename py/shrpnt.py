# -*- coding: utf-8 -*-
"""Envia as linhas visíveis da SHRPNT para a lista AT/OBRAS do SharePoint."""

import os
import sys
import json
import time
import ctypes
import shutil
import traceback
from pathlib import Path
from contextlib import redirect_stdout, redirect_stderr
from urllib.request import urlopen

from selenium import webdriver
from selenium.webdriver.edge.options import Options
from selenium.webdriver.edge.service import Service
from selenium.webdriver.common.by import By
from selenium.webdriver.common.keys import Keys
from selenium.webdriver.support.ui import WebDriverWait
from selenium.common.exceptions import WebDriverException, StaleElementReferenceException

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PORTA_EDGE = 9222
URL_LISTA = (
    "https://grupoequatorialenergia.sharepoint.com/sites/SolicitaodeMateriais/"
    "Lists/5%20%20Solicitao_Materiais_AT_OBRAS/Aguardando%20Atendimento.aspx"
)
DOMINIO = "grupoequatorialenergia.sharepoint.com"
VALOR_PESQUISA = "999999999"
PASTA_LOG = os.path.join(BASE_DIR, "log")
ARQUIVO_LOG = os.path.join(PASTA_LOG, "shrpnt.log")


def log(mensagem):
    print(mensagem, flush=True)


def obter_edge_debug():
    try:
        with urlopen(f"http://127.0.0.1:{PORTA_EDGE}/json/version", timeout=2) as resposta:
            dados = json.loads(resposta.read().decode("utf-8", errors="replace"))
        if dados.get("webSocketDebuggerUrl") and "Edg/" in str(dados.get("Browser", "")):
            return dados
    except Exception:
        pass
    return None


def localizar_driver_edge():
    candidatos = []
    executavel = shutil.which("msedgedriver.exe") or shutil.which("msedgedriver")
    if executavel:
        candidatos.append(executavel)
    raiz = Path.home() / ".cache" / "selenium" / "msedgedriver" / "win64"
    if raiz.is_dir():
        candidatos.extend(str(p / "msedgedriver.exe") for p in raiz.iterdir())
    candidatos = [p for p in candidatos if os.path.isfile(p)]
    if not candidatos:
        return None
    return max(candidatos, key=lambda p: tuple(int(x) if x.isdigit() else 0 for x in Path(p).parent.name.split(".")))


def conectar_edge():
    dados = obter_edge_debug()
    if not dados:
        raise RuntimeError("SESSÃO EDGE DO APLICATIVO NÃO ENCONTRADA NA PORTA 9222.")
    options = Options()
    options.add_experimental_option("debuggerAddress", f"127.0.0.1:{PORTA_EDGE}")
    options.page_load_strategy = "eager"
    driver_path = localizar_driver_edge()
    try:
        navegador = webdriver.Edge(service=Service(driver_path), options=options) if driver_path else webdriver.Edge(options=options)
    except WebDriverException:
        navegador = webdriver.Edge(options=options)
    navegador.set_page_load_timeout(60)
    navegador.implicitly_wait(0)
    log(f"CONECTADO AO EDGE: {dados.get('Browser', '')}")
    return navegador


def definir_clipboard(texto):
    """Grava texto Unicode no clipboard do Windows sem depender de pyperclip."""
    if os.name != "nt":
        raise RuntimeError("A automação de clipboard exige Windows.")
    user32 = ctypes.windll.user32
    kernel32 = ctypes.windll.kernel32
    CF_UNICODETEXT, GMEM_MOVEABLE = 13, 0x0002
    dados = (texto + "\0").encode("utf-16-le")
    user32.OpenClipboard.argtypes = [ctypes.c_void_p]
    user32.OpenClipboard.restype = ctypes.c_bool
    user32.SetClipboardData.argtypes = [ctypes.c_uint, ctypes.c_void_p]
    user32.SetClipboardData.restype = ctypes.c_void_p
    kernel32.GlobalAlloc.argtypes = [ctypes.c_uint, ctypes.c_size_t]
    kernel32.GlobalAlloc.restype = ctypes.c_void_p
    kernel32.GlobalLock.argtypes = [ctypes.c_void_p]
    kernel32.GlobalLock.restype = ctypes.c_void_p
    kernel32.GlobalUnlock.argtypes = [ctypes.c_void_p]
    kernel32.GlobalUnlock.restype = ctypes.c_bool
    kernel32.GlobalFree.argtypes = [ctypes.c_void_p]
    kernel32.GlobalFree.restype = ctypes.c_void_p

    if not user32.OpenClipboard(None):
        raise RuntimeError("NÃO FOI POSSÍVEL ABRIR A ÁREA DE TRANSFERÊNCIA.")
    memoria = None
    try:
        user32.EmptyClipboard()
        memoria = kernel32.GlobalAlloc(GMEM_MOVEABLE, len(dados))
        if not memoria:
            raise RuntimeError("NÃO FOI POSSÍVEL ALOCAR MEMÓRIA PARA O CLIPBOARD.")
        ponteiro = kernel32.GlobalLock(memoria)
        if not ponteiro:
            raise RuntimeError("NÃO FOI POSSÍVEL BLOQUEAR A MEMÓRIA DO CLIPBOARD.")
        ctypes.memmove(ponteiro, dados, len(dados))
        kernel32.GlobalUnlock(memoria)
        if not user32.SetClipboardData(CF_UNICODETEXT, memoria):
            raise RuntimeError("NÃO FOI POSSÍVEL GRAVAR OS DADOS NO CLIPBOARD.")
        memoria = None  # propriedade transferida ao Windows
    finally:
        if memoria:
            kernel32.GlobalFree(memoria)
        user32.CloseClipboard()


def montar_tsv(arquivo_dados):
    with open(arquivo_dados, "r", encoding="utf-8") as arquivo:
        dados = json.load(arquivo)
    linhas = dados.get("linhas") or []
    if not linhas:
        raise RuntimeError("NENHUMA LINHA FOI RECEBIDA DA PÁGINA VALIDAR.")
    tsv = "\r\n".join(
        "\t".join(str(valor if valor is not None else "").replace("\t", " ").replace("\r", " ").replace("\n", " ") for valor in linha)
        for linha in linhas
    )
    log(f"DADOS RECEBIDOS: {len(linhas)} LINHA(S), {len(linhas[0])} COLUNA(S).")
    return tsv


def aguardar_login_e_lista(navegador):
    log("ABRINDO A LISTA AT/OBRAS DO SHAREPOINT...")
    try:
        navegador.get(URL_LISTA)
    except WebDriverException as erro:
        log(f"CARREGAMENTO INICIAL INTERROMPIDO; VERIFICANDO SESSÃO: {erro}")

    url = (navegador.current_url or "").lower()
    if DOMINIO not in url or "login" in url or "microsoftonline" in url:
        log("LOGIN DO SHAREPOINT NECESSÁRIO. AGUARDANDO AUTENTICAÇÃO MANUAL...")
        WebDriverWait(navegador, 240, poll_frequency=1).until(
            lambda d: DOMINIO in (d.current_url or "").lower()
            and "login" not in (d.current_url or "").lower()
            and "microsoftonline" not in (d.current_url or "").lower()
        )
        log("SESSÃO SHAREPOINT IDENTIFICADA. ABRINDO A LISTA SOLICITADA...")
        navegador.get(URL_LISTA)

    WebDriverWait(navegador, 90, poll_frequency=0.5).until(
        lambda d: DOMINIO in (d.current_url or "").lower()
        and d.execute_script("return document.readyState") in ("interactive", "complete")
    )
    log(f"LISTA ABERTA: {navegador.current_url}")


def clicar(navegador, elemento):
    navegador.execute_script("arguments[0].scrollIntoView({block:'center',inline:'nearest'});", elemento)
    try:
        elemento.click()
    except WebDriverException:
        navegador.execute_script("arguments[0].click();", elemento)


def pesquisar_lista(navegador):
    log(f"PESQUISANDO {VALOR_PESQUISA} NA LISTA...")
    campo = WebDriverWait(navegador, 45, poll_frequency=0.5).until(
        lambda d: next((e for e in d.find_elements(
            By.CSS_SELECTOR,
            "input[role='combobox'][placeholder='Pesquisar nesta lista'], input[aria-label^='Caixa de pesquisa']"
        ) if e.is_displayed() and e.is_enabled()), False)
    )
    clicar(navegador, campo)
    campo.send_keys(Keys.CONTROL, "a")
    campo.send_keys(VALOR_PESQUISA)
    campo.send_keys(Keys.ENTER)
    log("PESQUISA CONFIRMADA COM ENTER.")
    time.sleep(2)


def editar_grade(navegador):
    log("ATIVANDO EDITAR NO MODO DE EXIBIÇÃO DE GRADE...")
    botao = WebDriverWait(navegador, 35, poll_frequency=0.5).until(
        lambda d: next((e for e in d.find_elements(
            By.CSS_SELECTOR, "button[data-id='editInGridView'][data-automationid='gridCommand']"
        ) if e.is_displayed() and e.is_enabled()), False)
    )
    clicar(navegador, botao)
    WebDriverWait(navegador, 30, poll_frequency=0.5).until(
        lambda d: d.find_elements(By.CSS_SELECTOR, "div[role='gridcell']")
    )
    log("MODO DE EXIBIÇÃO DE GRADE ATIVADO.")


def colar_primeira_celula(navegador):
    log("LOCALIZANDO A PRIMEIRA CÉLULA DA COLUNA ORDEM...")
    celula = WebDriverWait(navegador, 35, poll_frequency=0.5).until(
        lambda d: next((e for e in d.find_elements(
            By.CSS_SELECTOR, "div[role='gridcell'][data-automationid='field-Ordem']"
        ) if e.is_displayed()), False)
    )
    clicar(navegador, celula)
    time.sleep(0.4)
    navegador.switch_to.active_element.send_keys(Keys.CONTROL, "v")
    log("CTRL+V ENVIADO PARA A PRIMEIRA CÉLULA.")
    time.sleep(2)


def executar(arquivo_dados):
    navegador = None
    try:
        texto = montar_tsv(arquivo_dados)
        definir_clipboard(texto)
        navegador = conectar_edge()
        navegador.switch_to.new_window("tab")
        aguardar_login_e_lista(navegador)
        pesquisar_lista(navegador)
        editar_grade(navegador)
        colar_primeira_celula(navegador)
        log("ENVIO PARA A LISTA AT/OBRAS CONCLUÍDO. AS DEMAIS ABAS FORAM PRESERVADAS.")
    except Exception as erro:
        log(f"FALHA NO ENVIO SHRPNT: {type(erro).__name__}: {erro}")
        if navegador is not None:
            try:
                log(f"URL DA FALHA: {navegador.current_url}")
                navegador.save_screenshot(os.path.join(PASTA_LOG, "shrpnt_falha.png"))
            except Exception:
                pass
        log(traceback.format_exc())
        raise
    finally:
        if navegador is not None:
            try:
                navegador.service.stop()
                log("SERVIÇO WEBDRIVER ENCERRADO; EDGE E ABAS PRESERVADOS.")
            except Exception as erro:
                log(f"AVISO AO ENCERRAR WEBDRIVER: {erro}")


def main():
    if len(sys.argv) < 2:
        raise SystemExit("INFORME O CAMINHO DO ARQUIVO JSON COM AS LINHAS.")
    os.makedirs(PASTA_LOG, exist_ok=True)
    with open(ARQUIVO_LOG, "w", encoding="utf-8", buffering=1) as arquivo_log:
        with redirect_stdout(arquivo_log), redirect_stderr(arquivo_log):
            log("=" * 65)
            log("SHRPNT — ENVIO PARA SHAREPOINT AT/OBRAS")
            log(time.strftime("INÍCIO: %d/%m/%Y %H:%M:%S"))
            log(f"PYTHON: {sys.executable}")
            executar(sys.argv[1])


if __name__ == "__main__":
    main()
