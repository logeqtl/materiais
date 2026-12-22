# -*- coding: utf-8 -*-
"""Cola os dados de FINALIZAR na lista MRO do SharePoint usando o Edge dedicado C:\\EDGE via Playwright."""

import os
import sys
import time
import ctypes
from ctypes import wintypes
from urllib.parse import unquote, urlsplit
from playwright.sync_api import Error as PlaywrightError, expect



# ============================================================
# CONFIGURAÇÕES
# ============================================================

PASTA_PROJETO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PASTA_PROJETO not in sys.path:
    sys.path.insert(0, PASTA_PROJETO)
from modulos.playwright_compat import (
    webdriver, Options,
)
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


def conectar_edge():
    """Conecta por Playwright ao Edge persistente C:\\EDGE iniciado pelo ATD."""
    navegador = webdriver.Edge(options=Options())
    navegador.set_page_load_timeout(45)
    navegador.implicitly_wait(0)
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
    return conteudo


# ============================================================
# ABA SHAREPOINT — CRIA DIRETAMENTE A ABA E A URL CORRETAS
# ============================================================

def eh_lista_mro(url):
    alvo = urlsplit(URL_LISTA_SHAREPOINT)
    atual = urlsplit(url)
    return (atual.scheme == "https" and atual.netloc.lower() == DOMINIO_LISTA
            and unquote(atual.path).casefold() == unquote(alvo.path).casefold())


def preparar_aba_lista(navegador):
    navegador.open_new_tab()
    pagina = navegador._page
    pagina.bring_to_front()
    try:
        pagina.goto(URL_LISTA_SHAREPOINT, wait_until="commit", timeout=30000)
    except PlaywrightError:
        if not eh_lista_mro(pagina.url):
            raise RuntimeError("Não foi possível abrir a lista MRO.") from None


def localizar_pesquisa(pagina, segundos):
    limite = time.monotonic() + segundos
    expandido = False
    seletor = (
        'input:is([type="search"],[role="searchbox"],[role="combobox"],'
        '[placeholder*="pesquis" i],[aria-label*="pesquis" i],'
        '[placeholder*="search" i],[aria-label*="search" i],'
        '[placeholder*="buscar" i],[aria-label*="buscar" i]),'
        '[role="search"] input, [data-automationid*="search" i] input'
    )
    while time.monotonic() < limite:
        if pagina.is_closed():
            raise RuntimeError("A aba da lista foi fechada.")
        if eh_lista_mro(pagina.url):
            candidatos = []
            for frame in pagina.frames:
                if frame != pagina.main_frame and urlsplit(frame.url).hostname != DOMINIO_LISTA:
                    continue
                try:
                    campos = frame.locator(seletor)
                    dados = campos.evaluate_all("""els => els.map((e,i) => {
                        const rotulo = [e.placeholder,e.getAttribute('aria-label'),e.title,
                            e.getAttribute('data-automationid'),e.id].join(' ').toLowerCase();
                        if (!e.getClientRects().length || getComputedStyle(e).visibility !== 'visible'
                            || e.disabled || e.readOnly || e.closest('[role=gridcell],[aria-hidden=true]')
                            || /organiz|toda a empresa|microsoft 365|todos os sites/.test(rotulo)) return null;
                        const busca = /pesquis|search|buscar/.test(rotulo)
                            || e.type==='search' || e.getAttribute('role')==='searchbox'
                            || e.closest('[role=search],[data-automationid*="search" i]');
                        if (!busca) return null;
                        return [i,/lista|this list|listsearch/.test(rotulo) ? 3 :
                            e.type==='search'||e.getAttribute('role')==='searchbox' ? 2 : 1];
                    }).filter(Boolean)""")
                    candidatos.extend((nota, campos.nth(i)) for i, nota in dados)
                except PlaywrightError:
                    continue
            if candidatos:
                melhor = max(n for n, _ in candidatos)
                alvos = [c for n,c in candidatos if n == melhor]
                if len(alvos) == 1:
                    return alvos[0]
            elif not expandido:
                botao = pagina.locator('button[aria-label*="pesquisar nesta lista" i]:visible,'
                    'button[aria-label*="search this list" i]:visible,'
                    'button[aria-label="Pesquisar" i]:visible,button[aria-label="Search" i]:visible')
                if botao.count() == 1:
                    try:
                        botao.click(timeout=700)
                        expandido = True
                    except PlaywrightError:
                        pass
        pagina.wait_for_timeout(150)
    if not eh_lista_mro(pagina.url):
        raise RuntimeError("A lista MRO não abriu. Confira o login e o acesso no Edge.")
    raise RuntimeError("Não foi possível identificar um único campo de pesquisa na lista MRO.")


