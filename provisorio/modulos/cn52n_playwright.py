# -*- coding: utf-8 -*-
"""Fluxo CN52N nativo em Playwright, usando o Edge persistente do aplicativo."""
from __future__ import annotations
from modulos.gerenciador_processos import verificar as _verificar_cancelamento

import ctypes
import json
import os
import shutil
import time
from ctypes import wintypes
from pathlib import Path

from playwright.sync_api import Error as PlaywrightError, TimeoutError as PlaywrightTimeoutError

from .playwright_edge import focar_aba_automacao


URL_BASE = (
    "https://fiori-prds4.sap.equatorialenergia.com.br:44383"
    "/sap/bc/ui2/flp?sap-client=300&sap-language=PT"
)
ROTA_CN52N = "Shell-startGUI?sap-system=FIORI_MENU&sap-ui2-tcode=CN52N"
URL_CN52N = URL_BASE + "#" + ROTA_CN52N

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

BASE_DIR = Path(__file__).resolve().parent.parent
LOG_DIR = BASE_DIR / "log"
LOG_FILE = LOG_DIR / "cn52n.log"
WEB_LOG_FILE = LOG_DIR / "cn52n_web.log"


def _log(message: str) -> None:
    stamp = time.strftime("%H:%M:%S")
    line = f"{stamp} - {message}\n"
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    for path in (LOG_FILE, WEB_LOG_FILE):
        try:
            with path.open("a", encoding="utf-8", errors="replace") as stream:
                stream.write(line)
                stream.flush()
        except OSError:
            pass
    print(line, end="", flush=True)


def _id_selector(element_id: str) -> str:
    # ID SAP contém dois-pontos. Seletor por atributo evita escape CSS manual.
    _verificar_cancelamento()
    return "[id=" + json.dumps(element_id, ensure_ascii=False) + "]"


def _frames(page):
    """Retorna os frames atuais do Fiori, começando pelos mais internos."""
    _verificar_cancelamento()
    try:
        return [frame for frame in reversed(page.frames) if not frame.is_detached()]
    except Exception:
        return []


def _find_control(page, element_id: str, timeout: float = 15.0, visible: bool = True):
    """Relocaliza um controle pelo ID em qualquer frame atual, sem guardar handles antigos."""
    _verificar_cancelamento()
    selector = _id_selector(element_id)
    deadline = time.monotonic() + timeout
    last_error = None
    while time.monotonic() < deadline:
        _verificar_cancelamento()
        if page.is_closed():
            raise RuntimeError("A aba SAP foi fechada durante a automação.")
        for frame in _frames(page):
            _verificar_cancelamento()
            try:
                candidates = frame.locator(selector)
                count = candidates.count()
                for index in range(count):
                    _verificar_cancelamento()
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


def _click(page, element_id: str, timeout: float = 15.0) -> None:
    _verificar_cancelamento()
    deadline = time.monotonic() + timeout
    last_error = None
    while time.monotonic() < deadline:
        _verificar_cancelamento()
        try:
            _, locator = _find_control(page, element_id, timeout=min(1.0, max(0.2, deadline-time.monotonic())))
            locator.click(timeout=2500)
            return
        except Exception as exc:
            last_error = exc
            # O WebGUI pode reconstruir o input imediatamente após o evento.
            # Reconsulta pelo ID e tenta o click DOM somente como fallback.
            try:
                _, fresh = _find_control(page, element_id, timeout=0.6)
                fresh.evaluate("el => el.click()")
                return
            except Exception as fallback_error:
                last_error = fallback_error
                page.wait_for_timeout(120)
    raise RuntimeError(f"NÃO FOI POSSÍVEL CLICAR EM {element_id}: {last_error}")


def _fill(page, element_id: str, value: str, timeout: float = 15.0) -> None:
    _verificar_cancelamento()
    expected = str(value)
    deadline = time.monotonic() + timeout
    last_error = None
    while time.monotonic() < deadline:
        _verificar_cancelamento()
        try:
            _, field = _find_control(page, element_id, timeout=min(2.0, max(0.2, deadline-time.monotonic())))
            field.fill(expected, timeout=2500)
            # O SAP às vezes remove o elemento ao processar o input. Relocaliza
            # antes de enviar TAB e aceita a reconstrução quando o valor já foi aplicado.
            try:
                _, current = _find_control(page, element_id, timeout=0.8)
                current_value = current.input_value(timeout=1200).strip()
                if current_value != expected:
                    current.fill(expected, timeout=1500)
                    _, current = _find_control(page, element_id, timeout=0.8)
                try:
                    current.press("Tab", timeout=1200)
                except PlaywrightError:
                    # Se o SAP substituiu o input no TAB, a validação abaixo decide.
                    pass
            except PlaywrightError:
                pass

            _, verify = _find_control(page, element_id, timeout=1.5)
            actual = verify.input_value(timeout=1200).strip()
            if actual == expected:
                return
            last_error = RuntimeError(f"valor atual={actual!r}; esperado={expected!r}")
        except Exception as exc:
            last_error = exc
        page.wait_for_timeout(120)
    raise RuntimeError(f"NÃO FOI POSSÍVEL PREENCHER {element_id}: {last_error}")


