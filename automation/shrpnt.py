# Automação SHRPNT - Envio para SharePoint AT/OBRAS
# Executado como subprocess isolado via core.tasks
# Uso: python automation/shrpnt.py --task-id <id> --arquivo <json_com_linhas>
from __future__ import annotations
import argparse
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from core.config import get
from core.log import get_logger, setup_task_logging
from automation.playwright_base import (
    edge_context, copiar_para_clipboard, emitir_progresso, emitir_resultado, focar_aba,
)

log = get_logger(__name__)

# Config do SharePoint (do config)
URL_LISTA = get("transactions.SHRPNT.urls.lista_at_obras")
DOMINIO = str(get("transactions.SHRPNT.dominio", "") or "").lower()
VALOR_PESQUISA = str(get("transactions.SHRPNT.valor_pesquisa", ""))
ID_PESQUISA = get("transactions.SHRPNT.ids.pesquisa")
ID_EDITAR_GRADE = get("transactions.SHRPNT.ids.editar_grade")
ID_PRIMEIRA_CELULA = get("transactions.SHRPNT.ids.primeira_celula_ordem")


def _url_valida(page) -> bool:
    url = (page.url or "").lower()
    return DOMINIO in url and "login" not in url and "microsoftonline" not in url


def _aguardar_url_valida(page, timeout: float) -> None:
    limite = time.monotonic() + timeout
    ultimo_aviso = 0.0
    while time.monotonic() < limite:
        if page.is_closed():
            raise RuntimeError("A aba do SharePoint foi fechada durante a autenticação.")
        if _url_valida(page):
            try:
                estado = page.evaluate("() => document.readyState")
                if estado in ("interactive", "complete"):
                    log.info("SESSÃO DO SHAREPOINT IDENTIFICADA APÓS AUTENTICAÇÃO.")
                    return
            except Exception:
                pass
        agora = time.monotonic()
        if agora - ultimo_aviso >= 15.0:
            ultimo_aviso = agora
            try:
                host = (page.url or "").split("/", 3)[2]
            except Exception:
                host = "indisponível"
            restante = max(0, int(limite - agora))
            log.info(
                "AGUARDANDO LOGIN DO SHAREPOINT. Conclua a autenticação na aba aberta. Host=%s | tempo restante=%ss",
                host, restante,
            )
            emitir_progresso(20, "Conclua o login do SharePoint na aba aberta. A automação continuará automaticamente.")
        time.sleep(0.5)
    raise TimeoutError("SESSÃO DO SHAREPOINT NÃO IDENTIFICADA (LOGIN NÃO CONCLUÍDO EM 240s).")


def _localizar_visivel(page, seletor: str, timeout: float, exigir_ativo: bool = False):
    """Aguarda um locator visível (e habilitado, se pedido) em qualquer frame."""
    limite = time.monotonic() + timeout
    while time.monotonic() < limite:
        if page.is_closed():
            raise RuntimeError("A aba do SharePoint foi fechada durante a automação.")
        for frame in reversed(list(page.frames)):
            try:
                if frame.is_detached():
                    continue
                locator = frame.locator(seletor)
                total = locator.count()
                for i in range(min(total, 40)):
                    item = locator.nth(i)
                    try:
                        if not item.is_visible():
                            continue
                        if exigir_ativo and not item.is_enabled():
                            continue
                        return frame, item
                    except Exception:
                        continue
            except Exception:
                continue
        time.sleep(0.25)
    raise TimeoutError(f"ELEMENTO NÃO LOCALIZADO NO SHAREPOINT: {seletor}")


def _clicar(item) -> None:
    try:
        item.scroll_into_view_if_needed(timeout=3000)
    except Exception:
        pass
    try:
        item.click(timeout=3000)
    except Exception:
        item.evaluate("el => el.click()")


def _pesquisar(page) -> None:
    _, campo = _localizar_visivel(page, ID_PESQUISA, 45, exigir_ativo=True)
    _clicar(campo)

    # fill() define o conteúdo inteiro em uma única operação do Playwright,
    # sem simular a digitação caractere por caractere.
    campo.fill(VALOR_PESQUISA, timeout=5000)
    valor_preenchido = campo.evaluate("el => el.value ?? el.textContent ?? ''")
    if str(valor_preenchido).strip() != VALOR_PESQUISA.strip():
        raise RuntimeError("O campo de pesquisa do SharePoint não recebeu o valor completo.")

    log.info("PESQUISA PREENCHIDA EM UMA ÚNICA OPERAÇÃO.")
    campo.press("Enter", timeout=2000)
    log.info("PESQUISA CONFIRMADA COM ENTER.")
    page.wait_for_timeout(2000)


