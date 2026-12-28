# Base compartilhada para automações Playwright
# Gerencia Edge persistente único (C:\EDGE), navegação Fiori, frame detection, clipboard
from __future__ import annotations
import json
import os
import time
import ctypes
from ctypes import wintypes
from pathlib import Path
from typing import Any, Callable, Optional
from contextlib import contextmanager

from playwright.sync_api import sync_playwright, Browser, BrowserContext, Page, Frame, Error as PlaywrightError, TimeoutError as PlaywrightTimeoutError

from core.config import EDGE_PROFILE, get
from core.log import get_logger, request_id_var

log = get_logger(__name__)

# ─── Configuração do Edge ──────────────────────────────────────────────
PERFIL_EDGE = EDGE_PROFILE
DEVTOOLS_FILE = PERFIL_EDGE / "DevToolsActivePort"

# Timeouts globais (podem ser sobrescritos por transação)
DEFAULT_NAV_TIMEOUT = 60_000
DEFAULT_ACTION_TIMEOUT = 15_000
DEFAULT_FRAME_TIMEOUT = 150_000


# ─── Utilitários Windows/Clipboard ─────────────────────────────────────
def copiar_para_clipboard(texto: str) -> None:
    """Copia texto Unicode para clipboard do Windows (via ctypes)."""
    if os.name != "nt":
        raise RuntimeError("Clipboard Windows apenas em nt")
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

    aberto = False
    limite = time.monotonic() + 3
    while time.monotonic() < limite:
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
        memoria = None  # Windows assume ownership
    finally:
        user32.CloseClipboard()
        if memoria:
            kernel32.GlobalFree(memoria)


# ─── Seletor por ID SAP (evita escape CSS) ─────────────────────────────
def _id_selector(element_id: str) -> str:
    return "[id=" + json.dumps(element_id, ensure_ascii=False) + "]"


# ─── Frame detection ───────────────────────────────────────────────────
def _frames_ordenados(page: Page) -> list[Frame]:
    """Frames do mais interno para o mais externo (WebGUI primeiro)."""
    try:
        return [f for f in reversed(page.frames) if not f.is_detached()]
    except Exception:
        return []


def _pontuar_frame(frame: Frame, ids_base: tuple[str, ...], ids_contexto: tuple[str, ...]) -> Optional[tuple]:
    """Pontua frame pela presença/visibilidade de IDs esperados."""
    try:
        base_presentes = base_visiveis = 0
        for eid in ids_base:
            loc = frame.locator(_id_selector(eid))
            if loc.count():
                base_presentes += 1
                try:
                    if loc.filter(visible=True).count():
                        base_visiveis += 1
                except Exception:
                    pass
        if base_presentes == 0:
            return None

        ctx_presentes = ctx_visiveis = 0
        for eid in ids_contexto:
            loc = frame.locator(_id_selector(eid))
            if loc.count():
                ctx_presentes += 1
                try:
                    if loc.filter(visible=True).count():
                        ctx_visiveis += 1
                except Exception:
                    pass

        # Profundidade (iframe mais interno = maior prioridade)
        profundidade = 0
        atual = frame
        while atual.parent_frame:
            profundidade += 1
            atual = atual.parent_frame

        score = (
            base_presentes * 100 + base_visiveis * 150 +
            ctx_presentes * 10 + ctx_visiveis * 20 +
            profundidade * 2
        )
        nome = (frame.name or "").lower()
        url = (frame.url or "").lower()
        if "application-shell-startgui-iframe" in nome:
            score += 10000
        if "/sap/bc/gui/sap/its/webgui" in url:
            score += 8000
        if "webgui" in nome:
            score += 1000
        return (score, base_presentes, base_visiveis)
    except Exception:
        return None


def localizar_frame_sap(page: Page, ids_base: tuple[str, ...], ids_contexto: tuple[str, ...]) -> Optional[Frame]:
    """Encontra o frame WebGUI da transação SAP atual."""
    candidatos = []
    for ordem, frame in enumerate(_frames_ordenados(page)):
        pont = _pontuar_frame(frame, ids_base, ids_contexto)
        if pont:
            score, pres, vis = pont
            candidatos.append((score, -ordem, frame, pres, vis))
    if not candidatos:
        return None
    candidatos.sort(key=lambda x: (x[0], x[1]), reverse=True)
    return candidatos[0][2]


