# Automação ZPS0001 - Importação de ajustes.xls no SAP
# Executado como subprocess isolado via core.tasks
# Uso: python automation/zps0001.py --task-id <id> --arquivo <caminho>
from __future__ import annotations
import argparse
import re
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from core.config import get
from core.log import get_logger, setup_task_logging
from automation.playwright_base import (
    edge_context, pagina_automacao, construir_url_fiori, aguardar_fiori_e_transacao,
    clicar, preencher, aguardar_desaparecer, copiar_para_clipboard,
    emitir_progresso, emitir_resultado, _encontrar_controle,
)

log = get_logger(__name__)

# IDs da ZPS0001 (centralizados em config/sap.yaml)
ID_OPCAO = get("transactions.ZPS0001.ids.opcao", "M0:46:::2:2-buttonin")
ID_CAMINHO = get("transactions.ZPS0001.ids.caminho", "M0:46:::5:23")
ID_BOTAO_SELECIONAR = get(
    "transactions.ZPS0001.ids.botao_selecionar_arquivo", "ls-inputfieldhelpbutton"
)
ID_CARREGAR = get("transactions.ZPS0001.ids.carregar", "M0:46:::6:2")
ID_CONFIRMAR_CARGA = get("transactions.ZPS0001.ids.confirmar", "M1:46:::4:5")

IDS_BASE = (ID_OPCAO, ID_CAMINHO, ID_CARREGAR)  # OPCAO, CAMINHO, CARREGAR
IDS_CONTEXTO = (ID_OPCAO, ID_CAMINHO, ID_CARREGAR, ID_BOTAO_SELECIONAR)

ARQUIVO_PADRAO = get("transactions.ZPS0001.arquivo_padrao", "dados/ajustes.xls")


def _clicar_controle(page, element_id: str, descricao: str) -> None:
    """Clica no controle SAP, relocalizando-o caso o WebGUI reconstrua o DOM."""
    seletor = f'[id="{element_id}"]'
    ultimo_erro = None
    limite = time.monotonic() + 15
    while time.monotonic() < limite:
        try:
            for frame in reversed(list(page.frames)):
                try:
                    if frame.is_detached():
                        continue
                    locator = frame.locator(seletor).filter(visible=True)
                    if locator.count() == 1:
                        locator.click(timeout=2500)
                        return
                except Exception:
                    continue
            raise RuntimeError(f"Controle {descricao} não encontrado")
        except Exception as erro:
            ultimo_erro = erro
            try:
                for frame in reversed(list(page.frames)):
                    try:
                        if frame.is_detached():
                            continue
                        locator = frame.locator(seletor).filter(visible=True)
                        if locator.count() == 1:
                            locator.evaluate("el => el.click()")
                            return
                    except Exception:
                        continue
            except Exception as erro_fallback:
                ultimo_erro = erro_fallback
            time.sleep(0.12)
    raise RuntimeError(f"NÃO FOI POSSÍVEL CLICAR EM {descricao}: {ultimo_erro}")


def _garantir_opcao_importacao(page) -> None:
    """Mantém a opção de importação selecionada sem clicar novamente se já estiver marcada."""
    id_grupo = ID_OPCAO[:-len("-buttonin")] if ID_OPCAO.endswith("-buttonin") else ID_OPCAO
    for frame in reversed(list(page.frames)):
        try:
            if frame.is_detached():
                continue
            locator = frame.locator(f'[id="{id_grupo}"]')
            if locator.count() == 1:
                marcado = (locator.first.get_attribute("aria-checked") or "").strip().lower()
                if marcado == "true":
                    log.info("OPÇÃO DE IMPORTAÇÃO JÁ ESTAVA SELECIONADA; CLIQUE IGNORADO.")
                    return
        except Exception:
            pass
    log.info("SELECIONANDO A OPÇÃO DE IMPORTAÇÃO.")
    _clicar_controle(page, ID_OPCAO, "OPÇÃO DE IMPORTAÇÃO")


