"""Fila diária, lote ativo e histórico de atendimento."""
from modulos.gerenciador_processos import verificar as _verificar_cancelamento
import hashlib
import json
import os
import sqlite3
from collections import Counter
from contextlib import closing
from datetime import date, datetime
from pathlib import Path
from threading import RLock
from uuid import uuid4

from flask import Blueprint, g, jsonify, request
from .agenda import carregar_agenda
from .estado import ESTADO, localizar_coluna, normalizar_texto, texto_seguro
from . import mod_shrpnt as sp

bp_atendimento = Blueprint("atendimento", __name__)
RAIZ = Path(__file__).resolve().parents[1]
VERSAO_ATENDIMENTO = "solicitacao-materiais-2026.12.17-playwright-edge-17"
BANCO = RAIZ / "historico" / "atendimentos.sqlite3"
SEMANA = ("SEG", "TER", "QUA", "QUI", "SEX", "SAB", "DOM")
FILA = {}
TRAVA = RLock()
revisao = uuid4().hex


def configurar_sessao(app):
    # Os módulos originais compartilham uma sessão SAP/Excel e editam por índice.
    @app.before_request
    def proteger_estado():
        if request.path == "/__local/cancelar":
            return
        if request.method == "POST" or request.path in ("/atendimento/estado", "/fila", "/historico"):
            TRAVA.acquire()
            g.trava_atendimento = True
        if request.method == "POST" and request.headers.get("X-Revisao", revisao) != revisao:
            return jsonify(erro="Os dados mudaram em outra janela. Recarregue a página antes de continuar."), 409

    @app.after_request
    def identificar_revisao(resposta):
        global revisao
        if request.path == "/__local/cancelar":
            return resposta
        if request.method == "POST" and resposta.status_code < 300 and request.path != "/fila/importar":
            revisao = uuid4().hex
            if request.path in ("/editar_celula", "/editar_celulas", "/analise_saldo_livre",
                                "/analise_saldo_pep", "/cn52n_fiori"):
                modulo = (request.get_json(silent=True) or {}).get("modulo", "SHRPNT")
                if modulo.upper() == "SHRPNT":
                    ESTADO["shrpnt"]["alterado"] = True
                    ESTADO["shrpnt"]["atualizado_em"] = datetime.now().astimezone().isoformat(timespec="seconds")
        resposta.headers["X-Revisao"] = revisao
        if request.path.startswith(("/fila", "/historico", "/atendimento")):
            resposta.headers["Cache-Control"] = "no-store"
        return resposta

    @app.teardown_request
    def liberar_estado(erro):
        if g.pop("trava_atendimento", False):
            TRAVA.release()

    @app.errorhandler(sqlite3.Error)
    @app.errorhandler(OSError)
    def falha_arquivo(erro):
        return jsonify(erro=f"Falha no acesso ao arquivo: {erro}"), 500