def pesquisar_valor_na_grade(navegador, texto_pesquisa):
    pagina = navegador._page
    for tentativa in range(3):
        campo = localizar_pesquisa(pagina, 45 if not tentativa else 5)
        try:
            campo.click(timeout=1800)
            campo.press("Control+a", timeout=1200)
            campo.press_sequentially(texto_pesquisa, delay=18, timeout=2500)
            pagina.wait_for_timeout(120)
            if campo.input_value(timeout=1200) == texto_pesquisa and eh_lista_mro(pagina.url):
                break
        except PlaywrightError:
            if pagina.is_closed():
                raise
    else:
        raise RuntimeError("O SharePoint não manteve os dez noves. Colagem cancelada.")
    campo.press("Enter", timeout=2500)
    pagina.wait_for_timeout(180)
    if not eh_lista_mro(pagina.url):
        raise RuntimeError("A página mudou após o primeiro Enter.")
    try:
        campo = localizar_pesquisa(pagina, 1.5)
    except RuntimeError:
        # A pesquisa pode ser substituída por um marcador após o primeiro Enter.
        if not pagina.get_by_text(texto_pesquisa, exact=True).first.is_visible():
            raise
    else:
        valor = campo.input_value(timeout=1500)
        if valor == texto_pesquisa:
            campo.press("Enter", timeout=2500)
        elif valor or not pagina.get_by_text(texto_pesquisa, exact=True).first.is_visible():
            raise RuntimeError("A pesquisa foi limpa após o primeiro Enter. Confira a lista.")
    pagina.wait_for_timeout(300)


def editar_modo_grade(navegador):
    botao = navegador._page.locator(
        "[data-id='editInGridView']:visible, "
        "button:visible:has-text('Editar na grade'), "
        "[role='button']:visible:has-text('Editar na grade'), "
        "button:visible:has-text('Editar no modo de exibição de grade'), "
        "[role='button']:visible:has-text('Editar no modo de exibição de grade')"
    ).first
    if not eh_lista_mro(navegador._page.url):
        raise RuntimeError("Destino diferente da lista MRO.")
    botao.click(timeout=20000)