def _clicar_campo_caminho(page) -> None:
    """Clica no campo digitável P_DIR para liberar o seletor F4 do SAP."""
    seletor = f'[id="{ID_CAMINHO}"]'
    limite = time.monotonic() + 20
    while time.monotonic() < limite:
        for frame in reversed(list(page.frames)):
            try:
                if frame.is_detached():
                    continue
                locator = frame.locator(seletor)
                visiveis = [locator.nth(i) for i in range(locator.count()) if locator.nth(i).is_visible()]
                if len(visiveis) == 1:
                    campo = visiveis[0]
                    if not campo.is_enabled():
                        raise RuntimeError("CAMPO DIGITÁVEL P_DIR ESTÁ DESABILITADO.")
                    campo.click(timeout=2500)
                    log.info("CAMPO DIGITÁVEL P_DIR CLICADO PARA LIBERAR BOTÃO SELEÇÃO DE ARQUIVO.")
                    return
            except Exception:
                continue
        time.sleep(0.2)
    raise TimeoutError("NÃO FOI POSSÍVEL CLICAR NO CAMPO DIGITÁVEL P_DIR")


def _clicar_seletor_arquivo(page, timeout=120) -> None:
    """Aguarda persistentemente a liberação do seletor F4 e só então o aciona."""
    seletor = f'[id="{ID_BOTAO_SELECIONAR}"]'
    limite = time.monotonic() + timeout
    ultimo_estado = None
    proxima_refocagem = time.monotonic() + 3.0

    log.info("AGUARDANDO O BOTÃO SELEÇÃO DE ARQUIVO FICAR DISPONÍVEL APÓS O FOCO EM P_DIR.")

    while time.monotonic() < limite:
        agora = time.monotonic()
        if agora >= proxima_refocagem:
            try:
                campo = page.locator(f'[id="{ID_CAMINHO}"]')
                if campo.count() == 1 and campo.first.is_visible() and campo.first.is_enabled():
                    campo.first.click(timeout=1500)
                proxima_refocagem = agora + 3.0
            except Exception:
                pass

        for frame in reversed(list(page.frames)):
            try:
                if frame.is_detached():
                    continue
                locator = frame.locator(seletor)
                visiveis = []
                for indice in range(locator.count()):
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
                        botao.evaluate("el => el.click()")
                    log.info("BOTÃO SELEÇÃO DE ARQUIVO ACIONADO. CLASSES=%s", estado.get('classes', ''))
                    return

                estado_atual = f"visiveis={len(visiveis)}; elementos={locator.count()}"
                if estado_atual != ultimo_estado:
                    log.info("SELETOR DE ARQUIVO AINDA NÃO DISPONÍVEL: %s", estado_atual)
                    ultimo_estado = estado_atual
            except Exception:
                pass

        time.sleep(0.2)

    raise TimeoutError("O SAP NÃO LIBEROU O BOTÃO SELEÇÃO DE ARQUIVO.")


def _clicar_ok_upload(page, timeout=12) -> bool:
    """Clica no OK da confirmação SAP 'Upload de arquivo', quando exibida."""
    limite = time.monotonic() + timeout
    while time.monotonic() < limite:
        for frame in reversed(list(page.frames)):
            try:
                if frame.is_detached():
                    continue
                candidatos = (
                    frame.get_by_role("button", name="OK", exact=True),
                    frame.get_by_text("OK", exact=True),
                )
                for grupo in candidatos:
                    for indice in range(grupo.count()):
                        item = grupo.nth(indice)
                        try:
                            if not item.is_visible():
                                continue
                            texto = (item.inner_text(timeout=500) or "").strip()
                            aria = (item.get_attribute("aria-label") or "").strip()
                            if texto.casefold() not in ("ok", "") and aria.casefold() != "ok":
                                continue
                            item.click(timeout=2500)
                            log.info("CONFIRMAÇÃO SAP 'UPLOAD DE ARQUIVO': OK ACIONADO.")
                            return True
                        except Exception:
                            continue
            except Exception:
                pass
        time.sleep(0.15)
    log.info("CONFIRMAÇÃO 'UPLOAD DE ARQUIVO' NÃO APARECEU; AGUARDANDO JANELA NATIVA.")
    return False