def _screen_type(page, timeout: float = 120.0) -> str:
    _verificar_cancelamento()
    _log("AGUARDANDO CONTROLES DA CN52N EM TODOS OS FRAMES DO FIORI...")
    deadline = time.monotonic() + timeout
    ids = (ID_ELEMENTO_PEP, ID_CAMPO_PROJETO, ID_PERFIL_BANCO)
    login_focado = False
    fiori_shell_desde = None
    refresh_shell_realizado = False
    while time.monotonic() < deadline:
        _verificar_cancelamento()
        url_atual = (page.url or "").lower()
        if not login_focado and ("login.microsoftonline.com" in url_atual or "/saml2" in url_atual):
            estado_foco = focar_aba_automacao(page)
            _log(f"ABA CN52N ATIVADA PARA AUTENTICAÇÃO MICROSOFT: {estado_foco}")
            login_focado = True
        for element_id, screen in ((ids[0], "PRINCIPAL"), (ids[1], "PRINCIPAL"), (ids[2], "PERFIL")):
            _verificar_cancelamento()
            try:
                _find_control(page, element_id, timeout=0.15)
                _log(f"TELA CN52N ({screen}) LOCALIZADA. CONTROLE: {element_id}")
                return screen
            except Exception:
                pass

        # Algumas sessões SSO devolvem o Launchpad à Página inicial sem
        # processar o hash Shell-startGUI. Reaplicamos o deep-link exato e
        # repetimos a navegação duas vezes rapidamente, sem usar URL WebGUI.
        esta_no_fiori = "/sap/bc/ui2/flp" in url_atual
        if esta_no_fiori:
            try:
                hash_atual = str(page.evaluate("() => window.location.hash || ''") or "")
                if ROTA_CN52N.casefold() not in hash_atual.casefold():
                    page.evaluate("(rota) => { window.location.hash = '#' + rota; }", ROTA_CN52N)
                    _log("HASH CN52N AUSENTE APÓS O SSO; DEEP-LINK FIORI REAPLICADO.")
                    fiori_shell_desde = None
                    page.wait_for_timeout(100)
                    continue
            except Exception as exc:
                _log(f"NÃO FOI POSSÍVEL CONFERIR O HASH CN52N: {type(exc).__name__}: {exc}")

        if (esta_no_fiori and "sap-ui2-tcode=cn52n" in (page.url or "").lower()
                and not refresh_shell_realizado):
            if fiori_shell_desde is None:
                fiori_shell_desde = time.monotonic()
            shell_pronto = False
            try:
                shell_pronto = bool(page.evaluate(
                    "() => !!(window.sap && window.sap.ushell && window.sap.ushell.Container)"
                ))
            except Exception:
                shell_pronto = False
            webgui_presente = any(
                "/sap/bc/gui/sap/its/webgui" in (getattr(frame, "url", "") or "").lower()
                for frame in page.frames
            )
            if (shell_pronto and not webgui_presente
                    and time.monotonic() - fiori_shell_desde >= 0.65):
                refresh_shell_realizado = True
                _log(
                    "FIORI CN52N ESTÁ NA PÁGINA INICIAL. REAPLICANDO O DEEP-LINK "
                    "EXATO DUAS VEZES EM SEQUÊNCIA RÁPIDA."
                )
                for tentativa in (1, 2):
                    _verificar_cancelamento()
                    controles_encontrados = False
                    for element_id, screen in ((ID_ELEMENTO_PEP, "PRINCIPAL"), (ID_CAMPO_PROJETO, "PRINCIPAL"), (ID_PERFIL_BANCO, "PERFIL")):
                        _verificar_cancelamento()
                        try:
                            _find_control(page, element_id, timeout=0.15)
                            _log(f"CN52N ABRIU ANTES DA TENTATIVA {tentativa}; CONTROLE {element_id}.")
                            return screen
                        except Exception:
                            pass
                    try:
                        resposta_refresh = page.goto(
                            URL_CN52N, wait_until="commit", timeout=15000
                        )
                        _log(
                            f"TENTATIVA FIORI CN52N {tentativa}/2 CONCLUÍDA. "
                            f"HTTP={getattr(resposta_refresh, 'status', None)}; URL={page.url}"
                        )
                    except Exception as exc:
                        _log(
                            f"TENTATIVA FIORI CN52N {tentativa}/2 RETORNOU "
                            f"{type(exc).__name__}: {exc}; CONTINUANDO NA URL FIORI."
                        )
                    page.wait_for_timeout(180)
                    for element_id, screen in ((ID_ELEMENTO_PEP, "PRINCIPAL"), (ID_CAMPO_PROJETO, "PRINCIPAL"), (ID_PERFIL_BANCO, "PERFIL")):
                        _verificar_cancelamento()
                        try:
                            _find_control(page, element_id, timeout=0.15)
                            _log(f"CONTROLES CN52N LOCALIZADOS APÓS A TENTATIVA {tentativa}/2.")
                            return screen
                        except Exception:
                            pass
        else:
            fiori_shell_desde = None
        page.wait_for_timeout(150)
    details = _diagnostic(page)
    _write_diagnostic(details)
    raise TimeoutError(
        "A CN52N NÃO APRESENTOU OS CONTROLES INICIAIS NO TEMPO LIMITE. "
        "O diagnóstico dos frames foi salvo em log/cn52n_diagnostico.json. "
        f"URL ATUAL: {page.url}"
    )


