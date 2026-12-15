# -*- coding: utf-8 -*-
from flask import Blueprint, jsonify, request
from .estado import ESTADO, texto_seguro, localizar_coluna

bp_saldo = Blueprint('bp_saldo', __name__)


def converter_float(valor):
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


def formatar_numero_exibicao(num):
    if num is None or num == "":
        return ""
    try:
        f = float(num)
        return int(f) if f.is_integer() else round(f, 3)
    except Exception:
        return num


def _localizar_coluna_alias(cabecalhos, aliases, fallback=None):
    for nome in aliases:
        indice = localizar_coluna(cabecalhos, nome)
        if indice >= 0:
            return indice
    if fallback is not None and 0 <= fallback < len(cabecalhos):
        return fallback
    return -1


def _texto_chave(valor):
    if valor is None:
        return ""
    if isinstance(valor, float) and valor.is_integer():
        return str(int(valor)).upper()
    return texto_seguro(valor).upper()


def _casa_chave(completa, busca):
    if not busca:
        return False
    if completa == busca:
        return True
    if len(completa) <= len(busca) or not completa.startswith(busca):
        return False
    return completa[len(busca)] in (".", "_", "-")


def _ordenar_por_status(linhas, parciais, validacoes=None, chaves=None):
    """Ordena linhas completas por STATUS: ENCAMINHAR, ANALISAR, SEM SALDO; vazias ao final."""
    if not linhas:
        return linhas, parciais, validacoes, chaves
    idx = next((i for i, c in enumerate(ESTADO["shrpnt"].get("cabecalhos", [])) if str(c).strip().upper() == "STATUS"), -1)
    if idx < 0:
        return linhas, parciais, validacoes, chaves
    ordem = {"ENCAMINHAR": 0, "ANALISAR": 1, "SEM SALDO": 2}
    indices = sorted(range(len(linhas)), key=lambda i: (ordem.get(str(linhas[i][idx] if idx < len(linhas[i]) else "").strip().upper(), 3), i))
    return ([linhas[i] for i in indices], [parciais[i] for i in indices] if parciais else parciais,
            [validacoes[i] for i in indices] if validacoes is not None and len(validacoes) == len(linhas) else validacoes,
            [chaves[i] for i in indices] if chaves is not None and len(chaves) == len(linhas) else chaves)


def _resumo_saldo(cabecalhos, linhas, parciais, indices, processadas):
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


