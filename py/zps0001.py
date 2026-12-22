# -*- coding: utf-8 -*-
"""
Atualiza dados/ajustes.xlsx sem iniciar o Microsoft Excel e aciona a importação ZPS0001.

A interface envia somente as oito colunas, na ordem de importação definida
pelo módulo AJUSTES RESERVA. A atualização é feita diretamente com openpyxl
e salva o arquivo de forma atômica. Depois, executar_zps0001 reutiliza o Edge
persistente e seleciona o arquivo pelo seletor nativo do SAP/Windows, permitindo
que o próprio SAP gere o caminho virtual de upload (por exemplo, Z:\temp).
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
import unicodedata
from pathlib import Path

from openpyxl import load_workbook


RAIZ = Path(__file__).resolve().parents[1]
if str(RAIZ) not in sys.path:
    sys.path.insert(0, str(RAIZ))
from modulos.gerenciador_processos import verificar as _verificar_cancelamento
ARQUIVO_PADRAO = RAIZ / "dados" / "ajustes.xlsx"

CABECALHOS_ESPERADOS = (
    "NUMERORESERVA",
    "ITEMRESERVA",
    "QUANTIDADE",
    "DEPOSITO",
    "LOTE",
    "RECEBEDOR",
    "PONTODEDESCARGA",
    "DATADANECESSIDADE",
)


def _normalizar_cabecalho(valor) -> str:
    _verificar_cancelamento()
    texto = str(valor or "").strip().upper()
    texto = unicodedata.normalize("NFKD", texto)
    texto = "".join(ch for ch in texto if not unicodedata.combining(ch))
    return "".join(ch for ch in texto if ch.isalnum())


def atualizar_arquivo(linhas, caminho_arquivo=None):
    """Substitui A2:H... com as linhas recebidas, sem abrir o Excel."""
    _verificar_cancelamento()
    caminho = Path(caminho_arquivo) if caminho_arquivo else ARQUIVO_PADRAO
    if not caminho.is_file():
        raise FileNotFoundError(f"Arquivo não encontrado: {caminho}")

    if not isinstance(linhas, list):
        raise ValueError("Os dados para AJUSTES precisam ser uma lista de linhas.")
    if len(linhas) > 50000:
        raise ValueError("A quantidade de linhas excede o limite de 50.000.")

    dados = []
    for numero, linha in enumerate(linhas, start=1):
        _verificar_cancelamento()
        if not isinstance(linha, (list, tuple)) or len(linha) != 8:
            raise ValueError(f"A linha {numero} precisa conter exatamente 8 colunas.")
        dados.append(list(linha))

    wb = load_workbook(caminho, read_only=False, data_only=False)
    temporario = None
    try:
        ws = wb[wb.sheetnames[0]]
        cabecalhos = tuple(_normalizar_cabecalho(ws.cell(row=1, column=col).value)
                           for col in range(1, 9))
        if cabecalhos != CABECALHOS_ESPERADOS:
            raise ValueError(
                "Os cabeçalhos de ajustes.xlsx não correspondem à estrutura esperada. "
                f"Encontrado: {cabecalhos}"
            )

        # Remove filtros ativos da planilha, inclusive critérios armazenados.
        ws.auto_filter.ref = None
        ws.auto_filter.filterColumn = []
        ws.auto_filter.sortState = None
        for tabela in ws.tables.values():
            _verificar_cancelamento()
            filtro = getattr(tabela, "autoFilter", None)
            if filtro is not None:
                filtro.filterColumn = []
                filtro.sortState = None

        # Limpa somente o bloco de dados A2:H até a última linha usada.
        ultima_linha = max(ws.max_row, 2)
        for numero_linha in range(2, ultima_linha + 1):
            # Linhas ocultas por filtros anteriores voltam a ficar visíveis.
            _verificar_cancelamento()
            ws.row_dimensions[numero_linha].hidden = False
        for linha_planilha in ws.iter_rows(
            min_row=2, max_row=ultima_linha, min_col=1, max_col=8
        ):
            _verificar_cancelamento()
            for celula in linha_planilha:
                _verificar_cancelamento()
                celula.value = None

        # Escreve o novo conteúdo em A2, mantendo estilos e cabeçalhos existentes.
        for indice_linha, valores in enumerate(dados, start=2):
            _verificar_cancelamento()
            for indice_coluna, valor in enumerate(valores, start=1):
                _verificar_cancelamento()
                ws.cell(row=indice_linha, column=indice_coluna).value = valor

        # Grava em arquivo temporário no mesmo diretório e substitui o original.
        with tempfile.NamedTemporaryFile(
            prefix=f".{caminho.stem}_",
            suffix=".xlsx",
            dir=str(caminho.parent),
            delete=False,
        ) as temporario_arquivo:
            temporario = Path(temporario_arquivo.name)

        wb.save(temporario)
        wb.close()
        os.replace(temporario, caminho)
        temporario = None

        return {
            "total": len(dados),
            "arquivo": str(caminho),
            "filtros_limpos": True,
        }
    finally:
        try:
            wb.close()
        except Exception:
            pass
        if temporario is not None:
            try:
                temporario.unlink(missing_ok=True)
            except OSError:
                pass



# ---------------------------------------------------------------------------
# ETAPA SAP ZPS0001: IMPORTAÇÃO DO ARQUIVO AJUSTES.XLSX
# ---------------------------------------------------------------------------
URL_BASE_FIORI = (
    "https://fiori-prds4.sap.equatorialenergia.com.br:44383"
    "/sap/bc/ui2/flp?sap-client=300&sap-language=PT"
)
ROTA_ZPS0001 = "Shell-startGUI?sap-system=FIORI_MENU&sap-ui2-tcode=ZPS0001"
URL_ZPS0001 = URL_BASE_FIORI + "#" + ROTA_ZPS0001

ID_OPCAO_ZPS0001 = "M0:46:::2:2-buttonin"
ID_CAMINHO_ZPS0001 = "M0:46:::5:23"
ID_BOTAO_SELECIONAR_ARQUIVO_ZPS0001 = "ls-inputfieldhelpbutton"
ID_CARREGAR_ZPS0001 = "M0:46:::6:2"

ARQUIVO_LOG_ZPS0001 = RAIZ / "log" / "zps0001.log"


def _log_zps0001(mensagem: str) -> None:
    """Registra cada etapa da importação para diagnóstico local."""
    _verificar_cancelamento()
    from datetime import datetime

    ARQUIVO_LOG_ZPS0001.parent.mkdir(parents=True, exist_ok=True)
    linha = f"{datetime.now():%Y-%m-%d %H:%M:%S} - {mensagem}"
    try:
        with ARQUIVO_LOG_ZPS0001.open("a", encoding="utf-8", buffering=1) as arquivo:
            arquivo.write(linha + "\n")
    except OSError:
        pass


def _seletor_id_zps0001(elemento_id: str) -> str:
    _verificar_cancelamento()
    import json as _json
    return "[id=" + _json.dumps(elemento_id, ensure_ascii=False) + "]"


def _localizar_tela_zps0001(page, timeout=150):
    """
    Aguarda a tela ZPS0001 em qualquer frame, incluindo após SSO.
    Se o Launchpad parar na página inicial, tenta novamente o deep-link
    Shell-startGUI duas vezes em sequência rápida, no mesmo Edge persistente.
    """
    _verificar_cancelamento()
    import time
    from playwright.sync_api import Error as PlaywrightError
    from modulos.playwright_edge import focar_aba_automacao

    inicio = time.monotonic()
    hash_alvo = "#" + ROTA_ZPS0001
    login_focado = False
    shell_pronto_desde = None
    tentativas_rapidas_feitas = False
    ultima_url = None

    ids = (
        ID_OPCAO_ZPS0001,
        ID_CAMINHO_ZPS0001,
        ID_CARREGAR_ZPS0001,
    )

    while time.monotonic() - inicio < timeout:
        _verificar_cancelamento()
        if page.is_closed():
            raise RuntimeError("A ABA SAP ZPS0001 FOI FECHADA DURANTE A ABERTURA.")

        url_atual = page.url or ""
        url_lower = url_atual.lower()

        # O SSO pode levar a uma página Microsoft/SAML; manter a aba visível.
        if not login_focado and (
            "login.microsoftonline.com" in url_lower or "/saml2" in url_lower
        ):
            estado_foco = focar_aba_automacao(page)
            _log_zps0001(f"ABA SAP ATIVADA PARA AUTENTICAÇÃO: {estado_foco}")
            login_focado = True

        # Localiza os três controles no mesmo documento/frame do SAP GUI for HTML.
        for frame in reversed(list(page.frames)):
            _verificar_cancelamento()
            try:
                if frame.is_detached():
                    continue
                localizadores = [frame.locator(_seletor_id_zps0001(i)) for i in ids]
                if all(
                    loc.count() >= 1 and loc.first.is_visible(timeout=200)
                    for loc in localizadores
                ):
                    _log_zps0001(
                        f"TELA ZPS0001 LOCALIZADA NO FRAME '{frame.name or '(sem nome)'}'."
                    )
                    return frame
            except PlaywrightError:
                continue
            except Exception:
                continue

        if "/sap/bc/ui2/flp" in url_lower:
            if url_atual != ultima_url:
                _log_zps0001(f"AGUARDANDO TELA ZPS0001. URL={url_atual[:240]}")
                ultima_url = url_atual

            # Confirma que o Shell está pronto antes de repetir a navegação.
            shell_pronto = False
            hash_atual = ""
            try:
                estado = page.evaluate("""() => ({
                    shellPronto: !!(window.sap && window.sap.ushell && window.sap.ushell.Container),
                    hash: window.location.hash || ''
                })""")
                shell_pronto = bool(estado.get("shellPronto"))
                hash_atual = str(estado.get("hash") or "")
            except Exception:
                pass

            if shell_pronto:
                if hash_atual.casefold() != hash_alvo.casefold():
                    try:
                        page.evaluate(
                            "(rota) => { window.location.hash = '#' + rota; }",
                            ROTA_ZPS0001,
                        )
                        _log_zps0001("DEEP-LINK ZPS0001 REAPLICADO AO HASH DO FIORI.")
                    except Exception as erro:
                        _log_zps0001(
                            f"NÃO FOI POSSÍVEL REAPLICAR O HASH ZPS0001: {erro}"
                        )
                    shell_pronto_desde = None
                elif shell_pronto_desde is None:
                    shell_pronto_desde = time.monotonic()
                elif (
                    not tentativas_rapidas_feitas
                    and time.monotonic() - shell_pronto_desde >= 0.65
                ):
                    tentativas_rapidas_feitas = True
                    _log_zps0001(
                        "FIORI NA PÁGINA INICIAL. REAPLICANDO O DEEP-LINK ZPS0001 "
                        "DUAS VEZES EM SEQUÊNCIA RÁPIDA."
                    )
                    for tentativa in (1, 2):
                        # Antes de navegar, verifica se a transação abriu nesse intervalo.
                        _verificar_cancelamento()
                        tela_encontrada = False
                        for frame in reversed(list(page.frames)):
                            _verificar_cancelamento()
                            try:
                                if frame.is_detached():
                                    continue
                                locs = [frame.locator(_seletor_id_zps0001(i)) for i in ids]
                                if all(
                                    loc.count() >= 1 and loc.first.is_visible(timeout=150)
                                    for loc in locs
                                ):
                                    _log_zps0001(
                                        f"ZPS0001 ABRIU ANTES DA TENTATIVA {tentativa}/2."
                                    )
                                    return frame
                            except Exception:
                                continue
                        try:
                            resposta = page.goto(
                                URL_ZPS0001,
                                wait_until="commit",
                                timeout=15000,
                            )
                            focar_aba_automacao(page)
                            _log_zps0001(
                                f"TENTATIVA FIORI ZPS0001 {tentativa}/2. "
                                f"HTTP={getattr(resposta, 'status', None)}; URL={page.url}"
                            )
                        except Exception as erro:
                            _log_zps0001(
                                f"TENTATIVA FIORI ZPS0001 {tentativa}/2: "
                                f"{type(erro).__name__}: {erro}"
                            )
                        time.sleep(0.18)
            else:
                shell_pronto_desde = None

        time.sleep(0.10)

    raise TimeoutError(
        "A TELA ZPS0001 NÃO FOI ABERTA NO FIORI DENTRO DO TEMPO LIMITE. "
        "A ABA SAP FOI MANTIDA ABERTA PARA CONFERÊNCIA. "
        "Consulte log/zps0001.log."
    )


def _clicar_controle_zps0001(frame, elemento_id: str, descricao: str) -> None:
    """Clica no controle SAP, relocalizando-o caso o WebGUI reconstrua o DOM."""
    _verificar_cancelamento()
    import time

    seletor = _seletor_id_zps0001(elemento_id)
    ultimo_erro = None
    limite = time.monotonic() + 15
    while time.monotonic() < limite:
        _verificar_cancelamento()
        try:
            locator = frame.locator(seletor).filter(visible=True)
            if locator.count() != 1:
                raise RuntimeError(
                    f"CONTROLE {descricao} AUSENTE OU AMBÍGUO: {locator.count()}."
                )
            locator.click(timeout=2500)
            return
        except Exception as erro:
            ultimo_erro = erro
            try:
                locator = frame.locator(seletor).filter(visible=True)
                if locator.count() == 1:
                    locator.evaluate("el => el.click()")
                    return
            except Exception as erro_fallback:
                ultimo_erro = erro_fallback
            time.sleep(0.12)
    raise RuntimeError(f"NÃO FOI POSSÍVEL CLICAR EM {descricao}: {ultimo_erro}")



def _garantir_opcao_importacao_zps0001(frame) -> None:
    """Mantém a primeira opção selecionada sem clicar novamente se já estiver marcada."""
    _verificar_cancelamento()
    seletor = _seletor_id_zps0001(ID_OPCAO_ZPS0001)
    locator = frame.locator(seletor)
    if locator.count() == 1:
        try:
            if locator.first.is_checked():
                _log_zps0001("OPÇÃO 1 JÁ ESTAVA SELECIONADA; CLIQUE IGNORADO.")
                return
        except Exception:
            pass
    _log_zps0001("SELECIONANDO A OPÇÃO 1 DE IMPORTAÇÃO.")
    _clicar_controle_zps0001(frame, ID_OPCAO_ZPS0001, "OPÇÃO DE IMPORTAÇÃO")


def _clicar_campo_caminho_zps0001(frame) -> None:
    """Clica no campo digitável P_DIR para liberar o seletor F4 do SAP."""
    _verificar_cancelamento()
    import time

    seletor = _seletor_id_zps0001(ID_CAMINHO_ZPS0001)
    limite = time.monotonic() + 20
    ultimo_erro = None

    while time.monotonic() < limite:
        _verificar_cancelamento()
        try:
            locator = frame.locator(seletor)
            visiveis = [
                locator.nth(i) for i in range(locator.count())
                if locator.nth(i).is_visible()
            ]
            if len(visiveis) != 1:
                raise RuntimeError(
                    "CAMPO DIGITÁVEL P_DIR AUSENTE OU AMBÍGUO: "
                    f"{len(visiveis)} elemento(s) visível(is)."
                )

            campo = visiveis[0]
            if not campo.is_enabled():
                raise RuntimeError("CAMPO DIGITÁVEL P_DIR ESTÁ DESABILITADO.")
            campo.click(timeout=2500)
            _log_zps0001(
                "CAMPO DIGITÁVEL P_DIR (M0:46:::5:23) CLICADO PARA LIBERAR "
                "O BOTÃO SELEÇÃO DE ARQUIVO."
            )
            return
        except Exception as erro:
            ultimo_erro = erro
            time.sleep(0.20)

    raise TimeoutError(
        "NÃO FOI POSSÍVEL CLICAR NO CAMPO DIGITÁVEL P_DIR "
        f"(M0:46:::5:23): {ultimo_erro}"
    )


def _clicar_seletor_arquivo_zps0001(frame, timeout=120) -> None:
    """Aguarda persistentemente a liberação do seletor F4 e só então o aciona."""
    _verificar_cancelamento()
    import time

    seletor = _seletor_id_zps0001(ID_BOTAO_SELECIONAR_ARQUIVO_ZPS0001)
    limite = time.monotonic() + timeout
    ultimo_estado = None
    ultimo_erro = None
    proxima_refocagem = time.monotonic() + 3.0
    _log_zps0001(
        "AGUARDANDO O BOTÃO SELEÇÃO DE ARQUIVO FICAR DISPONÍVEL APÓS O FOCO EM P_DIR."
    )

    while time.monotonic() < limite:
        _verificar_cancelamento()
        agora = time.monotonic()
        # O SAP pode reconstruir o controle enquanto habilita o F4. Reaplicar
        # o foco periodicamente mantém o campo P_DIR ativo até o seletor liberar.
        if agora >= proxima_refocagem:
            try:
                campo = frame.locator(_seletor_id_zps0001(ID_CAMINHO_ZPS0001))
                if campo.count() == 1 and campo.first.is_visible() and campo.first.is_enabled():
                    campo.first.click(timeout=1500)
                proxima_refocagem = agora + 3.0
            except Exception as erro:
                ultimo_erro = erro

        try:
            locator = frame.locator(seletor)
            visiveis = []
            for indice in range(locator.count()):
                _verificar_cancelamento()
                item = locator.nth(indice)
                if not item.is_visible():
                    continue
                estado = item.evaluate("""el => {
                    const css = window.getComputedStyle(el);
                    const rect = el.getBoundingClientRect();
                    const classes = typeof el.className === 'string' ? el.className : '';
                    return {
                        conectado: el.isConnected,
                        largura: rect.width,
                        altura: rect.height,
                        display: css.display,
                        visibility: css.visibility,
                        pointerEvents: css.pointerEvents,
                        disabled: Boolean(el.disabled) || el.getAttribute('aria-disabled') === 'true',
                        classes
                    };
                }""")
                disponivel = (
                    estado.get("conectado")
                    and estado.get("largura", 0) > 0
                    and estado.get("altura", 0) > 0
                    and estado.get("display") != "none"
                    and estado.get("visibility") == "visible"
                    and estado.get("pointerEvents") != "none"
                    and not estado.get("disabled")
                    and "lsField--disabled" not in estado.get("classes", "")
                )
                if disponivel:
                    visiveis.append((item, estado))

            if len(visiveis) == 1:
                botao, estado = visiveis[0]
                try:
                    botao.click(timeout=2500)
                except Exception:
                    # Alguns controles SAP são spans com handler próprio; com
                    # o estado de disponibilidade confirmado, acionamos o click DOM.
                    botao.evaluate("el => el.click()")

                _log_zps0001(
                    "BOTÃO SELEÇÃO DE ARQUIVO ACIONADO APÓS LIBERAÇÃO DO SAP. "
                    f"CLASSES={estado.get('classes', '')}"
                )
                return

            estado_atual = (
                f"visíveis_disponíveis={len(visiveis)}; "
                f"elementos={locator.count()}"
            )
            if estado_atual != ultimo_estado:
                _log_zps0001(
                    "SELETOR DE ARQUIVO AINDA NÃO DISPONÍVEL: " + estado_atual
                )
                ultimo_estado = estado_atual
        except Exception as erro:
            ultimo_erro = erro

        time.sleep(0.20)

    raise TimeoutError(
        "O SAP NÃO LIBEROU O BOTÃO SELEÇÃO DE ARQUIVO MESMO APÓS MANTER "
        "O CAMPO P_DIR EM FOCO. A AUTOMAÇÃO AGUARDOU PERSISTENTEMENTE "
        f"POR {timeout} SEGUNDOS. Último erro: {ultimo_erro or ultimo_estado or '(sem detalhe)'}."
    )


def _clicar_ok_upload_zps0001(page, timeout=12) -> bool:
    """Clica no OK da confirmação SAP 'Upload de arquivo', quando exibida."""
    _verificar_cancelamento()
    import time

    limite = time.monotonic() + timeout
    while time.monotonic() < limite:
        _verificar_cancelamento()
        for frame in reversed(list(page.frames)):
            _verificar_cancelamento()
            try:
                if frame.is_detached():
                    continue
                candidatos = (
                    frame.get_by_role("button", name="OK", exact=True),
                    frame.get_by_text("OK", exact=True),
                )
                for grupo in candidatos:
                    _verificar_cancelamento()
                    for indice in range(grupo.count()):
                        _verificar_cancelamento()
                        item = grupo.nth(indice)
                        try:
                            if not item.is_visible():
                                continue
                            texto = (item.inner_text(timeout=500) or "").strip()
                            aria = (item.get_attribute("aria-label") or "").strip()
                            if texto.casefold() not in ("ok", "") and aria.casefold() != "ok":
                                continue
                            item.click(timeout=2500)
                            _log_zps0001("CONFIRMAÇÃO SAP 'UPLOAD DE ARQUIVO': OK ACIONADO.")
                            return True
                        except Exception:
                            continue
            except Exception:
                continue
        time.sleep(0.15)
    _log_zps0001(
        "CONFIRMAÇÃO VISUAL 'UPLOAD DE ARQUIVO' NÃO APARECEU; "
        "AGUARDANDO O SELETOR NATIVO DO ARQUIVO."
    )
    return False


def _aguardar_caminho_virtual_zps0001(frame, nome_arquivo: str, timeout=45) -> str:
    """Aguarda o SAP preencher P_DIR com o caminho virtual após a seleção local."""
    _verificar_cancelamento()
    import time

    seletor = _seletor_id_zps0001(ID_CAMINHO_ZPS0001)
    limite = time.monotonic() + timeout
    ultimo_valor = ""
    while time.monotonic() < limite:
        _verificar_cancelamento()
        try:
            campo = frame.locator(seletor)
            if campo.count() == 1 and campo.first.is_visible():
                valor = (campo.first.input_value(timeout=1000) or "").strip()
                if valor:
                    ultimo_valor = valor
                    nome_no_sap = valor.replace("\\", "/").rsplit("/", 1)[-1]
                    if nome_no_sap.casefold() == nome_arquivo.casefold():
                        _log_zps0001(
                            f"SAP GEROU O CAMINHO VIRTUAL DO UPLOAD: {valor}"
                        )
                        return valor
        except Exception:
            pass
        time.sleep(0.2)

    raise TimeoutError(
        "O ARQUIVO FOI SELECIONADO, MAS O SAP NÃO PREENCHEU O CAMPO "
        "'CAMINHO DO ARQUIVO' COM O CAMINHO VIRTUAL. "
        f"Último valor observado: {ultimo_valor or '(vazio)'}."
    )


def _copiar_texto_clipboard_zps0001(texto: str) -> None:
    """Copia texto Unicode para o clipboard nativo do Windows."""
    _verificar_cancelamento()
    import ctypes
    import time
    from ctypes import wintypes

    if os.name != "nt":
        raise RuntimeError("A seleção pelo Explorer exige Windows.")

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

    dados = (str(texto) + "\0").encode("utf-16-le")
    memoria = kernel32.GlobalAlloc(GMEM_MOVEABLE, len(dados))
    if not memoria:
        raise ctypes.WinError(ctypes.get_last_error())
    ponteiro = kernel32.GlobalLock(memoria)
    if not ponteiro:
        kernel32.GlobalFree(memoria)
        raise ctypes.WinError(ctypes.get_last_error())
    ctypes.memmove(ponteiro, dados, len(dados))
    kernel32.GlobalUnlock(memoria)

    aberto = False
    limite = time.monotonic() + 4
    while time.monotonic() < limite:
        _verificar_cancelamento()
        if user32.OpenClipboard(None):
            aberto = True
            break
        time.sleep(0.08)
    if not aberto:
        kernel32.GlobalFree(memoria)
        raise ctypes.WinError(ctypes.get_last_error())

    try:
        if not user32.EmptyClipboard():
            raise ctypes.WinError(ctypes.get_last_error())
        if not user32.SetClipboardData(CF_UNICODETEXT, memoria):
            raise ctypes.WinError(ctypes.get_last_error())
        memoria = None  # O Windows assume a propriedade da memória.
    finally:
        user32.CloseClipboard()
        if memoria:
            kernel32.GlobalFree(memoria)


def _encontrar_janela_abrir_zps0001(timeout=35):
    """Localiza a janela nativa do Windows cujo título é Abrir/Open."""
    _verificar_cancelamento()
    import ctypes
    import time
    from ctypes import wintypes

    if os.name != "nt":
        raise RuntimeError("A janela nativa do Explorer só pode ser controlada no Windows.")

    user32 = ctypes.WinDLL("user32", use_last_error=True)
    user32.IsWindowVisible.argtypes = [wintypes.HWND]
    user32.IsWindowVisible.restype = wintypes.BOOL
    user32.GetWindowTextLengthW.argtypes = [wintypes.HWND]
    user32.GetWindowTextLengthW.restype = ctypes.c_int
    user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    user32.GetWindowTextW.restype = ctypes.c_int
    user32.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    user32.GetClassNameW.restype = ctypes.c_int

    callback_type = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, ctypes.c_ssize_t)
    user32.EnumWindows.argtypes = [callback_type, ctypes.c_ssize_t]
    user32.EnumWindows.restype = wintypes.BOOL

    def listar_janelas():
        _verificar_cancelamento()
        encontradas = []

        @callback_type
        def callback(hwnd, _lparam):
            _verificar_cancelamento()
            if not user32.IsWindowVisible(hwnd):
                return True
            tamanho = user32.GetWindowTextLengthW(hwnd)
            titulo_buf = ctypes.create_unicode_buffer(max(tamanho + 1, 2))
            user32.GetWindowTextW(hwnd, titulo_buf, len(titulo_buf))
            classe_buf = ctypes.create_unicode_buffer(256)
            user32.GetClassNameW(hwnd, classe_buf, len(classe_buf))
            titulo = titulo_buf.value.strip()
            classe = classe_buf.value.strip()
            if titulo or classe == "#32770":
                encontradas.append((hwnd, titulo, classe))
            return True

        user32.EnumWindows(callback, 0)
        return encontradas

    limite = time.monotonic() + timeout
    ultima_lista = []
    while time.monotonic() < limite:
        _verificar_cancelamento()
        ultima_lista = listar_janelas()
        for hwnd, titulo, classe in ultima_lista:
            _verificar_cancelamento()
            titulo_normalizado = titulo.casefold()
            if classe == "#32770" and (
                titulo_normalizado in ("abrir", "open")
                or "abrir" in titulo_normalizado
                or "open" in titulo_normalizado
            ):
                _log_zps0001(
                    f"JANELA NATIVA LOCALIZADA: título='{titulo}', classe='{classe}', hwnd={int(hwnd)}"
                )
                return int(hwnd)
        time.sleep(0.15)

    resumo = "; ".join(
        f"{titulo or '(sem título)'} [{classe}]"
        for _, titulo, classe in ultima_lista
        if classe == "#32770" or "abrir" in titulo.casefold() or "open" in titulo.casefold()
    )
    raise TimeoutError(
        "A JANELA NATIVA 'ABRIR' DO WINDOWS NÃO FOI DETECTADA. "
        f"Janelas de diálogo visíveis: {resumo or '(nenhuma encontrada)'}."
    )


def _colar_caminho_e_confirmar_dialogo_zps0001(hwnd: int, caminho: Path) -> None:
    """Foca o diálogo Abrir, cola o caminho sem aspas e pressiona ENTER."""
    _verificar_cancelamento()
    import ctypes
    import time
    from ctypes import wintypes

    user32 = ctypes.WinDLL("user32", use_last_error=True)
    user32.IsWindow.argtypes = [wintypes.HWND]
    user32.IsWindow.restype = wintypes.BOOL
    user32.IsWindowVisible.argtypes = [wintypes.HWND]
    user32.IsWindowVisible.restype = wintypes.BOOL
    user32.GetForegroundWindow.restype = wintypes.HWND
    user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
    user32.ShowWindow.restype = wintypes.BOOL
    user32.BringWindowToTop.argtypes = [wintypes.HWND]
    user32.BringWindowToTop.restype = wintypes.BOOL
    user32.SetForegroundWindow.argtypes = [wintypes.HWND]
    user32.SetForegroundWindow.restype = wintypes.BOOL
    user32.keybd_event.argtypes = [wintypes.BYTE, wintypes.BYTE, wintypes.DWORD, ctypes.c_size_t]
    user32.keybd_event.restype = None

    caminho_texto = str(caminho.resolve())  # Caminho puro, sem aspas.
    _copiar_texto_clipboard_zps0001(caminho_texto)

    # A janela normalmente já está em primeiro plano, mas reforçamos o foco.
    user32.ShowWindow(hwnd, 9)  # SW_RESTORE
    user32.BringWindowToTop(hwnd)
    user32.SetForegroundWindow(hwnd)
    time.sleep(0.25)
    if int(user32.GetForegroundWindow() or 0) != int(hwnd):
        raise RuntimeError(
            "A janela 'Abrir' foi localizada, mas não recebeu o foco. "
            "O caminho não foi enviado para evitar digitar na tela errada."
        )

    VK_CONTROL = 0x11
    VK_A = 0x41
    VK_V = 0x56
    VK_RETURN = 0x0D
    KEYEVENTF_KEYUP = 0x0002

    def tecla(vk, soltar=False):
        _verificar_cancelamento()
        user32.keybd_event(vk, 0, KEYEVENTF_KEYUP if soltar else 0, 0)

    # O campo Nome do diálogo já abre ativo conforme o fluxo observado.
    tecla(VK_CONTROL)
    tecla(VK_A)
    tecla(VK_A, True)
    tecla(VK_CONTROL, True)
    time.sleep(0.12)
    tecla(VK_CONTROL)
    tecla(VK_V)
    tecla(VK_V, True)
    tecla(VK_CONTROL, True)
    time.sleep(0.25)
    tecla(VK_RETURN)
    tecla(VK_RETURN, True)

    _log_zps0001(
        f"CAMINHO LOCAL COLADO NA JANELA ABRIR E ENTER PRESSIONADO: {caminho_texto}"
    )

    limite = time.monotonic() + 20
    while time.monotonic() < limite:
        _verificar_cancelamento()
        if not user32.IsWindow(hwnd) or not user32.IsWindowVisible(hwnd):
            _log_zps0001("JANELA ABRIR FECHADA APÓS ENTER; RETORNOU AO SAP.")
            return
        time.sleep(0.15)
    raise TimeoutError(
        "O ENTER FOI ENVIADO, MAS A JANELA 'ABRIR' CONTINUOU NA TELA. "
        "O caminho pode não ter sido aceito pelo Explorer."
    )


def _selecionar_arquivo_pelo_explorer_zps0001(page, frame, caminho: Path) -> str:
    """Executa o fluxo visual do SAP/Windows, digitando no Explorer aberto."""
    _verificar_cancelamento()
    arquivo = caminho.resolve()
    if not arquivo.is_file():
        raise FileNotFoundError(f"ARQUIVO LOCAL NÃO ENCONTRADO: {arquivo}")

    _log_zps0001("PREPARANDO O SELETOR DE ARQUIVO DO SAP (F4).")
    _clicar_campo_caminho_zps0001(frame)
    _clicar_seletor_arquivo_zps0001(frame, timeout=120)
    _log_zps0001(
        "BOTÃO ls-inputfieldhelpbutton ACIONADO; AGUARDANDO CONFIRMAÇÃO "
        "'UPLOAD DE ARQUIVO'."
    )

    if not _clicar_ok_upload_zps0001(page, timeout=15):
        raise TimeoutError(
            "A CONFIRMAÇÃO 'UPLOAD DE ARQUIVO' NÃO FOI LOCALIZADA. "
            "A JANELA DO EXPLORER NÃO FOI ACIONADA."
        )

    _log_zps0001("OK DA CONFIRMAÇÃO SAP ACIONADO; AGUARDANDO JANELA ABRIR DO WINDOWS.")
    hwnd_dialogo = _encontrar_janela_abrir_zps0001(timeout=35)
    _colar_caminho_e_confirmar_dialogo_zps0001(hwnd_dialogo, arquivo)

    caminho_virtual = _aguardar_caminho_virtual_zps0001(
        frame, arquivo.name, timeout=45
    )
    _log_zps0001(
        "ARQUIVO ACEITO PELO EXPLORER; CAMINHO VIRTUAL GERADO PELO SAP: "
        f"{caminho_virtual}"
    )
    return caminho_virtual

def executar_zps0001(caminho_arquivo=None):
    """
    Abre ZPS0001 na sessão Edge persistente e aciona Carregar Arquivo.

    A planilha precisa estar salva antes desta função ser chamada. A aba SAP
    fica visível ao usuário para que a mensagem de retorno do SAP possa ser vista.
    """
    _verificar_cancelamento()
    from modulos.playwright_edge import executar_no_edge, focar_aba_automacao

    caminho = Path(caminho_arquivo) if caminho_arquivo else ARQUIVO_PADRAO
    caminho = caminho.resolve()
    if not caminho.is_file():
        raise FileNotFoundError(f"ARQUIVO AJUSTES.XLSX NÃO ENCONTRADO: {caminho}")

    def executar_no_contexto(browser, context):
        _verificar_cancelamento()
        page = context.new_page()
        page.set_default_timeout(8000)
        focar_aba_automacao(page)
        _log_zps0001(f"INICIANDO ZPS0001 NO EDGE PERSISTENTE. URL={URL_ZPS0001}")

        try:
            try:
                resposta = page.goto(
                    URL_ZPS0001,
                    wait_until="commit",
                    timeout=45000,
                )
                focar_aba_automacao(page)
                _log_zps0001(
                    f"NAVEGAÇÃO INICIAL ZPS0001. "
                    f"HTTP={getattr(resposta, 'status', None)}; URL={page.url}"
                )
            except Exception as erro:
                # SAML pode interromper a navegação inicial; a rotina continua aguardando.
                focar_aba_automacao(page)
                _log_zps0001(
                    f"NAVEGAÇÃO INICIAL RETORNOU {type(erro).__name__}: {erro}; "
                    "AGUARDANDO SSO/FIORI."
                )

            frame = _localizar_tela_zps0001(page, timeout=150)

            _garantir_opcao_importacao_zps0001(frame)

            _log_zps0001(
                "INICIANDO FLUXO VISUAL: OK SAP, COLAR CAMINHO NA JANELA ABRIR "
                "DO WINDOWS E CONFIRMAR COM ENTER."
            )
            caminho_informado = _selecionar_arquivo_pelo_explorer_zps0001(
                page, frame, caminho
            )

            _log_zps0001(
                f"CAMPO P_DIR PREENCHIDO PELO PRÓPRIO SAP: {caminho_informado}"
            )
            _log_zps0001("ACIONANDO O BOTÃO CARREGAR ARQUIVO.")
            _clicar_controle_zps0001(
                frame, ID_CARREGAR_ZPS0001, "CARREGAR ARQUIVO"
            )
            page.wait_for_timeout(900)
            _log_zps0001(
                "COMANDO CARREGAR ARQUIVO ACIONADO. "
                "A ABA ZPS0001 FOI MANTIDA ABERTA PARA CONFERIR A RESPOSTA DO SAP."
            )
            return {
                "ok": True,
                "transacao": "ZPS0001",
                "arquivo": caminho_informado,
                "comando_acionado": True,
                "url": page.url,
            }
        except Exception:
            # Em caso de falha, a aba permanece aberta para inspeção/diagnóstico.
            _log_zps0001(
                "FALHA NA IMPORTAÇÃO ZPS0001. A ABA SAP PERMANECE ABERTA PARA CONFERÊNCIA."
            )
            raise

    _log_zps0001("CONECTANDO AO EDGE PERSISTENTE EXISTENTE.")
    resultado = executar_no_edge(executar_no_contexto, timeout=300)
    _log_zps0001("ETAPA ZPS0001 CONCLUÍDA: O COMANDO CARREGAR ARQUIVO FOI ACIONADO.")
    return resultado

def main():
    """Modo opcional de linha de comando: recebe JSON por arquivo ou stdin."""
    _verificar_cancelamento()
    if len(sys.argv) > 1:
        with open(sys.argv[1], "r", encoding="utf-8") as arquivo:
            entrada = json.load(arquivo)
    else:
        entrada = json.load(sys.stdin)
    resultado = atualizar_arquivo(entrada.get("linhas", []))
    print(json.dumps(resultado, ensure_ascii=False))


if __name__ == "__main__":
    main()