def conectar():
    BANCO.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(BANCO, timeout=15)
    db.row_factory = sqlite3.Row
    colunas = {r["name"] for r in db.execute("PRAGMA table_info(atendimento)")}
    if not colunas:
        db.execute("""CREATE TABLE atendimento (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            demanda_id TEXT NOT NULL, ordem INTEGER NOT NULL,
            dia TEXT NOT NULL, chave TEXT NOT NULL, salvo_em TEXT NOT NULL,
            area TEXT NOT NULL, cabecalhos TEXT NOT NULL, linha TEXT NOT NULL,
            validacoes TEXT NOT NULL DEFAULT '[]', snapshot TEXT NOT NULL DEFAULT '{}',
            UNIQUE(demanda_id, chave))""")
    elif "demanda_id" not in colunas:
        db.execute("ALTER TABLE atendimento RENAME TO atendimento_legado")
        db.execute("""CREATE TABLE atendimento (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            demanda_id TEXT NOT NULL, ordem INTEGER NOT NULL,
            dia TEXT NOT NULL, chave TEXT NOT NULL, salvo_em TEXT NOT NULL,
            area TEXT NOT NULL, cabecalhos TEXT NOT NULL, linha TEXT NOT NULL,
            validacoes TEXT NOT NULL DEFAULT '[]', snapshot TEXT NOT NULL DEFAULT '{}',
            UNIQUE(demanda_id, chave))""")
        grupos = {}
        for r in db.execute("SELECT rowid AS ordem_antiga,* FROM atendimento_legado ORDER BY rowid"):
            _verificar_cancelamento()
            demanda_id = "LEGADO:" + r["salvo_em"]
            ordem = grupos.get(demanda_id, 0)
            grupos[demanda_id] = ordem + 1
            db.execute("""INSERT INTO atendimento
                (demanda_id,ordem,dia,chave,salvo_em,area,cabecalhos,linha)
                VALUES (?,?,?,?,?,?,?,?)""",
                (demanda_id,ordem,r["dia"],r["chave"],r["salvo_em"],r["area"],r["cabecalhos"],r["linha"]))
        db.execute("DROP TABLE atendimento_legado")
    else:
        if "ordem" not in colunas:
            db.execute("ALTER TABLE atendimento ADD COLUMN ordem INTEGER NOT NULL DEFAULT 0")
        if "validacoes" not in colunas:
            db.execute("ALTER TABLE atendimento ADD COLUMN validacoes TEXT NOT NULL DEFAULT '[]'")
        if "snapshot" not in colunas:
            db.execute("ALTER TABLE atendimento ADD COLUMN snapshot TEXT NOT NULL DEFAULT '{}'")
    return db


def chaves_salvas():
    with closing(conectar()) as db:
        return {r[0] for r in db.execute("SELECT DISTINCT chave FROM atendimento")}


def identificar(dados):
    fonte = "MANUAL_" + normalizar_texto(dados["area"]).replace(" ", "_")
    cab = dados["cabecalhos"]
    idx = sp._indice_campo_export(cab, ("ID SHAREPOINT", "ID"))
    chaves, ocorrencias = [], Counter()
    for linha in dados["linhas"]:
        _verificar_cancelamento()
        identificador = texto_seguro(linha[idx]) if idx >= 0 else ""
        if identificador:
            chave = f"{fonte}:id:{identificador}"
            if ocorrencias[chave]:
                raise ValueError(f"ID {identificador} duplicado na consulta de {dados['area']}. Confira a origem.")
        else:
            valores = sorted((normalizar_texto(c), texto_seguro(v)) for c, v in zip(cab, linha)
                             if normalizar_texto(c) not in ("STATUS", "QTD ATENDIDA"))
            digest = hashlib.sha256(json.dumps(valores, ensure_ascii=False).encode()).hexdigest()
            chave = f"{fonte}:linha:{digest}"
        ocorrencias[chave] += 1
        chaves.append(f"{chave}:{ocorrencias[chave]}")
    return chaves


def iniciar_lote(dados):
    if "chaves" not in dados:
        dados["chaves"] = identificar(dados)
    dados["atualizado_em"] = datetime.now().astimezone().isoformat(timespec="seconds")
    ESTADO["shrpnt"] = dados


@bp_atendimento.get("/versao_atendimento")
def versao():
    return jsonify(versao=VERSAO_ATENDIMENTO, raiz=os.path.normcase(str(RAIZ)))


@bp_atendimento.get("/atendimento/estado")
def estado():
    return jsonify({k: {campo: v for campo, v in tabela.items() if campo != "raw_rows"}
                    for k, tabela in ESTADO.items()})