def _ativar_edicao_grade(page, timeout: float) -> None:
    _, botao = _localizar_visivel(page, ID_EDITAR_GRADE, timeout, exigir_ativo=True)
    _clicar(botao)
    _, _ = _localizar_visivel(page, "div[role='gridcell']", 30)
    log.info("MODO DE EDIÇÃO EM GRADE ATIVADO.")


def _colar_na_primeira_celula(page, timeout: float) -> None:
    _, celula = _localizar_visivel(page, ID_PRIMEIRA_CELULA, timeout)
    _clicar(celula)
    page.wait_for_timeout(400)
    page.keyboard.press("Control+V")
    log.info("CTRL+V ENVIADO PARA A PRIMEIRA CÉLULA.")
    page.wait_for_timeout(2000)


def main(task_id: str, arquivo_json: str) -> dict:
    setup_task_logging(task_id, "shrpnt.log")
    emitir_progresso(5, "Iniciando envio SHRPNT...")

    # Carrega dados
    with open(arquivo_json, "r", encoding="utf-8") as f:
        dados = json.load(f)
    linhas = dados.get("linhas") or []
    if not linhas:
        raise ValueError("Nenhuma linha recebida para envio.")

    # Monta TSV
    tsv = "\r\n".join(
        "\t".join(str(v if v is not None else "").replace("\t", " ").replace("\r", " ").replace("\n", " ") for v in linha)
        for linha in linhas
    )
    log.info("Dados: %d linha(s), %d coluna(s)", len(linhas), len(linhas[0]) if linhas else 0)

    copiar_para_clipboard(tsv)
    emitir_progresso(10, "Dados copiados para clipboard. Conectando ao Edge...")

    with edge_context() as context:
        page = context.new_page()
        page.set_default_timeout(8000)
        try:
            focar_aba(page)

            emitir_progresso(15, "Abrindo lista SharePoint...")
            try:
                page.goto(URL_LISTA, wait_until="commit", timeout=60000)
            except Exception as exc:
                log.warning("Carregamento interrompido: %s; verificando sessão...", exc)

            if not _url_valida(page):
                log.info("LOGIN SHAREPOINT NECESSÁRIO. AGUARDANDO AUTENTICAÇÃO...")
                emitir_progresso(20, "Aguardando login no SharePoint...")
                _aguardar_url_valida(page, timeout=240)
                log.info("SESSÃO IDENTIFICADA. ABRINDO LISTA...")
                page.goto(URL_LISTA, wait_until="commit", timeout=60000)

            _aguardar_url_valida(page, timeout=90)
            log.info("LISTA ABERTA: %s", page.url)

            emitir_progresso(30, "Pesquisando na lista...")
            _pesquisar(page)

            emitir_progresso(50, "Ativando edição em grade...")
            _ativar_edicao_grade(page, 35)

            emitir_progresso(70, "Colando dados na primeira célula...")
            _colar_na_primeira_celula(page, 35)

            emitir_progresso(100, "Concluído!")
            log.info("ENVIO PARA SHAREPOINT AT/OBRAS CONCLUÍDO.")

            return {
                "ok": True,
                "linhas_enviadas": len(linhas),
                "url": page.url,
            }
        finally:
            # A aba do SharePoint deve permanecer aberta para conferência do usuário.
            # edge_context preserva o contexto quando conectado ao Edge já existente.
            log.info("ABA DO SHAREPOINT MANTIDA ABERTA APÓS O FLUXO.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--task-id", required=True)
    parser.add_argument("--arquivo", required=True, help="Caminho do JSON com as linhas")
    args = parser.parse_args()

    try:
        resultado = main(args.task_id, args.arquivo)
        emitir_resultado(resultado)
        sys.exit(0)
    except Exception as e:
        log.exception("Erro na automação SHRPNT")
        emitir_resultado({"ok": False, "erro": f"{type(e).__name__}: {e}"})
        sys.exit(1)