@bp_saldo.route('/analise_saldo_livre', methods=['POST'])
def analise_saldo_livre():
    shrpnt = ESTADO["shrpnt"]
    mb52 = ESTADO["mb52"]

    area = shrpnt["area"].upper().strip()
    if area == "AUTOMAÇÃO AT": area = "AUT. AT"
    if not area or not shrpnt["linhas"]:
        return jsonify({"erro": "SELECIONE A ÁREA E PREENCHA AS LINHAS ANTES DE ANALISAR O SALDO."}), 400
    if not mb52["raw_rows"]:
        return jsonify({"erro": "EXECUTE A EXTRAÇÃO SAP MB52 ANTES DE ANALISAR O SALDO."}), 400

    cabecalhos = shrpnt["cabecalhos"]
    linhas = shrpnt["linhas"]

    idx_pep = localizar_coluna(cabecalhos, "PEP")
    if idx_pep == -1: idx_pep = 1
    idx_material = localizar_coluna(cabecalhos, "MATERIAL")
    if idx_material == -1: idx_material = 5
    idx_demanda = localizar_coluna(cabecalhos, "QTD SOLICITADA")
    if idx_demanda == -1: idx_demanda = 8
    idx_status = localizar_coluna(cabecalhos, "STATUS")
    if idx_status == -1: idx_status = 13
    idx_atendida = localizar_coluna(cabecalhos, "QTD ATENDIDA")
    if idx_atendida == -1: idx_atendida = 12

    if min(idx_pep, idx_material, idx_demanda, idx_status, idx_atendida) < 0:
        return jsonify({"erro": "COLUNAS OBRIGATÓRIAS NÃO ENCONTRADAS EM VALIDAR."}), 400

    parciais = [False] * len(linhas)
    for row in linhas:
        if len(row) <= max(idx_status, idx_atendida):
            row.extend([""] * (max(idx_status, idx_atendida) + 1 - len(row)))
        if "CANCELAD" not in texto_seguro(row[idx_status]).upper():
            row[idx_status] = ""
            row[idx_atendida] = ""

    def analisar_deposito(deposito_alvo, criterio):
        dict_saldo = {}
        for r in mb52["raw_rows"]:
            mat = texto_seguro(r[0]).upper() if len(r) > 0 else ""
            deposito = texto_seguro(r[3]).upper() if len(r) > 3 else ""
            pep_mb52 = texto_seguro(r[8]) if len(r) > 8 else ""
            if mat != "" and deposito == deposito_alvo and pep_mb52 == "":
                qtd_livre = converter_float(r[6]) if len(r) > 6 else 0.0
                dict_saldo[mat] = dict_saldo.get(mat, 0.0) + qtd_livre

        for i, row in enumerate(linhas):
            if "CANCELAD" in texto_seguro(row[idx_status]).upper():
                continue
            referencia = texto_seguro(row[idx_pep]).upper()
            material = texto_seguro(row[idx_material]).upper()
            demanda = converter_float(row[idx_demanda])
            atendida = 0.0

            pertence = (criterio == 0) or (criterio == 1 and referencia.startswith("GO")) or (criterio == 2 and not referencia.startswith("GO"))
            if not pertence:
                continue

            if material != "" and demanda > 0 and material in dict_saldo:
                saldo_disp = dict_saldo[material]
                atendida = min(saldo_disp, demanda)
                dict_saldo[material] = saldo_disp - atendida

            if material and demanda > 0:
                if atendida >= demanda:
                    row[idx_status] = "ENCAMINHAR"
                    row[idx_atendida] = formatar_numero_exibicao(atendida)
                elif atendida > 0:
                    row[idx_status] = "ANALISAR"
                    row[idx_atendida] = formatar_numero_exibicao(atendida)
                    parciais[i] = True
                else:
                    row[idx_status] = "SEM SALDO"
                    row[idx_atendida] = ""

    if area in ["SUBESTAÇÃO", "LD", "AUT. AT"]:
        analisar_deposito("CD07", 0)
    elif area in ["MANUTENÇÃO AT", "AUT. REGIONAIS"]:
        analisar_deposito("CD01", 1)
        analisar_deposito("CD03", 2)
    else:
        return jsonify({"erro": f"ÁREA NÃO IDENTIFICADA: {area}"}), 400

    linhas, parciais, validacoes_ord, chaves_ord = _ordenar_por_status(
        linhas, parciais, shrpnt.get("validacoes"), shrpnt.get("chaves"))
    shrpnt["linhas"] = linhas
    shrpnt["parciais"] = parciais
    if validacoes_ord is not None: shrpnt["validacoes"] = validacoes_ord
    if chaves_ord is not None: shrpnt["chaves"] = chaves_ord
    ESTADO["shrpnt"]["saldo_analisado"] = True
    resumo = _resumo_saldo(cabecalhos, linhas, parciais, (idx_status, idx_atendida), list(range(len(linhas))))
    return jsonify({
        "cabecalhos": cabecalhos,
        "linhas": linhas,
        "parciais": parciais,
        "resumo": resumo
    })


