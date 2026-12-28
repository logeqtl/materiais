# Automação MB52 - Extração de saldos SAP
# Executado como subprocess isolado via core.tasks
# Uso: python automation/mb52.py --task-id <id> --materiais "MAT1,MAT2,..."
from __future__ import annotations
import argparse
import sys
from pathlib import Path

# Permite imports do core
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from core.config import get
from core.log import get_logger, setup_task_logging
from automation.playwright_base import (
    edge_context, pagina_automacao, construir_url_fiori, aguardar_fiori_e_transacao,
    clicar, preencher, aguardar_desaparecer, exportar_planilha,
    copiar_para_clipboard, emitir_progresso, emitir_resultado, _downloads_dir,
)

log = get_logger(__name__)

# IDs da MB52 (do config)
IDS_BASE = ("M0:46:::1:34", "M0:46:::1:78")  # MATERIAL, SELECAO
IDS_CONTEXTO = (
    "M0:46:::2:34", "M0:46:::3:34", "M0:46:::4:34",
    "M0:46:::23:2-buttonin", "M0:46:::24:34",
)

ID_MATERIAL = "M0:46:::1:34"
ID_SELECAO = "M0:46:::1:78"
ID_ELIMINAR = "M1:48::btn[16]"
ID_TRANSFERIR = "M1:48::btn[8]"
ID_CENTRO = "M0:46:::2:34"
ID_DEPOSITO = "M0:46:::3:34"
ID_SELECAO_MULTIPLA_DEPOSITO = "M0:46:::3:78"
ID_UPLOAD_CLIPBOARD = "M1:48::btn[24]"
ID_LOTE = "M0:46:::4:34"
ID_OPCAO = "M0:46:::23:2-buttonin"
ID_LAYOUT = "M0:46:::24:34"
ID_EXECUTAR = "M0:50::btn[8]"
ID_SAIR = "M0:55::btn[15]"
ID_PLANILHA = "M0:48::btn[43]"
ID_NOME_EXPORTACAO = "M1:46:1::1:17"
ID_EXPORTAR = "M1:48::btn[20]"
ID_NOME_ARQUIVO = "popupDialogInputField"
ID_OK_EXPORTACAO = "UpDownDialogChoose"

DEPOSITOS_PADRAO = get("transactions.MB52.depositos_padrao", ["CD01", "CD03", "CD07"])
CENTRO_PADRAO = get("transactions.MB52.centro_padrao", "RCG1")
LAYOUT_PADRAO = get("transactions.MB52.layout_padrao", "/LOG_AT")
ARQUIVO_SAIDA = get("transactions.MB52.arquivo_saida", "TEMP.xlsx")


def selecionar_depositos(page):
    log.info("Abrindo seleção múltipla de depósitos...")
    clicar(page, ID_SELECAO_MULTIPLA_DEPOSITO, 20)
    page.wait_for_timeout(500)
    clicar(page, ID_ELIMINAR, 20)
    page.wait_for_timeout(250)

    copiar_para_clipboard("\r\n".join(DEPOSITOS_PADRAO))
    log.info("Depósitos %s copiados para clipboard.", DEPOSITOS_PADRAO)
    clicar(page, ID_UPLOAD_CLIPBOARD, 20)
    page.wait_for_timeout(400)

    log.info("Confirmando depósitos (F8)...")
    clicar(page, ID_TRANSFERIR, 20)
    aguardar_desaparecer(page, ID_TRANSFERIR, 15)
    page.wait_for_timeout(500)

    # Aguarda campo CENTRO reaparecer
    from automation.playwright_base import _encontrar_controle
    _encontrar_controle(page, ID_CENTRO, timeout=20)
    log.info("Depósitos confirmados.")


