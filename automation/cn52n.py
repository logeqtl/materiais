# Automação CN52N - Consulta de reservas por PEP
# Executado como subprocess isolado via core.tasks
# Uso: python automation/cn52n.py --task-id <id> --peps "PEP1,PEP2,..."
from __future__ import annotations
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from core.config import get
from core.log import get_logger, setup_task_logging
from automation.playwright_base import (
    edge_context, pagina_automacao, construir_url_fiori, aguardar_fiori_e_transacao,
    clicar, preencher, aguardar_desaparecer, exportar_planilha,
    copiar_para_clipboard, emitir_progresso, emitir_resultado, _downloads_dir,
)

log = get_logger(__name__)

# IDs da CN52N
IDS_BASE = ("M0:46:::2:78", "M0:46:::1:34", "M1:46:::0:16")  # ELEMENTO_PEP, CAMPO_PROJETO, PERFIL_BANCO
IDS_CONTEXTO = (
    "M0:46:::3:34", "M0:46:::5:34", "M0:46:::12:34",
    "M0:50::btn[8]", "_MB_EXPORT105",
)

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
ID_EXECUTAR = "M0:50::btn[8]"
ID_MENU_EXPORTAR = "_MB_EXPORT105"
ID_NOME_ARQUIVO_EXPORTAR = "M1:46:1::1:17"
ID_CONFIRMAR_EXPORTACAO = "M1:48::btn[20]"
ID_CONFIRMAR_SOBRESCRITA = "UpDownDialogChoose"
ID_SAIR = "M0:55::btn[15]"

PERFIL_PADRAO = get("transactions.CN52N.perfil_banco_padrao", "000000000001")
VARIANTE_PADRAO = get("transactions.CN52N.variante_padrao", "/LOG_AT")
ARQUIVO_SAIDA = get("transactions.CN52N.arquivo_saida", "TEMP.xlsx")


def main(task_id: str, peps: list[str]) -> dict:
    setup_task_logging(task_id, "cn52n.log")
    emitir_progresso(5, "Iniciando automação CN52N...")

    if not peps:
        raise ValueError("Nenhum PEP informado para CN52N")

    url = construir_url_fiori("CN52N")
    log.info("Navegando para %s com %d PEP(s)", url, len(peps))

    with edge_context() as context, pagina_automacao(context, url, timeout=20) as page:
        page.set_default_timeout(8000)

        emitir_progresso(20, "Aguardando tela CN52N...")
        frame = aguardar_fiori_e_transacao(page, "CN52N", IDS_BASE, IDS_CONTEXTO, timeout=160)
        emitir_progresso(35, "Tela CN52N carregada.")

        # Tela de perfil de banco?
        from automation.playwright_base import _encontrar_controle
        tela_perfil = False
        try:
            _encontrar_controle(page, ID_PERFIL_BANCO, timeout=2)
            tela_perfil = True
        except Exception:
            pass

        if tela_perfil:
            log.info("Preenchendo perfil de banco: %s", PERFIL_PADRAO)
            preencher(page, ID_PERFIL_BANCO, PERFIL_PADRAO, 15)
            clicar(page, ID_AVANCAR, 15)
            _encontrar_controle(page, ID_ELEMENTO_PEP, timeout=20)
            emitir_progresso(40, "Perfil preenchido. Selecionando PEPs...")

        log.info("Abrindo seleção múltipla de Elemento PEP...")
        clicar(page, ID_ELEMENTO_PEP, 25)
        page.wait_for_timeout(300)

        log.info("Limpando seleção anterior...")
        clicar(page, ID_LIMPAR_SELECAO, 20)
        page.wait_for_timeout(300)

        log.info("Importando %d PEPs via clipboard...", len(peps))
        copiar_para_clipboard("\r\n".join(str(p).strip() for p in peps if str(p).strip()))
        clicar(page, ID_UPLOAD_CLIPBOARD, 20)
        page.wait_for_timeout(350)

        log.info("Confirmando seleção de PEPs (F8)...")
        clicar(page, ID_CONFIRMAR_SELECAO, 20)
        aguardar_desaparecer(page, ID_CONFIRMAR_SELECAO, 12)

        emitir_progresso(50, "Limpando campos e definindo variante...")
        for eid in (ID_CAMPO_PROJETO, ID_CAMPO_ORDEM, ID_CAMPO_MATERIAL):
            preencher(page, eid, "", 15)

        log.info("Definindo variante: %s", VARIANTE_PADRAO)
        preencher(page, ID_CAMPO_VARIANTE, VARIANTE_PADRAO, 15)

        emitir_progresso(60, "Executando consulta CN52N (F8)...")
        clicar(page, ID_EXECUTAR, 25)

        emitir_progresso(70, "Exportando planilha...")
        downloads = _downloads_dir()
        target = downloads / ARQUIVO_SAIDA

        exportar_planilha(
            page,
            target,
            id_menu_exportar=ID_MENU_EXPORTAR,
            id_nome_arquivo=ID_NOME_ARQUIVO_EXPORTAR,
            id_confirmar_exportacao=ID_CONFIRMAR_EXPORTACAO,
            id_confirmar_sobrescrita=ID_CONFIRMAR_SOBRESCRITA,
            nome_arquivo="TEMP",
            timeout_download=60,
        )

        emitir_progresso(90, "Finalizando...")
        try:
            clicar(page, ID_SAIR, 5)
        except Exception:
            try:
                page.keyboard.press("Shift+F3")
            except Exception:
                pass

        emitir_progresso(100, "Concluído!")
        log.info("CN52N finalizado. Arquivo: %s", target)

        return {
            "ok": True,
            "arquivo": str(target),
            "peps_processados": len(peps),
        }


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--task-id", required=True)
    parser.add_argument("--peps", required=True, help="PEPs separados por vírgula")
    args = parser.parse_args()

    peps = [p.strip() for p in args.peps.split(",") if p.strip()]

    try:
        resultado = main(args.task_id, peps)
        emitir_resultado(resultado)
        sys.exit(0)
    except Exception as e:
        log.exception("Erro na automação CN52N")
        emitir_resultado({"ok": False, "erro": f"{type(e).__name__}: {e}"})
        sys.exit(1)