def colar_na_primeira_celula_disponivel(navegador, original):
    pagina = navegador._page
    celula = pagina.locator(
        "[role='gridcell'][data-automationid='field-Datasolici']:visible"
    ).first
    pagina.bring_to_front()
    celula.wait_for(state="visible", timeout=15000)
    try:
        expect(celula).to_have_text("", timeout=10000)
    except AssertionError:
        raise RuntimeError("Data Solicitação ainda preenchida. Colagem cancelada.") from None
    celula.click(timeout=8000)
    # O Lists pode manter o foco no controlador da grade ou em um editor auxiliar.
    # Preserve a seleção feita pelo clique e não force o foco no texto da célula.
    verificar = """el => {
        const linha = el.closest('[role="row"]');
        if (!linha) return "Linha não identificada";
        const grade = el.closest('[role="grid"],[role="treegrid"]');
        const foco = document.activeElement;
        if (el.closest('[aria-busy="true"]')) return 'Grade em atualização';
        if (el.innerText.trim()) return 'Data Solicitação preenchida';
        if (linha?.querySelector('[data-automationid="field-ID"]')?.innerText.trim())
            return 'Linha já possui ID';
        if (foco?.matches('input[type="search"],input[placeholder="Pesquisar"]'))
            return 'Foco na pesquisa';
        const outra = foco?.closest('[role="gridcell"]');
        if (outra && outra !== el) return 'Outra célula em foco';
        if (foco?.matches('input,textarea') && foco.value.trim()) return 'Editor preenchido';
        if (foco === document.body && el.hasAttribute('tabindex')) {
            el.focus({preventScroll:true});
            if (document.activeElement === el) return '';
        }
        if (el.contains(foco) || foco === document.body || foco === linha ||
            foco === grade || grade?.contains(foco) ||
            (el.id && foco?.getAttribute('aria-activedescendant') === el.id) ||
            (foco?.matches('textarea') && foco.clientHeight <= 2))
            return '';
        return 'Foco fora da grade (' + foco?.tagName + ')';
    }"""
    limite = time.monotonic() + 4
    while True:
        motivo = celula.evaluate(verificar, timeout=2500)
        if not motivo:
            break
        if time.monotonic() >= limite:
            raise RuntimeError(motivo + ". Ctrl+V cancelado.")
        pagina.wait_for_timeout(100)
    if not eh_lista_mro(pagina.url):
        raise RuntimeError("A lista mudou. Ctrl+V cancelado.")
    if ler_clipboard() != original:
        raise RuntimeError("Área de transferência alterada. Ctrl+V cancelado.")
    pagina.keyboard.press("Control+v")
    # Não repetir o atalho em caso de resposta lenta ou inconclusiva.
    try:
        expect(celula).not_to_have_text("", timeout=8000)
    except (AssertionError, PlaywrightError):
        raise RuntimeError("Ctrl+V enviado sem confirmação na célula. Confira a grade antes de repetir.") from None


def executar_automacao():
    navegador = None
    aba_mro = None
    def registrar(etapa):
        with open(ARQUIVO_LOG, "w", encoding="utf-8") as arq:
            arq.write(time.strftime("%d/%m/%Y %H:%M:%S | ") + etapa + "\n")
        return etapa
    etapa = "Área de transferência"
    try:
        original = validar_clipboard()
        etapa = registrar("Edge")
        navegador = conectar_edge()
        etapa = registrar("Abertura da lista")
        preparar_aba_lista(navegador)
        aba_mro = navegador._page
        etapa = registrar("Pesquisa")
        pesquisar_valor_na_grade(navegador, VALOR_PESQUISA)
        etapa = registrar("Editar na grade")
        editar_modo_grade(navegador)
        etapa = registrar("Colagem")
        colar_na_primeira_celula_disponivel(navegador, original)
        return f"Ctrl+V enviado. Primeira célula preenchida. Aba SharePoint mantida aberta para conferência. Linhas copiadas: {len(original.splitlines())}."
    except Exception as erro:
        detalhe = (str(erro).strip().splitlines() or [type(erro).__name__])[0]
        raise RuntimeError(f"{etapa} — {detalhe[:180]}") from None
    finally:
        if navegador is not None:
            # Preservar a aba MRO, inclusive em caso de falha na colagem.
            # Não fechar a página, o contexto ou o navegador.
            try:
                if aba_mro is not None and not aba_mro.is_closed():
                    aba_mro.bring_to_front()
            except Exception:
                pass
            try:
                navegador.disconnect()
            except Exception:
                pass


def main():
    os.makedirs(PASTA_LOG, exist_ok=True)
    try:
        resultado = executar_automacao()
        codigo = 0
    except Exception as erro:
        resultado = f"Falha em {erro}"
        codigo = 1
    with open(ARQUIVO_LOG, "w", encoding="utf-8") as arquivo:
        arquivo.write(time.strftime("%d/%m/%Y %H:%M:%S | ") + resultado + "\n")
    return codigo


if __name__ == "__main__":
    sys.exit(main())