@bp_atendimento.post("/atendimento/limpar")
def limpar():
    modulo = str((request.get_json(silent=True) or {}).get("modulo", "")).strip().lower()
    if modulo == "ajustes":
        modulo = "ajustes_reserva"
    if modulo not in ESTADO:
        return jsonify(erro="Módulo inválido."), 400
    if modulo == "shrpnt":
        # Limpa o lote atual preservando a estrutura esperada pela interface.
        # A área é zerada deliberadamente: o usuário seleciona a área novamente.
        dados = {
            "area": "", "dias": "", "cabecalhos": [], "linhas": [],
            "parciais": [], "validacoes": [], "validacao_inicio": -1,
            "chaves": [], "alterado": False, "manual": False,
            "saldo_analisado": False,
        }
        iniciar_lote(dados)
    elif modulo == "mb52":
        ESTADO[modulo] = {"cabecalhos": [], "linhas": [], "raw_rows": []}
    elif modulo == "ajustes_reserva":
        ESTADO[modulo] = {
            "cabecalhos": [
                "MATERIAL", "DESCRICAO", "QTD SOLICITADA", "RESERVA",
                "ITEM RESERVA", "QTD RESERVA", "DEPOSITO", "LOTE",
                "RECEBEDOR", "PT DESCARGA", "DT NECESSIDADE",
            ],
            "linhas": [],
            "validacoes": [],
            "validacao_inicio": 7,
            "qtd_reserva_ativa": False,
        }
    else:
        ESTADO[modulo] = {"cabecalhos": [], "linhas": [], "parciais": []}
    return jsonify(ok=True, modulo=modulo)


def importar_fila(hoje, agenda):
    codigo = SEMANA[hoje.weekday()]
    blocos = [area for d in agenda["dias"] if normalizar_texto(d["codigo"]) == codigo
              for area in d.get("areas", [])]
    fontes, falhas, cards = {}, {}, []
    for bloco in blocos:
        _verificar_cancelamento()
        area = bloco["area"]
        arquivo = sp.arquivo_da_area(area)
        card = dict(bloco, cabecalhos=[], linhas=[], chaves=[])
        try:
            if arquivo not in fontes and arquivo not in falhas:
                try:
                    fontes[arquivo] = sp.ler_iqy(arquivo)
                except Exception as erro:
                    falhas[arquivo] = str(erro)
            if arquivo in falhas:
                raise ValueError(falhas[arquivo])
            if area not in ("SUBESTAÇÃO", "LD", "AUTOMAÇÃO AT", "AUT. AT", "MANUTENÇÃO AT", "AUT. REGIONAIS"):
                raise ValueError(f"A área {area} não tem consulta configurada.")
            dados = sp.filtrar_demandas(fontes[arquivo], area, codigo, bloco.get("itens", []))
            card.update(dados, chaves=identificar(dados))
        except Exception as erro:
            card["erro"] = str(erro)
        cards.append(card)
    return dict(data=hoje.isoformat(), codigo=codigo, versao=uuid4().hex, cards=cards)


def fila_visivel():
    salvas = chaves_salvas()
    cards = []
    for card in FILA["cards"]:
        _verificar_cancelamento()
        itens = [{"chave": k, "valores": v} for k, v in zip(card["chaves"], card["linhas"]) if k not in salvas]
        cards.append({**{k: v for k, v in card.items() if k not in ("linhas", "chaves", "parciais")},
                      "linhas": itens})
    return dict(FILA, cards=cards)


@bp_atendimento.get("/fila")
@bp_atendimento.post("/fila/importar")
def fila():
    hoje = date.today()
    if FILA.get("data") != hoje.isoformat() or request.method == "POST":
        try:
            dados = importar_fila(hoje, carregar_agenda())
        except ValueError as erro:
            return jsonify(erro=str(erro)), 400
        FILA.update(dados)
    return jsonify(fila_visivel())