@bp_saldo.route('/analise_saldo_pep', methods=['POST'])
def analise_saldo_pep():
    """Replica ANALISE_SALDO_PEP do VBA, usando apenas saldo do CD07."""
    shrpnt = ESTADO["shrpnt"]
    mb52 = ESTADO["mb52"]
    linhas = shrpnt.get("linhas", [])
    cabecalhos = shrpnt.get("cabecalhos", [])

    if not linhas:
        return jsonify({"erro": "PREENCHA AS LINHAS DA PÁGINA VALIDAR ANTES DE ANALISAR O SALDO PEP."}), 400
    if not mb52.get("raw_rows"):
        return jsonify({"erro": "EXECUTE A EXTRAÇÃO SAP MB52 ANTES DE ANALISAR O SALDO PEP."}), 400

    idx_pep = _localizar_coluna_alias(cabecalhos, ("PEP", "Elemento PEP"), 1)
    idx_material = _localizar_coluna_alias(cabecalhos, ("MATERIAL",), 5)
    idx_demanda = _localizar_coluna_alias(
        cabecalhos,
        ("QTD SOLICITADA", "QTD. SOLICITADA", "QUANTIDADE SOLICITADA", "QTD NECESSARIA", "QTD. NECESSARIA"),
        8,
    )
    idx_status = _localizar_coluna_alias(cabecalhos, ("STATUS",), 13)
    idx_atendida = _localizar_coluna_alias(cabecalhos, ("QTD ATENDIDA", "QUANTIDADE ATENDIDA"), 12)

    indices_obrigatorios = {
        "PEP": idx_pep,
        "MATERIAL": idx_material,
        "QTD SOLICITADA": idx_demanda,
        "STATUS": idx_status,
        "QTD ATENDIDA": idx_atendida,
    }
    faltantes = [nome for nome, indice in indices_obrigatorios.items() if indice < 0]
    if faltantes:
        return jsonify({"erro": "COLUNAS NÃO ENCONTRADAS EM VALIDAR: " + ", ".join(faltantes)}), 400

    dados = request.get_json(silent=True) or {}
    linhas_visiveis = dados.get("linhas_visiveis")
    if linhas_visiveis is None:
        processadas = list(range(len(linhas)))
    elif isinstance(linhas_visiveis, list):
        processadas = []
        vistas = set()
        for valor in linhas_visiveis:
            try:
                indice = int(valor)
            except (TypeError, ValueError):
                continue
            if 0 <= indice < len(linhas) and indice not in vistas:
                processadas.append(indice)
                vistas.add(indice)
    else:
        return jsonify({"erro": "LISTA DE LINHAS VISÍVEIS INVÁLIDA."}), 400

    # A CHAVE DA MB52 É A MESMA CHAVE EXIBIDA NA COLUNA C: MATERIAL_PEP.
    dict_saldo = {}
    for registro in mb52["raw_rows"]:
        if len(registro) <= 8:
            continue
        deposito = texto_seguro(registro[3]).upper() if len(registro) > 3 else ""
        if deposito != "CD07":
            continue
        material_mb52 = _texto_chave(registro[0])
        pep_mb52 = _texto_chave(registro[8])
        chave_mb52 = f"{material_mb52}_{pep_mb52}" if material_mb52 and pep_mb52 else ""
        if not chave_mb52:
            continue
        qtd_disp = converter_float(registro[6]) if len(registro) > 6 else 0.0
        if qtd_disp != 0:
            dict_saldo[chave_mb52] = dict_saldo.get(chave_mb52, 0.0) + qtd_disp

    parciais = list(shrpnt.get("parciais", []))
    if len(parciais) < len(linhas):
        parciais.extend([False] * (len(linhas) - len(parciais)))

    correspondencias = 0
    for indice_linha in processadas:
        linha = linhas[indice_linha]
        if len(linha) <= max(idx_status, idx_atendida, idx_pep, idx_material, idx_demanda):
            linha.extend([""] * (max(idx_status, idx_atendida, idx_pep, idx_material, idx_demanda) + 1 - len(linha)))

        material = _texto_chave(linha[idx_material])
        pep = _texto_chave(linha[idx_pep])
        qtd_sol = converter_float(linha[idx_demanda])
        qtd_atend = 0.0
        chave_busca = f"{material}_{pep}" if material and pep else ""

        if chave_busca and qtd_sol > 0:
            chaves_compativeis = [
                chave for chave in dict_saldo
                if _casa_chave(chave, chave_busca)
            ]
            qtd_disp = sum(dict_saldo[chave] for chave in chaves_compativeis)

            if qtd_disp > 0:
                correspondencias += 1
                qtd_atend = min(qtd_disp, qtd_sol)
                abater = qtd_atend
                for chave in chaves_compativeis:
                    if abater <= 0:
                        break
                    saldo_chave = dict_saldo[chave]
                    if saldo_chave > 0:
                        uso_item = min(saldo_chave, abater)
                        dict_saldo[chave] = saldo_chave - uso_item
                        abater -= uso_item

        linha[idx_atendida] = ""
        parciais[indice_linha] = False
        if not material or qtd_sol <= 0:
            linha[idx_status] = ""
        elif qtd_atend >= qtd_sol:
            linha[idx_status] = "ENCAMINHAR"
            linha[idx_atendida] = formatar_numero_exibicao(qtd_atend)
        elif qtd_atend > 0:
            linha[idx_status] = "ANALISAR"
            linha[idx_atendida] = formatar_numero_exibicao(qtd_atend)
            parciais[indice_linha] = True
        else:
            linha[idx_status] = "SEM SALDO"

    linhas, parciais, validacoes_ord, chaves_ord = _ordenar_por_status(
        linhas, parciais, shrpnt.get("validacoes"), shrpnt.get("chaves"))
    shrpnt["linhas"] = linhas
    shrpnt["parciais"] = parciais
    if validacoes_ord is not None: shrpnt["validacoes"] = validacoes_ord
    if chaves_ord is not None: shrpnt["chaves"] = chaves_ord
    shrpnt["saldo_analisado"] = True
    resumo = _resumo_saldo(
        cabecalhos,
        linhas,
        parciais,
        (idx_status, idx_atendida),
        list(range(len(linhas))),
    )
    resumo["correspondencias"] = correspondencias

    return jsonify({
        "cabecalhos": cabecalhos,
        "linhas": linhas,
        "parciais": parciais,
        "validacoes": shrpnt.get("validacoes", []),
        "validacao_inicio": shrpnt.get("validacao_inicio", -1),
        "resumo": resumo,
    })