# ─── Controles: localizar, clicar, preencher ───────────────────────────
def _encontrar_controle(page: Page, element_id: str, timeout: float = 15.0, visible: bool = True) -> tuple[Frame, Any]:
    """Relocaliza controle pelo ID em qualquer frame atual (sem cache de handles)."""
    selector = _id_selector(element_id)
    deadline = time.monotonic() + timeout
    last_error = None
    while time.monotonic() < deadline:
        if page.is_closed():
            raise RuntimeError("A aba SAP foi fechada durante a automação.")
        for frame in _frames_ordenados(page):
            try:
                candidates = frame.locator(selector)
                count = candidates.count()
                for index in range(count):
                    locator = candidates.nth(index)
                    try:
                        if visible and not locator.is_visible(timeout=250):
                            continue
                        return frame, locator
                    except PlaywrightError as exc:
                        last_error = exc
                        continue
            except PlaywrightError as exc:
                last_error = exc
                continue
        page.wait_for_timeout(100)
    detail = f" ({type(last_error).__name__}: {last_error})" if last_error else ""
    raise RuntimeError(f"CONTROLE SAP NÃO LOCALIZADO: {element_id}{detail}")


def clicar(page: Page, element_id: str, timeout: float = 15.0) -> None:
    deadline = time.monotonic() + timeout
    last_error = None
    while time.monotonic() < deadline:
        try:
            _, locator = _encontrar_controle(page, element_id, timeout=min(1.0, max(0.2, deadline - time.monotonic())))
            locator.click(timeout=2500)
            return
        except Exception as exc:
            last_error = exc
            try:
                _, fresh = _encontrar_controle(page, element_id, timeout=0.6)
                fresh.evaluate("el => el.click()")
                return
            except Exception as fallback_error:
                last_error = fallback_error
                page.wait_for_timeout(120)
    raise RuntimeError(f"NÃO FOI POSSÍVEL CLICAR EM {element_id}: {last_error}")


def preencher(page: Page, element_id: str, value: str, timeout: float = 15.0) -> None:
    expected = str(value)
    deadline = time.monotonic() + timeout
    last_error = None
    while time.monotonic() < deadline:
        try:
            _, field = _encontrar_controle(page, element_id, timeout=min(2.0, max(0.2, deadline - time.monotonic())))
            field.fill(expected, timeout=2500)
            # SAP pode recriar o input após fill - relocaliza e valida
            try:
                _, current = _encontrar_controle(page, element_id, timeout=0.8)
                current_value = current.input_value(timeout=1200).strip()
                if current_value != expected:
                    current.fill(expected, timeout=1500)
                    _, current = _encontrar_controle(page, element_id, timeout=0.8)
                try:
                    current.press("Tab", timeout=1200)
                except PlaywrightError:
                    pass
            except PlaywrightError:
                pass

            _, verify = _encontrar_controle(page, element_id, timeout=1.5)
            actual = verify.input_value(timeout=1200).strip()
            if actual == expected:
                return
            last_error = RuntimeError(f"valor atual={actual!r}; esperado={expected!r}")
        except Exception as exc:
            last_error = exc
        page.wait_for_timeout(120)
    raise RuntimeError(f"NÃO FOI POSSÍVEL PREENCHER {element_id}: {last_error}")