@bp_atendimento.post("/fila/encaminhar")
def encaminhar():
    dados = request.get_json(silent=True) or {}
    if dados.get("versao") != FILA.get("versao") or FILA.get("data") != date.today().isoformat():
        return jsonify(erro="A fila foi atualizada. Abra a fila novamente."), 409
    card = next((c for c in FILA["cards"] if c["area"] == dados.get("area")), None)
    if not card or card.get("erro"):
        return jsonify(erro="Área indisponível."), 400
    selecao = dados.get("chaves")
    if not isinstance(selecao, list) or not selecao or not all(isinstance(k, str) for k in selecao):
        return jsonify(erro="Selecione pelo menos uma linha do card."), 400
    chaves = set(selecao)
    if not chaves <= set(card["chaves"]) or chaves & chaves_salvas():
        return jsonify(erro="A seleção contém linhas indisponíveis. Atualize a fila."), 409
    lote = {k: card[k] for k in ("area", "dias", "cabecalhos")}
    indices = [i for i, k in enumerate(card["chaves"]) if k in chaves]
    lote.update(chaves=[card["chaves"][i] for i in indices],
                linhas=[list(card["linhas"][i]) for i in indices], parciais=[False] * len(indices))
    iniciar_lote(lote)
    return jsonify(lote)


def desfecho(status):
    s = normalizar_texto(status)
    if s.startswith("ENCAMINH"):
        return "e"
    if s == "ANALISAR":
        return "g"
    if s == "SEM SALDO":
        return "s"
    if s.startswith("CANCELAD"):
        return "c"
    return "g"


@bp_atendimento.post("/historico/salvar")
def salvar():
    lote = ESTADO["shrpnt"]
    cab, linhas = lote.get("cabecalhos", []), lote.get("linhas", [])
    chaves = lote.get("chaves", [])
    if not cab or not linhas or len(chaves) != len(linhas):
        return jsonify(erro="NÃO HÁ LINHAS VÁLIDAS PARA SALVAR."), 400
    campos_ignorar = {"AREA", "VALIDOU", "STATUS", "QTD ATENDIDA"}
    indices_preenchidos = [
        i for i, linha in enumerate(linhas)
        if any(
            j < len(linha) and texto_seguro(linha[j]).strip()
            and normalizar_texto(cab[j]).replace("?", "") not in campos_ignorar
            for j in range(len(cab))
        )
    ]
    if not indices_preenchidos:
        return jsonify(erro="PREENCHA PELO MENOS UMA LINHA ANTES DE SALVAR."), 400
    agora = datetime.now().astimezone().isoformat(timespec="seconds")
    demanda_id = uuid4().hex
    dia = agora[:10]
    cab_json = json.dumps(cab, ensure_ascii=False)
    validacoes = lote.get("validacoes", [])
    snapshot = {k: v for k, v in lote.items()
                if k not in ("linhas", "chaves", "validacoes", "raw_rows")}
    snapshot_json = json.dumps(snapshot, ensure_ascii=False)
    registros = [
        (demanda_id, ordem, dia, chaves[indice], agora, lote.get("area", ""), cab_json,
         json.dumps(linhas[indice], ensure_ascii=False),
         json.dumps(validacoes[indice] if indice < len(validacoes) else [], ensure_ascii=False),
         snapshot_json)
        for ordem, indice in enumerate(indices_preenchidos)
    ]
    with closing(conectar()) as db, db:
        db.executemany("""INSERT INTO atendimento
            (demanda_id,ordem,dia,chave,salvo_em,area,cabecalhos,linha,validacoes,snapshot)
            VALUES (?,?,?,?,?,?,?,?,?,?)""", registros)
    # Após o commit do histórico, reinicia a grade com a mesma área e uma linha vazia.
    area = lote.get("area", "")
    linha_vazia = [""] * len(cab)
    area_por_nome = {
        "SUBESTAÇÃO": "SUBESTACAO",
        "LD": "LINHAS",
        "AUTOMAÇÃO AT": "AUTOMACAO",
        "AUT. AT": "AUTOMACAO",
        "MANUTENÇÃO AT": "MANUTENÇÃO",
        "AUT. REGIONAIS": "AUTOMAÇÃO",
    }
    for indice, titulo in enumerate(cab):
        _verificar_cancelamento()
        coluna = normalizar_texto(titulo).replace(" ", "").replace("?", "")
        if coluna == "VALIDOU":
            linha_vazia[indice] = "NÃO"
        elif coluna == "AREA":
            linha_vazia[indice] = area_por_nome.get(area, "")
    novo_lote = {
        "area": area,
        "dias": "",
        "cabecalhos": cab,
        "linhas": [linha_vazia],
        "parciais": [False],
        "validacoes": [[]],
        "validacao_inicio": -1,
        "manual": True,
        "alterado": False,
        "saldo_analisado": False,
    }
    iniciar_lote(novo_lote)
    return jsonify(salvas=len(registros), pendentes=0, salvo_em=agora,
                   demanda_id=demanda_id, tabela_limpa=True)