def _diagnostic(page):
    _verificar_cancelamento()
    result = {"url": "", "frames": []}
    try:
        result["url"] = page.url
        for frame in page.frames:
            _verificar_cancelamento()
            row = {"name": frame.name, "url": frame.url, "controls": {}}
            for element_id in (
                ID_PERFIL_BANCO, ID_ELEMENTO_PEP, ID_CAMPO_PROJETO,
                ID_CAMPO_ORDEM, ID_CAMPO_MATERIAL, ID_CAMPO_VARIANTE,
                ID_EXECUTAR_CN52N,
            ):
                _verificar_cancelamento()
                try:
                    loc = frame.locator(_id_selector(element_id))
                    row["controls"][element_id] = {
                        "count": loc.count(),
                        "visible": any(loc.nth(i).is_visible() for i in range(min(loc.count(), 4))),
                    }
                except Exception as exc:
                    row["controls"][element_id] = {"error": str(exc)[:250]}
            result["frames"].append(row)
    except Exception as exc:
        result["error"] = str(exc)
    return result


def _write_diagnostic(data):
    _verificar_cancelamento()
    try:
        LOG_DIR.mkdir(parents=True, exist_ok=True)
        (LOG_DIR / "cn52n_diagnostico.json").write_text(
            json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8"
        )
    except Exception:
        pass


def _set_clipboard(text: str) -> None:
    _verificar_cancelamento()
    if os.name != "nt":
        raise RuntimeError("A importação de PEPs pelo clipboard exige Windows.")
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
    raw = (text + "\0").encode("utf-16-le")
    memory = kernel32.GlobalAlloc(GMEM_MOVEABLE, len(raw))
    if not memory:
        raise ctypes.WinError(ctypes.get_last_error())
    ptr = kernel32.GlobalLock(memory)
    if not ptr:
        kernel32.GlobalFree(memory)
        raise ctypes.WinError(ctypes.get_last_error())
    ctypes.memmove(ptr, raw, len(raw))
    kernel32.GlobalUnlock(memory)
    if not user32.OpenClipboard(None):
        kernel32.GlobalFree(memory)
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        if not user32.EmptyClipboard() or not user32.SetClipboardData(CF_UNICODETEXT, memory):
            raise ctypes.WinError(ctypes.get_last_error())
        memory = None
    finally:
        user32.CloseClipboard()
        if memory:
            kernel32.GlobalFree(memory)


def _wait_hidden(page, element_id: str, timeout: float = 10.0):
    _verificar_cancelamento()
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        _verificar_cancelamento()
        visible = False
        for frame in _frames(page):
            _verificar_cancelamento()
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