def _aguardar_caminho_virtual(page, nome_arquivo: str, timeout=45) -> str:
    """Aguarda o SAP preencher P_DIR com o caminho virtual após a seleção local."""
    seletor = f'[id="{ID_CAMINHO}"]'
    limite = time.monotonic() + timeout
    while time.monotonic() < limite:
        for frame in reversed(list(page.frames)):
            try:
                if frame.is_detached():
                    continue
                campo = frame.locator(seletor)
                if campo.count() == 1 and campo.first.is_visible():
                    valor = (campo.first.input_value(timeout=1000) or "").strip()
                    if valor:
                        nome_no_sap = valor.replace("\\", "/").rsplit("/", 1)[-1]
                        if nome_no_sap.casefold() == nome_arquivo.casefold():
                            log.info("SAP GEROU CAMINHO VIRTUAL: %s", valor)
                            return valor
            except Exception:
                pass
        time.sleep(0.2)
    raise TimeoutError("O SAP NÃO PREENCHEU O CAMPO CAMINHO DO ARQUIVO COM O CAMINHO VIRTUAL.")


def _encontrar_janela_abrir(timeout=35) -> int:
    """Localiza a janela nativa do Windows cujo título é Abrir/Open."""
    if sys.platform != "win32":
        raise RuntimeError("Janela nativa só no Windows")
    import ctypes
    from ctypes import wintypes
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

    def listar_janelas():
        encontradas = []
        @callback_type
        def callback(hwnd, _lparam):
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
    while time.monotonic() < limite:
        for hwnd, titulo, classe in listar_janelas():
            titulo_norm = titulo.casefold()
            if classe == "#32770" and (
                titulo_norm in ("abrir", "open")
                or "abrir" in titulo_norm
                or "open" in titulo_norm
            ):
                log.info("JANELA NATIVA LOCALIZADA: título='%s', classe='%s', hwnd=%d", titulo, classe, hwnd)
                return hwnd
        time.sleep(0.15)
    raise TimeoutError("A JANELA NATIVA 'ABRIR' DO WINDOWS NÃO FOI DETECTADA.")


def _colar_caminho_e_confirmar(hwnd: int, caminho: Path) -> None:
    """Foca o diálogo Abrir, cola o caminho sem aspas e pressiona ENTER."""
    import ctypes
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

    caminho_texto = str(caminho.resolve())
    copiar_para_clipboard(caminho_texto)

    user32.ShowWindow(hwnd, 9)  # SW_RESTORE
    user32.BringWindowToTop(hwnd)
    user32.SetForegroundWindow(hwnd)
    time.sleep(0.25)
    if int(user32.GetForegroundWindow() or 0) != int(hwnd):
        raise RuntimeError("A janela 'Abrir' não recebeu o foco.")

    VK_CONTROL = 0x11
    VK_A = 0x41
    VK_V = 0x56
    VK_RETURN = 0x0D
    KEYEVENTF_KEYUP = 0x0002

    def tecla(vk, soltar=False):
        user32.keybd_event(vk, 0, KEYEVENTF_KEYUP if soltar else 0, 0)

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

    log.info("CAMINHO COLADO NA JANELA ABRIR E ENTER PRESSIONADO: %s", caminho_texto)

    limite = time.monotonic() + 20
    while time.monotonic() < limite:
        if not user32.IsWindow(hwnd) or not user32.IsWindowVisible(hwnd):
            log.info("JANELA ABRIR FECHADA APÓS ENTER.")
            return
        time.sleep(0.15)
    raise TimeoutError("A JANELA 'ABRIR' CONTINUOU NA TELA APÓS ENTER.")