def aguardar_desaparecer(page: Page, element_id: str, timeout: float = 10.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        visible = False
        for frame in _frames_ordenados(page):
            try:
                loc = frame.locator(_id_selector(element_id))
                if any(loc.nth(i).is_visible() for i in range(min(loc.count(), 4))):
                    visible = True
                    break
            except PlaywrightError:
                pass
        if not visible:
            return
        page.wait_for_timeout(120)
    raise TimeoutError(f"O CONTROLE {element_id} CONTINUOU VISÍVEL APÓS A CONFIRMAÇÃO.")


# ─── Navegação Fiori / Deep-link ───────────────────────────────────────
def construir_url_fiori(tcode: str) -> str:
    base = get("fiori.base_url")
    prefix = get("fiori.shell_prefix")
    return f"{base}#{prefix}{tcode}"


def aguardar_fiori_e_transacao(
    page: Page,
    tcode: str,
    ids_base: tuple[str, ...],
    ids_contexto: tuple[str, ...],
    timeout: float = 150.0
) -> Frame:
    """
    Aguarda SSO, Fiori Shell pronto e frame da transação.
    Reaplica deep-link se Fiori voltar para Home.
    """
    log.info("Aguardando Fiori/%s...", tcode)
    inicio = time.monotonic()
    hash_alvo = f"#{get('fiori.shell_prefix')}{tcode}"
    login_focado = False
    fiori_shell_desde = None
    refresh_feito = False
    ultima_url = None
    ultimo_diag = 0.0

    while time.monotonic() - inicio < timeout:
        if page.is_closed():
            raise RuntimeError("A aba foi fechada durante a autenticação.")

        url_atual = page.url or ""
        url_lower = url_atual.lower()

        # Diagnóstico periódico: mostra no log se a aba ficou em about:blank,
        # em SSO ou aguardando frames do Fiori/WebGUI.
        agora = time.monotonic()
        if agora - inicio >= 5.0 and agora - ultimo_diag >= 5.0:
            ultimo_diag = agora
            try:
                frames_info = [
                    f"{(f.name or '(sem nome)')[:40]}={(f.url or 'about:blank')[:110]}"
                    for f in page.frames[:10]
                ]
            except Exception as exc:
                frames_info = [f"indisponível: {str(exc)[:80]}"]
            log.info(
                "AGUARDANDO %s | %.0fs | URL=%s | FRAMES=%s",
                tcode, agora - inicio, url_atual[:200] or "(vazia)", frames_info,
            )
            if url_atual.strip() in ("", "about:blank") and agora - inicio >= 15.0:
                log.warning(
                    "A aba de automação continua em about:blank após %.0fs. "
                    "O Edge pode estar ocupado ou a navegação não iniciou.",
                    agora - inicio,
                )

        # SSO Microsoft/SAML - mantém aba visível para usuário selecionar conta
        if not login_focado and ("login.microsoftonline.com" in url_lower or "/saml2" in url_lower):
            focar_aba(page)
            log.info("ABA ATIVADA PARA AUTENTICAÇÃO MICROSOFT")
            login_focado = True

        # Tenta localizar frame da transação
        frame = localizar_frame_sap(page, ids_base, ids_contexto)
        if frame:
            log.info("Controles da %s localizados no frame: %s", tcode, frame.name or "(sem nome)")
            return frame

        # No Fiori Launchpad
        if "/sap/bc/ui2/flp" in url_lower:
            if url_atual != ultima_url:
                log.info("Aguardando %s. URL=%s", tcode, url_atual[:200])
                ultima_url = url_atual

            if login_focado:
                log.info("SSO CONCLUÍDO; FIORI RETOMADO.")
                login_focado = False

            try:
                estado = page.evaluate("""() => ({
                    shellPronto: !!(window.sap && window.sap.ushell && window.sap.ushell.Container),
                    hash: window.location.hash || ''
                })""")
                shell_pronto = bool(estado.get("shellPronto"))
                hash_atual = str(estado.get("hash") or "")

                if hash_alvo.lower() not in hash_atual.lower():
                    page.evaluate("(rota) => { window.location.hash = '#' + rota; }", get('fiori.shell_prefix') + tcode)
                    log.info("DEEP-LINK %s REAPLICADO AO HASH DO FIORI.", tcode)
                    fiori_shell_desde = None
                    page.wait_for_timeout(100)
                    continue

                if shell_pronto and hash_alvo.lower() == hash_atual.lower():
                    if fiori_shell_desde is None:
                        fiori_shell_desde = time.monotonic()
                        log.info("SHELL FIORI PRONTO COM DEEP-LINK %s. Aguardando WebGUI...", tcode)
                    elif not refresh_feito and (time.monotonic() - fiori_shell_desde >= 0.65):
                        refresh_feito = True
                        log.info("FIORI NA PÁGINA INICIAL. REAPLICANDO DEEP-LINK %s DUAS VEZES.", tcode)
                        for tentativa in (1, 2):
                            frame_check = localizar_frame_sap(page, ids_base, ids_contexto)
                            if frame_check:
                                log.info("%s ABRIU ANTES DA TENTATIVA %d.", tcode, tentativa)
                                return frame_check
                            try:
                                resp = page.goto(construir_url_fiori(tcode), wait_until="commit", timeout=15000)
                                log.info("TENTATIVA FIORI %s %d/2: HTTP=%s URL=%s", tcode, tentativa, getattr(resp, 'status', None), page.url)
                            except Exception as exc:
                                log.warning("TENTATIVA FIORI %s %d/2: %s", tcode, tentativa, exc)
                            page.wait_for_timeout(180)
                            frame_check = localizar_frame_sap(page, ids_base, ids_contexto)
                            if frame_check:
                                log.info("CONTROLES LOCALIZADOS APÓS TENTATIVA %d.", tentativa)
                                return frame_check
                else:
                    fiori_shell_desde = None
            except Exception as exc:
                fiori_shell_desde = None
                log.warning("Erro ao verificar shell/hash: %s", exc)

        page.wait_for_timeout(150)

    # Timeout - salva diagnóstico
    _salvar_diagnostico_frames(page, tcode, "TIMEOUT")
    raise TimeoutError(f"A transação {tcode} não abriu no Fiori dentro de {timeout}s. URL: {page.url}")


def focar_aba(page: Page) -> bool:
    """Traz aba para frente e foca (para login interativo)."""
    try:
        if page.is_closed():
            return False
        page.bring_to_front()
        page.evaluate("""() => { try { window.focus(); } catch (_) {} }""")
        return True
    except Exception:
        return False


# ─── Abertura e ciclo de vida da aba de automação ──────────────────────
def abrir_pagina_automacao(context: BrowserContext, url: str, timeout: float = 15.0) -> Page:
    """Abre uma aba nova e inicia a navegação para `url`.

    O Edge dedicado precisa ter sido ativado pela conexão proprietária do
    servidor (core.tasks chama acordar_edge_para_automacao antes de iniciar o
    subprocesso); sem isso uma aba criada por outro cliente CDP pode ficar
    presa em about:blank. Aqui criamos a aba pelo próprio Playwright e, se a
    primeira navegação não confirmar o commit, reativamos a aba e tentamos
    novamente uma vez.
    """
    page = context.new_page()
    try:
        page.set_default_timeout(DEFAULT_ACTION_TIMEOUT)
    except Exception:
        pass
    time.sleep(0.15)
    focar_aba(page)
    log.info("Aba criada pelo Playwright; navegando para %s", url)
    limite_nav = max(15000, int(timeout * 1000))
    ultimo_erro: Exception | None = None
    for tentativa in (1, 2):
        if page.is_closed():
            raise RuntimeError("A aba de automação foi fechada antes de iniciar a navegação.")
        try:
            resp = page.goto(url, wait_until="commit", timeout=limite_nav)
            log.info(
                "Navegação iniciada (tentativa %d). HTTP=%s URL=%s",
                tentativa, getattr(resp, "status", None), page.url,
            )
            return page
        except Exception as exc:
            ultimo_erro = exc
            log.warning(
                "Navegação inicial (tentativa %d) não confirmou commit: %s. URL atual=%s",
                tentativa, exc, page.url,
            )
            if page.is_closed():
                break
            if tentativa == 1:
                focar_aba(page)
                time.sleep(0.4)
    if page.is_closed():
        raise RuntimeError("A aba de automação foi fechada antes de iniciar a navegação.") from ultimo_erro
    # Mantém o comportamento anterior: registra a falha e deixa o
    # aguardar_fiori_e_transacao acompanhar o carregamento/retentativas.
    return page


@contextmanager
def pagina_automacao(context: BrowserContext, url: str, timeout: float = 15.0):
    """Abre a aba de automação e garante o fechamento ao final da task."""
    page = abrir_pagina_automacao(context, url, timeout=timeout)
    try:
        yield page
    finally:
        try:
            if not page.is_closed():
                page.close()
                log.info("Aba de automação fechada ao final da task.")
        except Exception as exc:
            log.debug("Não foi possível fechar a aba de automação: %s", exc)


# ─── Download / Exportação ─────────────────────────────────────────────
def _downloads_dir() -> Path:
    """Resolve pasta Downloads real do Windows."""
    candidates = []
    if os.name == "nt":
        try:
            import winreg
            known_id = "{374DE290-123F-4565-9164-39C4925E467B}"
            with winreg.OpenKey(
                winreg.HKEY_CURRENT_USER,
                r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders",
            ) as key:
                value, _ = winreg.QueryValueEx(key, known_id)
                candidates.append(Path(os.path.expandvars(value)))
        except Exception:
            pass
    user = os.environ.get("USERPROFILE") or str(Path.home())
    candidates.extend([Path(user) / "Downloads", Path(user) / "OneDrive" / "Downloads"])
    for folder in candidates:
        try:
            if folder.exists() and folder.is_dir():
                return folder.resolve()
        except OSError:
            continue
    fallback = Path(user) / "Downloads"
    fallback.mkdir(parents=True, exist_ok=True)
    return fallback


def _snapshot_downloads(folder: Path) -> dict:
    snap = {}
    for item in folder.glob("*.xlsx"):
        try:
            st = item.stat()
            snap[str(item.resolve()).casefold()] = (st.st_mtime_ns, st.st_size)
        except OSError:
            pass
    return snap


def _wait_new_xlsx(folder: Path, snapshot: dict, start: float, timeout: float = 30.0) -> Optional[Path]:
    deadline = time.monotonic() + timeout
    previous = None
    stable = 0
    while time.monotonic() < deadline:
        candidates = []
        for item in folder.glob("*.xlsx"):
            try:
                st = item.stat()
                key = str(item.resolve()).casefold()
                if snapshot.get(key) == (st.st_mtime_ns, st.st_size) or st.st_mtime < start - 2 or st.st_size <= 0:
                    continue
                candidates.append((st.st_mtime_ns, item, st.st_size))
            except OSError:
                continue
        if candidates:
            _, chosen, size = max(candidates, key=lambda r: r[0])
            signature = (str(chosen), size)
            if signature == previous:
                stable += 1
            else:
                previous, stable = signature, 0
            if stable >= 3:
                return chosen
        time.sleep(0.35)
    return None


def _ensure_xlsx(path: Path) -> None:
    from openpyxl import load_workbook
    try:
        wb = load_workbook(path, read_only=True, data_only=True)
        if not wb.worksheets:
            raise ValueError("A planilha não possui abas.")
        wb.close()
    except Exception as exc:
        raise RuntimeError(f"O arquivo exportado não é um XLSX válido: {path.name}: {exc}") from exc


def exportar_planilha(page: Page, target: Path, id_menu_exportar: str, id_nome_arquivo: str,
                      id_confirmar_exportacao: str, id_confirmar_sobrescrita: str,
                      nome_arquivo: str = "TEMP", timeout_download: float = 60.0) -> Path:
    """Fluxo genérico de exportação SAP -> TEMP.xlsx via Playwright download event."""
    folder = target.parent
    if target.exists():
        try:
            target.unlink()
        except OSError as exc:
            raise RuntimeError(f"Feche {target.name} antes de executar.") from exc

    snapshot = _snapshot_downloads(folder)
    started = time.time()

    log.info("Abrindo menu de exportação...")
    clicar(page, id_menu_exportar, 60)
    page.wait_for_timeout(250)

    log.info("Selecionando planilha eletrônica...")
    page.keyboard.press("Enter")

    log.info("Preenchendo nome do arquivo...")
    preencher(page, id_nome_arquivo, nome_arquivo, 20)

    log.info("Confirmando exportação e capturando download...")
    try:
        with page.expect_download(timeout=int(timeout_download * 1000)) as download_info:
            clicar(page, id_confirmar_exportacao, 20)
            try:
                clicar(page, id_confirmar_sobrescrita, 2)
                log.info("Confirmação de sobrescrita acionada.")
            except Exception:
                pass
        download = download_info.value
        download.save_as(str(target))
        log.info("Download capturado: %s -> %s", download.suggested_filename, target)
    except PlaywrightTimeoutError:
        log.warning("Evento de download não sinalizado; verificando pasta Downloads...")
        found = _wait_new_xlsx(folder, snapshot, started, timeout=25)
        if not found:
            raise RuntimeError("O SAP confirmou a exportação, mas nenhum download XLSX novo foi encontrado.")
        if found.resolve() != target.resolve():
            import shutil
            shutil.copy2(found, target)
        log.info("Arquivo XLSX localizado: %s -> %s", found.name, target.name)

    _ensure_xlsx(target)
    log.info("Validação XLSX concluída: %s aberto com sucesso.", target.name)
    return target


# ─── Diagnóstico de frames (para logs/debug) ───────────────────────────
def _salvar_diagnostico_frames(page: Page, tcode: str, motivo: str) -> None:
    from core.config import _RAIZ
    log_dir = _RAIZ / "log"
    log_dir.mkdir(parents=True, exist_ok=True)
    dados = {"motivo": motivo, "tcode": tcode, "url": page.url, "frames": []}
    for idx, frame in enumerate(page.frames):
        item = {"indice": idx, "nome": frame.name, "url": frame.url, "controles": {}}
        for element_id in (
            "M0:46:::1:34", "M0:46:::1:78", "M0:46:::2:34", "M0:46:::3:34",
            "M1:48::btn[8]", "M1:48::btn[16]", "M1:48::btn[24]",
            "M0:46:::2:78", "M0:50::btn[8]", "M0:55::btn[15]",
        ):
            try:
                loc = frame.locator(_id_selector(element_id))
                item["controles"][element_id] = {
                    "count": loc.count(),
                    "visible": any(loc.nth(i).is_visible() for i in range(min(loc.count(), 4))),
                }
            except Exception as exc:
                item["controles"][element_id] = {"error": str(exc)[:250]}
        dados["frames"].append(item)
    try:
        import json
        (log_dir / f"{tcode.lower()}_diagnostico.json").write_text(
            json.dumps(dados, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        log.info("Diagnóstico salvo: %s/%s_diagnostico.json", log_dir, tcode.lower())
    except Exception as exc:
        log.warning("Não foi possível salvar diagnóstico: %s", exc)


# ─── Context Manager para execução no Edge compartilhado ───────────────
def _ler_endpoint_cdp():
    """Lê (porta, http, ws) do DevToolsActivePort publicado pelo Edge."""
    try:
        linhas = DEVTOOLS_FILE.read_text(encoding="utf-8").splitlines()
        porta = int(linhas[0].strip())
        if not 1 <= porta <= 65535:
            return None
        caminho = linhas[1].strip() if len(linhas) > 1 else ""
        http_url = f"http://127.0.0.1:{porta}"
        ws_url = None
        if caminho.startswith(("ws://", "wss://")):
            ws_url = caminho
        elif caminho.startswith("/"):
            ws_url = f"ws://127.0.0.1:{porta}{caminho}"
        return porta, http_url, ws_url
    except Exception:
        return None


@contextmanager
def edge_context() -> BrowserContext:
    """
    Conecta ao Edge persistente já ativo em C:\\EDGE via CDP.
    Só inicia um novo Edge proprietário (e o fecha ao final) quando não há
    processo algum usando o perfil.

    with edge_context() as context:
        with pagina_automacao(context, url) as page:
            ...
    """
    with sync_playwright() as playwright:
        browser = None
        context = None
        conectado_terceiro = False

        # O arquivo pode aparecer com pequeno atraso logo após o Edge iniciar.
        endpoint = None
        limite_leitura = time.monotonic() + 1.5
        while True:
            endpoint = _ler_endpoint_cdp()
            if endpoint or time.monotonic() >= limite_leitura:
                break
            time.sleep(0.1)

        if endpoint:
            porta, http_url, ws_url = endpoint
            enderecos = [http_url] + ([ws_url] if ws_url else [])
            for endereco in enderecos:
                try:
                    browser = playwright.chromium.connect_over_cdp(endereco, timeout=3500)
                    context = browser.contexts[0] if browser.contexts else browser.new_context()
                    conectado_terceiro = True
                    log.info("Conectado ao Edge existente (CDP) em %s via %s", PERFIL_EDGE, endereco)
                    break
                except Exception as exc:
                    log.debug("Falha ao conectar CDP %s: %s", endereco, exc)

        if context is None:
            # Nunca apagar DevToolsActivePort nem tentar abrir outro Edge se o
            # perfil já tem um processo dono: isso quebraria a sessão existente.
            em_uso = False
            try:
                from automation.edge_service import _processo_edge_usa_perfil
                em_uso = _processo_edge_usa_perfil()
            except Exception:
                em_uso = False
            if em_uso:
                raise RuntimeError(
                    f"O Edge dedicado com o perfil {PERFIL_EDGE} já está aberto, mas não aceitou "
                    "conexão CDP. Feche somente a janela dedicada do Edge e execute o projeto "
                    "novamente; não apague a pasta C:\\EDGE."
                )

            # Sem processo usando o perfil: arquivos de bloqueio/endpoint são obsoletos.
            for lock_name in ("SingletonLock", "SingletonCookie", "SingletonSocket"):
                try:
                    (PERFIL_EDGE / lock_name).unlink(missing_ok=True)
                except Exception:
                    pass
            try:
                DEVTOOLS_FILE.unlink(missing_ok=True)
            except Exception:
                pass

            PERFIL_EDGE.mkdir(parents=True, exist_ok=True)
            log.info("Iniciando Edge dedicado em %s...", PERFIL_EDGE)

            context = playwright.chromium.launch_persistent_context(
                user_data_dir=str(PERFIL_EDGE),
                channel="msedge",
                chromium_sandbox=True,
                ignore_default_args=["--no-sandbox"],
                headless=False,
                no_viewport=True,
                accept_downloads=True,
                args=[
                    "--start-maximized", "--no-first-run", "--no-default-browser-check",
                    "--disable-background-timer-throttling",
                    "--disable-renderer-backgrounding",
                    "--disable-backgrounding-occluded-windows",
                    "--remote-debugging-port=0",
                ],
                timeout=12000,
            )
            browser = context.browser
            # Aguarda DevToolsActivePort
            for _ in range(60):
                if DEVTOOLS_FILE.exists():
                    break
                time.sleep(0.1)
            else:
                raise RuntimeError("Edge abriu mas não publicou DevToolsActivePort em 6s.")

            if not context.pages:
                context.new_page()
            log.info("Edge iniciado pelo projeto. Versão: %s", browser.version)

        try:
            yield context
        finally:
            # Fecha apenas se fomos donos (não conectado a terceiro)
            if context and not conectado_terceiro:
                try:
                    context.close()
                except Exception:
                    pass


# ─── Helpers para scripts de automação (subprocess) ────────────────────
def emitir_progresso(progresso: int, mensagem: str = "") -> None:
    """Chamar dentro do script de automação para atualizar UI via polling."""
    print(f"__TASK_PROGRESS__{json.dumps({'progresso': progresso, 'mensagem': mensagem}, ensure_ascii=False)}", flush=True)


def emitir_resultado(resultado: dict) -> None:
    """Chamar ao final do script para retornar resultado estruturado."""
    print(f"__TASK_RESULT__{json.dumps(resultado, ensure_ascii=False)}", flush=True)