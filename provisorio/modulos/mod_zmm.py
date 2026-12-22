# -*- coding: utf-8 -*-
from flask import Blueprint, jsonify
from .estado import ESTADO

bp_zmm = Blueprint('bp_zmm', __name__)

@bp_zmm.route('/dados_zmm', methods=['GET'])
def obter_zmm():
    return jsonify(ESTADO["zmm"])