def _downloads_dir() -> Path:
    """Resolve a pasta Downloads real do Windows, inclusive quando redirecionada."""
    _verificar_cancelamento()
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
    candidates.extend((Path(user) / "Downloads", Path(user) / "OneDrive" / "Downloads"))
    for folder in candidates:
        _verificar_cancelamento()
        try:
            if folder.exists() and folder.is_dir():
                return folder.resolve()
        except OSError:
            continue
    fallback = Path(user) / "Downloads"
    fallback.mkdir(parents=True, exist_ok=True)
    return fallback


def _snapshot_downloads(folder: Path):
    _verificar_cancelamento()
    snap = {}
    for item in folder.glob("*.xlsx"):
        _verificar_cancelamento()
        try:
            st = item.stat()
            snap[str(item.resolve()).casefold()] = (st.st_mtime_ns, st.st_size)
        except OSError:
            pass
    return snap


def _wait_new_xlsx(folder: Path, snapshot, start: float, timeout: float = 20.0):
    _verificar_cancelamento()
    deadline = time.monotonic() + timeout
    previous = None
    stable = 0
    while time.monotonic() < deadline:
        _verificar_cancelamento()
        candidates = []
        for item in folder.glob("*.xlsx"):
            _verificar_cancelamento()
            try:
                st = item.stat()
                key = str(item.resolve()).casefold()
                if snapshot.get(key) == (st.st_mtime_ns, st.st_size) or st.st_mtime < start - 2 or st.st_size <= 0:
                    continue
                candidates.append((st.st_mtime_ns, item, st.st_size))
            except OSError:
                continue
        if candidates:
            _, chosen, size = max(candidates, key=lambda row: row[0])
            signature = (str(chosen), size)
            if signature == previous:
                stable += 1
            else:
                previous, stable = signature, 0
            if stable >= 3:
                return chosen
        time.sleep(0.35)
    return None


def _ensure_xlsx(path: Path):
    _verificar_cancelamento()
    import openpyxl
    try:
        workbook = openpyxl.load_workbook(path, read_only=True, data_only=True)
        if not workbook.worksheets:
            raise ValueError("A planilha não possui abas.")
        workbook.close()
    except Exception as exc:
        raise RuntimeError(f"O arquivo exportado não é um XLSX válido: {path.name}: {exc}") from exc


def _export(page, target: Path):
    _verificar_cancelamento()
    folder = target.parent
    if target.exists():
        try:
            target.unlink()
        except OSError as exc:
            raise RuntimeError("Feche TEMP.xlsx antes de executar a CN52N.") from exc
    snapshot = _snapshot_downloads(folder)
    started = time.time()

    _log("ABRINDO MENU DE EXPORTAÇÃO...")
    _click(page, ID_MENU_EXPORTAR, 60)
    page.wait_for_timeout(250)
    _log("SELECIONANDO PLANILHA ELETRÔNICA...")
    page.keyboard.press("Enter")
    _log("PREENCHENDO NOME DO ARQUIVO TEMP...")
    _fill(page, ID_NOME_ARQUIVO_EXPORTAR, "TEMP", 20)

    _log("CONFIRMANDO EXPORTAÇÃO E CAPTURANDO DOWNLOAD...")
    try:
        with page.expect_download(timeout=60000) as download_info:
            _click(page, ID_CONFIRMAR_EXPORTACAO, 20)
            # SAP pode apresentar confirmação de substituição antes do download.
            try:
                _click(page, ID_CONFIRMAR_SOBRESCRITA, 2)
                _log("CONFIRMAÇÃO DE SOBRESCRITA ACIONADA.")
            except Exception:
                pass
        download = download_info.value
        download.save_as(str(target))
        _log(f"DOWNLOAD CAPTURADO: {download.suggested_filename} -> {target}")
    except PlaywrightTimeoutError:
        _log("EVENTO DE DOWNLOAD NÃO FOI SINALIZADO; VERIFICANDO XLSX NOVO NA PASTA DOWNLOADS...")
        found = _wait_new_xlsx(folder, snapshot, started, timeout=25)
        if not found:
            raise RuntimeError("O SAP confirmou a exportação, mas nenhum download XLSX novo foi encontrado.")
        if found.resolve() != target.resolve():
            shutil.copy2(found, target)
        _log(f"ARQUIVO XLSX LOCALIZADO: {found.name} -> {target.name}")

    _ensure_xlsx(target)
    _log("VALIDAÇÃO XLSX CONCLUÍDA: TEMP.xlsx ABERTO COM SUCESSO PELO OPENPYXL.")