def main(task_id: str, materiais: list[str]) -> dict:
    setup_task_logging(task_id, "mb52.log")
    emitir_progresso(5, "Iniciando automação MB52...")

    if not materiais:
        raise ValueError("Nenhum MATERIAL informado para MB52")

    url = construir_url_fiori("MB52")
    log.info("Navegando para %s com %d material(is)", url, len(materiais))

    with edge_context() as context, pagina_automacao(context, url, timeout=20) as page:
        page.set_default_timeout(15000)

        emitir_progresso(20, "Aguardando tela MB52...")
        frame = aguardar_fiori_e_transacao(page, "MB52", IDS_BASE, IDS_CONTEXTO, timeout=150)
        emitir_progresso(40, "Tela MB52 carregada. Preenchendo...")

        # Limpa MATERIAL se tiver conteúdo
        from automation.playwright_base import _encontrar_controle
        try:
            _, mat_loc = _encontrar_controle(page, ID_MATERIAL, timeout=3)
            val = mat_loc.input_value(timeout=1000)
            if val and val.strip():
                log.info("Campo MATERIAL possui conteúdo; limpando...")
                preencher(page, ID_MATERIAL, "", 20)
            else:
                log.info("Campo MATERIAL já vazio.")
        except Exception:
            log.info("Campo MATERIAL não encontrado ou já vazio.")

        # Seleção múltipla de materiais: limpar seleção anterior e importar via clipboard
        log.info("Abrindo seleção múltipla de materiais...")
        clicar(page, ID_SELECAO, 30)
        page.wait_for_timeout(300)
        log.info("Limpando seleção anterior...")
        clicar(page, ID_ELIMINAR, 30)
        page.wait_for_timeout(250)

        log.info("Importando %d material(is) via clipboard...", len(materiais))
        copiar_para_clipboard("\r\n".join(str(m).strip() for m in materiais if str(m).strip()))
        clicar(page, ID_UPLOAD_CLIPBOARD, 20)
        page.wait_for_timeout(350)

        log.info("Confirmando seleção de materiais (F8)...")
        clicar(page, ID_TRANSFERIR, 20)
        aguardar_desaparecer(page, ID_TRANSFERIR, 15)
        _encontrar_controle(page, ID_CENTRO, timeout=30)

        emitir_progresso(50, "Preenchendo centro e depósitos...")
        log.info("Preenchendo centro: %s", CENTRO_PADRAO)
        preencher(page, ID_CENTRO, CENTRO_PADRAO)
        selecionar_depositos(page)

        log.info("Preenchendo lote (vazio)...")
        preencher(page, ID_LOTE, "")

        log.info("Selecionando layout: %s", LAYOUT_PADRAO)
        clicar(page, ID_OPCAO)
        preencher(page, ID_LAYOUT, LAYOUT_PADRAO)

        emitir_progresso(60, "Executando consulta (F8)...")
        log.info("Executando consulta...")
        clicar(page, ID_EXECUTAR, 30)

        emitir_progresso(70, "Exportando planilha...")
        log.info("Iniciando exportação...")

        downloads = _downloads_dir()
        target = downloads / ARQUIVO_SAIDA

        exportar_planilha(
            page,
            target,
            id_menu_exportar=ID_PLANILHA,
            id_nome_arquivo=ID_NOME_EXPORTACAO,
            id_confirmar_exportacao=ID_EXPORTAR,
            id_confirmar_sobrescrita=ID_OK_EXPORTACAO,
            nome_arquivo="TEMP",
            timeout_download=180,
        )

        emitir_progresso(90, "Validando arquivo...")
        # Fechar tela MB52
        try:
            clicar(page, ID_SAIR, 8)
        except Exception:
            pass

        emitir_progresso(100, "Concluído!")
        log.info("MB52 finalizado. Arquivo: %s", target)

        return {
            "ok": True,
            "arquivo": str(target),
            "materiais_processados": len(materiais),
        }


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--task-id", required=True)
    parser.add_argument("--materiais", required=True, help="Materiais separados por vírgula")
    args = parser.parse_args()

    materiais = [m.strip() for m in args.materiais.split(",") if m.strip()]

    try:
        resultado = main(args.task_id, materiais)
        emitir_resultado(resultado)
        sys.exit(0)
    except Exception as e:
        log.exception("Erro na automação MB52")
        emitir_resultado({"ok": False, "erro": f"{type(e).__name__}: {e}"})
        sys.exit(1)