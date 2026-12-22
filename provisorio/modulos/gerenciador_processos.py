"""Cancelamento cooperativo por requisição; não encerra o servidor nem o Edge."""
import contextvars
import threading
import subprocess
import time
import logging
from copy import deepcopy
from functools import wraps
from flask import request, jsonify

class Cancelado(BaseException):
    pass

atual = contextvars.ContextVar('operacao_cancelavel', default=None)
trava = threading.Lock()
ativos = {}

# Somente rotas com pontos de interrupção e tratamento de estado.
ROTAS = {'/mb52_fiori', '/cn52n_fiori', '/analise_saldo_livre', '/analise_saldo_pep',
         '/shrpnt/enviar', '/ajustes_reserva/ajustar', '/atualizar_onedrive', '/fila/importar'}

def verificar():
    evento = atual.get()
    if evento is not None and evento.is_set():
        raise Cancelado('Operação cancelada pelo usuário.')

def executar_subprocesso(args, *, timeout, **kwargs):
    verificar()
    with subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.PIPE, **kwargs) as proc:
        inicio = time.monotonic()
        try:
            while True:
                verificar()
                restante = timeout - (time.monotonic() - inicio)
                if restante <= 0:
                    raise subprocess.TimeoutExpired(args, timeout)
                try:
                    out, err = proc.communicate(timeout=min(.2, restante))
                    verificar()
                    return subprocess.CompletedProcess(args, proc.returncode, out, err)
                except subprocess.TimeoutExpired:
                    continue
        except BaseException:
            if proc.poll() is None:
                proc.kill()
            proc.communicate()
            raise

def configurar_cancelamento(app):
    from .estado import ESTADO
    from .mod_atendimento import FILA
    @app.post('/__local/cancelar')
    def cancelar():
        identificador = (request.get_json(silent=True) or {}).get('id')
        if not isinstance(identificador, str):
            return jsonify(erro='Identificador inválido.'), 400
        with trava:
            evento = ativos.get(identificador)
            if evento is None:
                return jsonify(ativo=False)
            evento.set()
        return jsonify(ativo=True)

    def envolver(view):
        @wraps(view)
        def executar(*args, **kwargs):
            identificador = request.headers.get('X-Operacao')
            if not identificador:
                return view(*args, **kwargs)
            evento = threading.Event()
            with trava:
                ativos[identificador] = evento
            token = atual.set(evento)
            anterior = None
            fila_anterior = None
            try:
                # Copia somente tabelas que a operação pode alterar.
                chaves = {'/mb52_fiori': ('mb52','shrpnt'), '/cn52n_fiori': ('cn52n','shrpnt'),
                          '/analise_saldo_livre': ('shrpnt',), '/analise_saldo_pep': ('shrpnt',),
                          '/fila/importar': ('shrpnt',)}.get(request.path, ())
                anterior = {k: deepcopy(ESTADO[k]) for k in chaves}
                if request.path == "/fila/importar":
                    fila_anterior = deepcopy(FILA)
                verificar()
                resposta = view(*args, **kwargs)
                with trava:
                    verificar()
                    ativos.pop(identificador, None)
                return resposta
            except Cancelado:
                if anterior is not None:
                    ESTADO.update(anterior)
                if fila_anterior is not None:
                    FILA.clear()
                    FILA.update(fila_anterior)
                logging.getLogger(__name__).warning('Cancelamento confirmado: %s', request.path)
                return jsonify(cancelado=True, erro='Processamento cancelado. Confira eventuais alterações externas.'), 409
            finally:
                atual.reset(token)
                with trava:
                    ativos.pop(identificador, None)
        return executar
    for regra in app.url_map.iter_rules():
        if regra.rule in ROTAS and 'POST' in regra.methods:
            app.view_functions[regra.endpoint] = envolver(app.view_functions[regra.endpoint])
