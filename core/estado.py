# Estado global compartilhado entre módulos (em memória, por processo)
# Cada usuário roda seu próprio servidor → isolamento natural
import unicodedata
from datetime import datetime
from typing import Any

ESTADO: dict[str, dict] = {
    "shrpnt": {
        "area": "",
        "dias": "",
        "cabecalhos": [],
        "linhas": [],
        "parciais": [],
        "validacoes": [],
        "validacao_inicio": -1,
        "chaves": [],
        "manual": False,
        "alterado": False,
        "saldo_analisado": False,
        "raw_rows": [],
    },
    "mb52": {
        "cabecalhos": [],
        "linhas": [],
        "raw_rows": [],
    },
    "cn52n": {
        "cabecalhos": [],
        "linhas": [],
    },
    "zmm": {
        "cabecalhos": [],
        "linhas": [],
    },
    "ajustes_reserva": {
        "cabecalhos": [
            "MATERIAL", "DESCRICAO", "QTD SOLICITADA", "RESERVA",
            "ITEM RESERVA", "QTD RESERVA", "DEPOSITO", "LOTE",
            "RECEBEDOR", "PT. DESCARGA", "DT. NECESSIDADE"
        ],
        "linhas": [],
        "validacoes": [],
        "validacao_inicio": 7,
        "qtd_reserva_ativa": False,
    },
    "base": {
        "cabecalhos": [],
        "linhas": [],
    },
}


# ─── Utilitários de texto ──────────────────────────────────────────────
def texto_seguro(valor: Any) -> str:
    if valor is None:
        return ""
    return str(valor).replace("\xa0", " ").strip()


def normalizar_texto(texto: Any) -> str:
    s = texto_seguro(texto).upper()
    for ch in ("\xa0", "\r", "\n", "\t"):
        s = s.replace(ch, " ")
    s = ''.join(
        c for c in unicodedata.normalize('NFD', s)
        if unicodedata.category(c) != 'Mn'
    )
    while "  " in s:
        s = s.replace("  ", " ")
    return s.strip()


def formatar_valor(val: Any) -> Any:
    if val is None:
        return ""
    if isinstance(val, datetime):
        return val.strftime("%d/%m/%Y")
    if isinstance(val, float) and val.is_integer():
        return int(val)
    if isinstance(val, str):
        return " ".join(val.replace("\xa0", " ").strip().split())
    return val


def converter_float(valor: Any) -> float:
    if valor is None or valor == "":
        return 0.0
    if isinstance(valor, (int, float)):
        return float(valor)
    s = str(valor).strip().replace("\xa0", "")
    if not s:
        return 0.0
    if "," in s and "." in s:
        s = s.replace(".", "").replace(",", ".") if s.rfind(",") > s.rfind(".") else s.replace(",", "")
    elif "," in s:
        s = s.replace(",", ".")
    try:
        return float(s)
    except ValueError:
        return 0.0


def formatar_numero_exibicao(num: Any) -> Any:
    if num is None or num == "":
        return ""
    try:
        f = float(num)
        return int(f) if f.is_integer() else round(f, 3)
    except Exception:
        return num


def _texto_chave(valor: Any) -> str:
    if valor is None:
        return ""
    if isinstance(valor, float) and valor.is_integer():
        return str(int(valor)).upper()
    return texto_seguro(valor).upper()


def _casa_chave(completa: str, busca: str) -> bool:
    if not busca:
        return False
    if completa == busca:
        return True
    if len(completa) <= len(busca) or not completa.startswith(busca):
        return False
    return completa[len(busca)] in (".", "_", "-")


def localizar_coluna(cabecalhos: list, nome_alvo: str) -> int:
    alvo = normalizar_texto(nome_alvo)
    for idx, col in enumerate(cabecalhos):
        if normalizar_texto(col) == alvo:
            return idx
    return -1


def _localizar_coluna_alias(cabecalhos: list, aliases: tuple, fallback: int = -1) -> int:
    for nome in aliases:
        idx = localizar_coluna(cabecalhos, nome)
        if idx >= 0:
            return idx
    if fallback is not None and 0 <= fallback < len(cabecalhos):
        return fallback
    return -1


def localizar_coluna_validou(cabecalhos: list) -> int:
    for idx, nome in enumerate(cabecalhos):
        chave = "".join(ch for ch in normalizar_texto(nome) if ch.isalnum())
        if chave == "VALIDOU":
            return idx
    return -1


def coluna_id_sequencial(dados: list) -> int:
    if not dados or len(dados) < 2:
        return -1
    ids = [idx for idx, col in enumerate(dados[0]) if normalizar_texto(col) == "ID"]
    if len(ids) < 2:
        return -1
    primeira_id = ids[0]
    for i in range(1, len(dados)):
        try:
            if float(dados[i][primeira_id]) != i:
                return -1
        except (ValueError, TypeError):
            return -1
    return primeira_id


def _vazio_invisivel(valor: Any) -> bool:
    if valor is None:
        return True
    texto = str(valor)
    for ch in ("\xa0", "\u200b", "\u200c", "\u200d", "\ufeff", "\u2060"):
        texto = texto.replace(ch, "")
    return not texto.strip()


def colunas_sem_cabecalho_vazias(dados: list) -> set:
    if not dados:
        return set()
    cabecalhos = dados[0]
    registros = dados[1:]
    return {
        idx for idx, nome in enumerate(cabecalhos)
        if _vazio_invisivel(nome) and all(
            idx >= len(reg) or _vazio_invisivel(reg[idx])
            for reg in registros
        )
    }


def ordenar_por_status(
    linhas: list,
    parciais: list,
    validacoes: list | None = None,
    chaves: list | None = None
) -> tuple:
    """Ordena linhas: ENCAMINHAR, ANALISAR, SEM SALDO, vazias ao final."""
    if not linhas:
        return linhas, parciais, validacoes, chaves
    idx = next((
        i for i, c in enumerate(ESTADO["shrpnt"].get("cabecalhos", []))
        if str(c).strip().upper() == "STATUS"
    ), -1)
    if idx < 0:
        return linhas, parciais, validacoes, chaves
    ordem = {"ENCAMINHAR": 0, "ANALISAR": 1, "SEM SALDO": 2}
    indices = sorted(
        range(len(linhas)),
        key=lambda i: (ordem.get(str(linhas[i][idx]).strip().upper(), 3), i)
    )
    return (
        [linhas[i] for i in indices],
        [parciais[i] for i in indices] if parciais else parciais,
        [validacoes[i] for i in indices] if validacoes is not None and len(validacoes) == len(linhas) else validacoes,
        [chaves[i] for i in indices] if chaves is not None and len(chaves) == len(linhas) else chaves,
    )


def resumo_saldo(cabecalhos: list, linhas: list, parciais: list, indices: tuple, processadas: list) -> dict:
    idx_status, _ = indices
    status_processados = [
        str(linhas[i][idx_status]).upper()
        for i in processadas
        if idx_status < len(linhas[i])
    ]
    atendidas = sum(1 for s in status_processados if s in ("ENCAMINHAR", "ANALISAR"))
    return {
        "atendidas": atendidas,
        "encaminhadas": atendidas,
        "atendidos_total": sum(1 for s in status_processados if s == "ENCAMINHAR"),
        "sem_saldo": sum(1 for s in status_processados if s == "SEM SALDO"),
        "parciais": sum(1 for s in status_processados if s == "ANALISAR"),
        "processadas": len(processadas),
    }