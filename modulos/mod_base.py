# -*- coding: utf-8 -*-
import os
from datetime import datetime
from flask import Blueprint, jsonify
from .estado import ESTADO
from .agenda import ARQUIVO_AGENDA, carregar_agenda

bp_base = Blueprint('bp_base', __name__)

@bp_base.route('/dados_base', methods=['GET'])
def obter_base():
    return jsonify(ESTADO["base"])

@bp_base.route('/agenda_atendimento', methods=['GET'])
def obter_agenda_atendimento():
    """Relê a agenda JSON em cada chamada, sem reiniciar o servidor."""
    try:
        dados = carregar_agenda()
        dados["arquivo_modificado"] = datetime.fromtimestamp(
            os.path.getmtime(ARQUIVO_AGENDA)
        ).strftime("%d/%m/%Y %H:%M")
        resposta = jsonify(dados)
        resposta.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
        resposta.headers["Pragma"] = "no-cache"
        return resposta
    except (FileNotFoundError, ValueError, OSError) as erro:
        return jsonify({"erro": str(erro)}), 500