_RE_JOB_CRIADO = re.compile(
    r"JOB\s+criado\s*:?\s*([A-Za-z0-9][A-Za-z0-9._-]*)", re.IGNORECASE
)


def _texto_frames(page) -> str:
    """Lê o texto visível dos frames para localizar mensagens de retorno do SAP."""
    textos = []
    for frame in reversed(list(page.frames)):
        try:
            if frame.is_detached():
                continue
            texto = frame.evaluate(
                "() => (document.body && document.body.innerText) ? document.body.innerText : ''"
            )
            if texto:
                textos.append(str(texto))
        except Exception:
            continue
    return "\n".join(textos)


def _jobs_criados(page) -> set[str]:
    """Extrai IDs de JOB já exibidos pelo SAP na tela."""
    return {
        match.group(1).rstrip(".,;:")
        for match in _RE_JOB_CRIADO.finditer(_texto_frames(page))
    }


def _aguardar_retorno_carga(page, jobs_antes: set[str], timeout: float = 25.0) -> str:
    """Aguarda o SAP retornar 'JOB criado: ...' depois da confirmação da carga."""
    limite = time.monotonic() + timeout
    ultimo_log = 0.0
    while time.monotonic() < limite:
        if page.is_closed():
            raise RuntimeError("A ABA SAP FOI FECHADA DURANTE A CONFIRMAÇÃO DA CARGA.")
        try:
            novos = sorted(_jobs_criados(page) - jobs_antes)
            if novos:
                job = novos[-1]
                log.info("SAP RETORNOU APÓS CONFIRMAR A CARGA. JOB CRIADO: %s", job)
                return job
        except Exception as exc:
            log.debug("Falha ao ler retorno da carga: %s", exc)
        agora = time.monotonic()
        if agora - ultimo_log >= 5.0:
            ultimo_log = agora
            log.info("AGUARDANDO RETORNO DO SAP APÓS CONFIRMAR A CARGA...")
        time.sleep(0.2)
    log.warning(
        "CARGA CONFIRMADA, MAS A MENSAGEM 'JOB CRIADO' NÃO FOI IDENTIFICADA EM %.0fs.",
        timeout,
    )
    return ""


def _confirmar_carga(page, timeout: float = 60.0) -> str:
    """Aguarda a pergunta de confirmação após Carregar Arquivo e clica em Confirmar."""
    try:
        _, botao = _encontrar_controle(page, ID_CONFIRMAR_CARGA, timeout=timeout, visible=True)
    except Exception as exc:
        raise TimeoutError(
            "A TELA DE CONFIRMAÇÃO DA CARGA (BOTÃO CONFIRMAR) NÃO APARECEU APÓS "
            f"'CARREGAR ARQUIVO'. Detalhe: {exc}"
        ) from exc

    try:
        texto = (botao.inner_text(timeout=1000) or "").strip()
        titulo = (botao.get_attribute("title") or "").strip()
    except Exception:
        texto = titulo = ""
    rotulo = f"{texto} {titulo}".strip()
    if rotulo and "confirmar" not in rotulo.casefold():
        raise RuntimeError(
            f"O CONTROLE {ID_CONFIRMAR_CARGA} NÃO É O BOTÃO CONFIRMAR (RÓTULO={rotulo!r})."
        )

    jobs_antes = _jobs_criados(page)
    log.info(
        "TELA DE CONFIRMAÇÃO DA CARGA LOCALIZADA; ACIONANDO CONFIRMAR. RÓTULO=%r",
        texto or titulo,
    )
    try:
        botao.click(timeout=3000)
    except Exception as erro:
        log.warning("Clique direto em Confirmar falhou (%s); tentando clique via DOM.", erro)
        _, botao_novo = _encontrar_controle(page, ID_CONFIRMAR_CARGA, timeout=3.0, visible=True)
        botao_novo.evaluate("el => el.click()")

    try:
        aguardar_desaparecer(page, ID_CONFIRMAR_CARGA, timeout=30.0)
    except TimeoutError as erro:
        raise TimeoutError(
            "O BOTÃO CONFIRMAR CONTINUOU VISÍVEL APÓS O CLIQUE; A CARGA NÃO FOI CONFIRMADA."
        ) from erro
    log.info("CONFIRMAR ACIONADO; POPUP DE CONFIRMAÇÃO FECHADO.")

    return _aguardar_retorno_carga(page, jobs_antes, timeout=25.0)