def executar_cn52n_playwright(context, peps):
    """Executa CN52N dentro do contexto Edge já aberto pelo servidor Flask."""
    _verificar_cancelamento()
    if not peps:
        raise ValueError("NENHUM PEP FOI INFORMADO PARA A CN52N.")
    folder = _downloads_dir()
    target = folder / "TEMP.xlsx"
    page = context.new_page()
    # Exibir a aba SAP para permitir seleção de conta/login Microsoft quando necessário.
    focar_aba_automacao(page)
    _log("ABA SAP CN52N TRAZIDA PARA PRIMEIRO PLANO; O PAINEL PERMANECE ABERTO NA ABA ANTERIOR.")
    sucesso = False
    try:
        page.set_default_timeout(8000)
        _log("INÍCIO DA AUTOMAÇÃO CN52N - PLAYWRIGHT NATIVO")
        _log(f"ABRINDO NOVA ABA CN52N NO EDGE COMPARTILHADO: {URL_CN52N}")
        try:
            page.goto(URL_CN52N, wait_until="domcontentloaded", timeout=60000)
            estado_foco = focar_aba_automacao(page)
            _log(f"ABA CN52N ATIVADA APÓS NAVEGAÇÃO: {estado_foco}")
        except PlaywrightError as exc:
            # SAML pode navegar várias vezes; continuamos aguardando na mesma aba.
            _log(f"NAVEGAÇÃO INICIAL RETORNOU {type(exc).__name__}; aguardando autenticação/Fiori: {exc}")
            estado_foco = focar_aba_automacao(page)
            _log(f"ABA CN52N ATIVADA DURANTE REDIRECIONAMENTO: {estado_foco}")
        _log(f"PÁGINA CN52N APÓS NAVEGAÇÃO: {page.url}")
        screen = _screen_type(page, timeout=150.0)

        _set_clipboard("\r\n".join(str(pep).strip() for pep in peps if str(pep).strip()))
        _log(f"PEPs CARREGADOS NO CLIPBOARD: {len(peps)}")

        if screen == "PERFIL":
            _log("PREENCHENDO PERFIL DE BANCO DE DADOS INICIAL...")
            _fill(page, ID_PERFIL_BANCO, "000000000001", 15)
            _click(page, ID_AVANCAR, 15)
            _find_control(page, ID_ELEMENTO_PEP, timeout=20)

        _log("ABRINDO SELEÇÃO MÚLTIPLA DE ELEMENTO PEP...")
        _click(page, ID_ELEMENTO_PEP, 25)
        _log("LIMPANDO SELEÇÃO ANTERIOR...")
        _click(page, ID_LIMPAR_SELECAO, 20)
        page.wait_for_timeout(300)
        _log("IMPORTANDO PEPs PELO CLIPBOARD...")
        _click(page, ID_UPLOAD_CLIPBOARD, 20)
        page.wait_for_timeout(350)
        _log("CONFIRMANDO SELEÇÃO DE PEPs (F8)...")
        _click(page, ID_CONFIRMAR_SELECAO, 20)
        _wait_hidden(page, ID_CONFIRMAR_SELECAO, timeout=12)

        _log("LIMPANDO CAMPOS PROJETO, ORDEM E MATERIAL...")
        for element_id in (ID_CAMPO_PROJETO, ID_CAMPO_ORDEM, ID_CAMPO_MATERIAL):
            _verificar_cancelamento()
            _fill(page, element_id, "", 15)
        _log("DEFININDO VARIANTE /LOG_AT...")
        _fill(page, ID_CAMPO_VARIANTE, "/LOG_AT", 15)

        _log("EXECUTANDO CONSULTA CN52N (F8)...")
        _click(page, ID_EXECUTAR_CN52N, 25)
        _export(page, target)

        _log("ENCERRANDO TELA CN52N...")
        try:
            _click(page, ID_SAIR_CN52N, 5)
        except Exception:
            try:
                page.keyboard.press("Shift+F3")
            except Exception:
                pass
        sucesso = True
        return str(target)
    except Exception:
        try:
            _write_diagnostic(_diagnostic(page))
            _log("FALHA: ABA CN52N MANTIDA ABERTA. DIAGNÓSTICO SALVO EM log/cn52n_diagnostico.json.")
        except Exception:
            pass
        raise
    finally:
        if sucesso and not page.is_closed():
            try:
                page.close()
                _log("ABA SAP CN52N FECHADA APÓS CONCLUSÃO; EDGE E PAINEL PRESERVADOS.")
            except Exception as exc:
                _log(f"AVISO AO FECHAR ABA CN52N: {type(exc).__name__}: {exc}")