@bp_atendimento.get("/historico")
def historico():
    campos = {
        "id": ("ID SHAREPOINT", "ID"), "material": ("MATERIAL",),
        "descricao": ("DESCRIÇÃO", "TEXTO MATERIAL", "DESCRIÇÃO MATERIAL", "DESCRIÇÃO DO MATERIAL"),
        "reserva": ("RESERVA",), "item": ("ITEM RESERVA", "ITEM DA RESERVA", "ITEM"),
        "pep": ("PEP", "ELEMENTO PEP"), "obra": ("DESCRICAO OBRA / PEP", "DESCRIÇÃO OBRA / PEP", "DESCRICAO OBRA/ PEP", "DESCRIÇÃO OBRA/ PEP"), "solicitada": ("QTD SOLICITADA", "QUANTIDADE SOLICITADA"),
        "atendida": ("QTD ATENDIDA", "QUANTIDADE ATENDIDA"), "status": ("STATUS",)
    }
    indices_por_cabecalho, registros = {}, []
    with closing(conectar()) as db:
        for r in db.execute("SELECT * FROM atendimento ORDER BY dia, salvo_em, area, demanda_id, ordem"):
            _verificar_cancelamento()
            cab = r["cabecalhos"]
            if cab not in indices_por_cabecalho:
                titulos = json.loads(cab)
                indices_por_cabecalho[cab] = (titulos, {k: sp._indice_campo_export(titulos, aliases)
                                                         for k, aliases in campos.items()})
            titulos, indices = indices_por_cabecalho[cab]
            linha = json.loads(r["linha"])
            registro = {k: texto_seguro(linha[i]) if 0 <= i < len(linha) else ""
                        for k, i in indices.items()}
            registro.update(data=r["dia"], hora=r["salvo_em"], area=r["area"],
                            resultado=desfecho(registro["status"]), demanda_id=r["demanda_id"],
                            ordem=r["ordem"], cabecalhos=titulos, linha=linha,
                            validacoes=json.loads(r["validacoes"] or "[]"))
            registros.append(registro)
    return jsonify(registros=registros, hoje=date.today().isoformat())


@bp_atendimento.post("/historico/carregar")
def carregar_demanda():
    demanda_id = texto_seguro((request.get_json(silent=True) or {}).get("demanda_id")).strip()
    if not demanda_id:
        return jsonify(erro="DEMANDA NÃO INFORMADA."), 400
    with closing(conectar()) as db:
        registros = db.execute(
            "SELECT * FROM atendimento WHERE demanda_id=? ORDER BY ordem,id", (demanda_id,)
        ).fetchall()
    if not registros:
        return jsonify(erro="A DEMANDA SELECIONADA NÃO FOI ENCONTRADA."), 404
    primeiro = registros[0]
    snapshot = json.loads(primeiro["snapshot"] or "{}")
    estado = {
        **snapshot,
        "area": primeiro["area"],
        "cabecalhos": json.loads(primeiro["cabecalhos"]),
        "linhas": [json.loads(r["linha"]) for r in registros],
        "chaves": [r["chave"] for r in registros],
        "validacoes": [json.loads(r["validacoes"] or "[]") for r in registros],
        "parciais": snapshot.get("parciais", [False] * len(registros)),
        "manual": True,
        "alterado": False,
        "salvo_em": primeiro["salvo_em"],
        "saldo_analisado": True,
    }
    ESTADO["shrpnt"] = estado
    return jsonify(ok=True, linhas=len(registros), area=primeiro["area"], salvo_em=primeiro["salvo_em"])