def main(task_id: str, arquivo: str) -> dict:
    setup_task_logging(task_id, "zps0001.log")
    emitir_progresso(5, "Iniciando importação ZPS0001...")

    caminho = Path(arquivo).resolve()
    if not caminho.is_file():
        raise FileNotFoundError(f"ARQUIVO NÃO ENCONTRADO: {caminho}")

    log.info("Arquivo a importar: %s", caminho)

    url = construir_url_fiori("ZPS0001")
    log.info("URL: %s", url)

    with edge_context() as context, pagina_automacao(context, url, timeout=20) as page:
        page.set_default_timeout(8000)

        emitir_progresso(20, "Aguardando tela ZPS0001...")
        frame = aguardar_fiori_e_transacao(page, "ZPS0001", IDS_BASE, IDS_CONTEXTO, timeout=160)
        emitir_progresso(35, "Tela ZPS0001 carregada.")

        _garantir_opcao_importacao(page)

        emitir_progresso(40, "Iniciando seleção de arquivo...")
        _clicar_campo_caminho(page)
        _clicar_seletor_arquivo(page, timeout=120)

        emitir_progresso(50, "Aguardando confirmação de upload...")
        if not _clicar_ok_upload(page, timeout=15):
            raise TimeoutError("Confirmação 'Upload de arquivo' não apareceu.")

        emitir_progresso(60, "Aguardando janela Abrir do Windows...")
        hwnd = _encontrar_janela_abrir(timeout=35)

        emitir_progresso(70, "Colando caminho do arquivo...")
        _colar_caminho_e_confirmar(hwnd, caminho)

        emitir_progresso(80, "Aguardando caminho virtual no SAP...")
        caminho_virtual = _aguardar_caminho_virtual(page, caminho.name, timeout=45)
        log.info("CAMINHO VIRTUAL GERADO: %s", caminho_virtual)

        emitir_progresso(90, "Acionando Carregar Arquivo...")
        _clicar_controle(page, ID_CARREGAR, "CARREGAR ARQUIVO")
        log.info("COMANDO 'CARREGAR ARQUIVO' ACIONADO; AGUARDANDO CONFIRMAÇÃO DA CARGA.")

        emitir_progresso(95, "Confirmando a carga no SAP...")
        job = _confirmar_carga(page, timeout=60.0)

        emitir_progresso(100, "Carga confirmada no SAP.")
        if job:
            log.info("ZPS0001 finalizado. Carga confirmada e JOB criado: %s", job)
        else:
            log.info("ZPS0001 finalizado. Carga confirmada (JOB não informado na tela).")

        return {
            "ok": True,
            "transacao": "ZPS0001",
            "arquivo": caminho_virtual,
            "comando_acionado": True,
            "confirmacao_acionada": True,
            "job": job or None,
            "url": page.url,
        }


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--task-id", required=True)
    parser.add_argument("--arquivo", required=True)
    args = parser.parse_args()

    try:
        resultado = main(args.task_id, args.arquivo)
        emitir_resultado(resultado)
        sys.exit(0)
    except Exception as e:
        log.exception("Erro na automação ZPS0001")
        emitir_resultado({"ok": False, "erro": f"{type(e).__name__}: {e}"})
        sys.exit(1)