@bp_saldo.get('/saldo_por_material')
def saldo_por_material():
    """Retorna o saldo livre do material nos depósitos CD01, CD03 e CD07.

    Usa o mesmo conceito de saldo livre aplicado na análise geral:
    quantidade livre da MB52 (coluna 6), sem atribuição a elemento PEP
    (coluna 8), agrupada pelo depósito (coluna 3).
    """
    material_informado = texto_seguro(request.args.get("material", "")).upper()
    if not material_informado:
        return jsonify({"ok": False, "erro": "INFORME O MATERIAL."}), 400

    def chave_material(valor):
        texto = texto_seguro(valor).upper()
        # Excel/SAP podem entregar o mesmo material com zeros à esquerda.
        if texto.isdigit():
            return texto.lstrip("0") or "0"
        return texto

    mb52 = ESTADO.get("mb52", {})
    raw_rows = mb52.get("raw_rows", [])
    if not raw_rows:
        return jsonify({
            "ok": False,
            "carregado": False,
            "material": material_informado,
            "erro": "EXECUTE A EXTRAÇÃO SAP MB52 PARA CONSULTAR OS SALDOS.",
        })

    chave_consulta = chave_material(material_informado)
    depositos = {"CD01": 0.0, "CD03": 0.0, "CD07": 0.0}

    for registro in raw_rows:
        if not isinstance(registro, (list, tuple)) or len(registro) <= 8:
            continue
        material_linha = chave_material(registro[0])
        deposito = texto_seguro(registro[3]).upper()
        pep = texto_seguro(registro[8])
        if material_linha != chave_consulta or deposito not in depositos:
            continue
        # Saldo vinculado a PEP não é saldo livre disponível para atendimento geral.
        if pep:
            continue
        depositos[deposito] += converter_float(registro[6])

    return jsonify({
        "ok": True,
        "carregado": True,
        "material": material_informado,
        "tipo_saldo": "LIVRE",
        "depositos": {
            deposito: formatar_numero_exibicao(saldo)
            for deposito, saldo in depositos.items()
        },
    })
