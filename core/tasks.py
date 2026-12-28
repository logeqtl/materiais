# Sistema de tarefas assíncronas: subprocess + polling
# Flask dispara subprocess Python isolado → retorna task_id → front-end faz polling /task/<id>
from __future__ import annotations
import json
import os
import subprocess
import sys
import threading
import time
import uuid
from dataclasses import dataclass, asdict
from pathlib import Path
from typing import Any, Callable, Optional
from enum import Enum

from .config import _RAIZ
from .log import get_logger, request_id_var

log = get_logger(__name__)


class TaskStatus(str, Enum):
    PENDING = "pending"
    RUNNING = "running"
    DONE = "done"
    ERROR = "error"
    CANCELLED = "cancelled"


@dataclass
class TaskResult:
    task_id: str
    status: TaskStatus
    resultado: Any = None
    erro: str | None = None
    progresso: int = 0           # 0-100
    mensagem: str = ""
    inicio: float = 0.0
    fim: float | None = None

    def to_dict(self) -> dict:
        d = asdict(self)
        d["status"] = self.status.value
        if self.fim and self.inicio:
            d["duracao_seg"] = round(self.fim - self.inicio, 1)
        return d


# Armazenamento em memória (um processo por usuário → OK)
_TAREFAS: dict[str, TaskResult] = {}
_TAREFAS_LOCK = threading.Lock()
_PROCESSOS: dict[str, subprocess.Popen] = {}
_FINALIZADORES: dict[str, Callable[[TaskResult], None]] = {}
_FINALIZANDO: dict[str, threading.Event] = {}
_CANCELADOS: set[str] = set()


def _tarefa_cancelada(task_id: str, task: TaskResult) -> bool:
    """Informa se houve pedido de cancelamento/encerramento para a tarefa."""
    with _TAREFAS_LOCK:
        return task_id in _CANCELADOS or task.status == TaskStatus.CANCELLED


def _marcar_tarefa_cancelada(task: TaskResult, motivo: str | None = None) -> None:
    task.status = TaskStatus.CANCELLED
    task.erro = motivo or task.erro or "Cancelado pelo usuário."
    task.mensagem = "Cancelado"
    if task.fim is None:
        task.fim = time.monotonic()


def _encerrar_processo(proc: subprocess.Popen | None) -> None:
    """Encerra o subprocesso e seus filhos (ex.: driver Node do Playwright)."""
    if proc is None or proc.poll() is not None:
        return
    if os.name == "nt":
        try:
            subprocess.run(
                ["taskkill", "/PID", str(proc.pid), "/T", "/F"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=10,
                check=False,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        except Exception as exc:
            log.warning("Falha ao encerrar árvore do PID %s via taskkill: %s", proc.pid, exc)
    if proc.poll() is None:
        try:
            proc.terminate()
            proc.wait(timeout=2)
        except Exception:
            try:
                proc.kill()
            except Exception:
                pass
    try:
        proc.wait(timeout=5)
    except Exception:
        pass


def _executar_finalizador(task: TaskResult) -> None:
    """Executa (uma �nica vez) o p�s-processamento associado � task."""
    # Garante que /task/<id> só retorne o estado terminal depois que o
    # finalizador terminar, mesmo que worker e polling cheguem juntos.
    with _TAREFAS_LOCK:
        callback = _FINALIZADORES.pop(task.task_id, None)
        if callback is None:
            evento_em_andamento = _FINALIZANDO.get(task.task_id)
        else:
            evento_em_andamento = None
            evento = threading.Event()
            _FINALIZANDO[task.task_id] = evento
    if callback is None:
        if evento_em_andamento is not None:
            evento_em_andamento.wait(timeout=300)
        return
    try:
        callback(task)
    except Exception as exc:
        task.status = TaskStatus.ERROR
        task.erro = f"{type(exc).__name__}: {exc}"
        task.mensagem = "Erro"
        log.exception("Task %s: falha no pós-processamento", task.task_id)
    finally:
        with _TAREFAS_LOCK:
            _FINALIZANDO.pop(task.task_id, None)
        evento.set()


def _worker(task_id: str, script_relativo: str, args: list[str], env_extra: dict | None = None,
            ativar_edge: bool = True):
    """Executa script Python como subprocess isolado."""
    task = _TAREFAS[task_id]
    with _TAREFAS_LOCK:
        cancelada = task_id in _CANCELADOS or task.status == TaskStatus.CANCELLED
        if not cancelada:
            task.status = TaskStatus.RUNNING
            task.inicio = time.monotonic()
            task.mensagem = "Iniciando..."
    if cancelada:
        _marcar_tarefa_cancelada(task)
        log.info("Task %s: cancelada antes de iniciar", task_id)
        _executar_finalizador(task)
        return

    script_path = _RAIZ / script_relativo
    if not script_path.is_file():
        if _tarefa_cancelada(task_id, task):
            _marcar_tarefa_cancelada(task)
            log.info("Task %s: cancelada antes de iniciar", task_id)
            _executar_finalizador(task)
            return
        task.status = TaskStatus.ERROR
        task.erro = f"Script não encontrado: {script_relativo}"
        task.fim = time.monotonic()
        log.error("Task %s: script não encontrado %s", task_id, script_relativo)
        _executar_finalizador(task)
        return

    # Reativa a janela do Edge pela conexão proprietária do servidor antes de
    # o subprocesso abrir a aba de automação (evita aba presa em about:blank).
    if ativar_edge:
        if _tarefa_cancelada(task_id, task):
            _marcar_tarefa_cancelada(task)
            log.info("Task %s: cancelada antes da ativação do Edge", task_id)
            _executar_finalizador(task)
            return
        try:
            from automation.edge_service import EDGE_PLAYWRIGHT, acordar_edge_para_automacao
            modo_edge = EDGE_PLAYWRIGHT.status().get("modo")
            if modo_edge not in (None, "PROPRIETARIO"):
                # Edge iniciado por outro sistema: esta conexão não controla a
                # navegação das abas; falha antes de abrir subprocesso/aba órfã.
                raise RuntimeError(
                    "O Edge dedicado em C:\\EDGE está aberto por outro sistema ou por uma execução anterior. "
                    "Feche essa janela do Edge (sem apagar C:\\EDGE) e tente novamente."
                )
            if acordar_edge_para_automacao(timeout=15):
                log.info("Task %s: Edge ativado antes da automação.", task_id)
        except RuntimeError as exc:
            if _tarefa_cancelada(task_id, task):
                _marcar_tarefa_cancelada(task)
                log.info("Task %s: cancelada durante a ativação do Edge", task_id)
                _executar_finalizador(task)
                return
            task.status = TaskStatus.ERROR
            task.erro = str(exc)
            task.mensagem = "Erro"
            task.fim = time.monotonic()
            log.error("Task %s: %s", task_id, exc)
            _executar_finalizador(task)
            return
        except Exception as exc:
            log.warning("Task %s: não foi possível pré-ativar o Edge: %s", task_id, exc)

    if _tarefa_cancelada(task_id, task):
        _marcar_tarefa_cancelada(task)
        log.info("Task %s: cancelada antes do subprocesso", task_id)
        _executar_finalizador(task)
        return

    # Preparar ambiente
    env = os.environ.copy()
    env["PYTHONPATH"] = str(_RAIZ) + os.pathsep + env.get("PYTHONPATH", "")
    env["SOLICITACAO_TASK_ID"] = task_id
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUTF8"] = "1"
    if env_extra:
        env.update(env_extra)

    # Comando: python script.py --task-id <id> [args...]
    cmd = [sys.executable, str(script_path), "--task-id", task_id] + args

    log.info("Task %s: executando %s", task_id, " ".join(cmd))

    proc = None
    try:
        proc = subprocess.Popen(
            cmd,
            cwd=str(_RAIZ),
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            env=env,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        with _TAREFAS_LOCK:
            _PROCESSOS[task_id] = proc
            cancelada_ao_iniciar = task_id in _CANCELADOS or task.status == TaskStatus.CANCELLED
        if cancelada_ao_iniciar:
            log.info("Task %s: encerrando subprocesso recém-iniciado (cancelada)", task_id)
            _encerrar_processo(proc)

        # Ler stdout/stderr em threads separadas para não travar
        stdout_lines = []
        stderr_lines = []

        def read_stream(stream, target_list, prefix):
            for line in iter(stream.readline, ""):
                if not line:
                    break
                target_list.append(line.rstrip())
                # Atualiza progresso/mensagem se o script emitir JSON especial
                if line.startswith("__TASK_PROGRESS__"):
                    try:
                        data = json.loads(line[len("__TASK_PROGRESS__"):])
                        with _TAREFAS_LOCK:
                            if task_id in _TAREFAS:
                                t = _TAREFAS[task_id]
                                t.progresso = data.get("progresso", t.progresso)
                                t.mensagem = data.get("mensagem", t.mensagem)
                    except Exception:
                        pass

        t_out = threading.Thread(target=read_stream, args=(proc.stdout, stdout_lines, "OUT"), daemon=True)
        t_err = threading.Thread(target=read_stream, args=(proc.stderr, stderr_lines, "ERR"), daemon=True)
        t_out.start()
        t_err.start()

        # Aguarda com timeout generoso (o script controla seu próprio timeout)
        returncode = proc.wait(timeout=7200)  # 2h max

        t_out.join(timeout=5)
        t_err.join(timeout=5)

        with _TAREFAS_LOCK:
            _PROCESSOS.pop(task_id, None)
            cancelada = task_id in _CANCELADOS or task.status == TaskStatus.CANCELLED

        if cancelada:
            _marcar_tarefa_cancelada(task)
            log.info("Task %s: finalizada como cancelada", task_id)
        else:
            task.fim = time.monotonic()

            # Lê o resultado estruturado emitido pelo script (se houver)
            resultado = None
            for line in reversed(stdout_lines):
                if line.startswith("__TASK_RESULT__"):
                    try:
                        resultado = json.loads(line[len("__TASK_RESULT__"):])
                    except Exception:
                        pass
                    break
            resultado_indica_erro = (
                returncode != 0
                or (isinstance(resultado, dict) and (resultado.get("ok") is False or bool(resultado.get("erro"))))
            )
            erro = None
            if resultado_indica_erro:
                if isinstance(resultado, dict):
                    erro = resultado.get("erro") or (resultado.get("mensagem") if resultado.get("ok") is False else None)
                if not erro:
                    erro = "\n".join(stderr_lines[-20:]) or f"Código de saída {returncode}"

            with _TAREFAS_LOCK:
                if task_id in _CANCELADOS or task.status == TaskStatus.CANCELLED:
                    cancelada = True
                elif not resultado_indica_erro:
                    task.status = TaskStatus.DONE
                    task.resultado = resultado if resultado is not None else {}
                    task.progresso = 100
                    task.mensagem = "Concluído"
                else:
                    task.status = TaskStatus.ERROR
                    task.erro = str(erro)
                    task.resultado = resultado
                    task.mensagem = "Erro"

            if cancelada:
                _marcar_tarefa_cancelada(task)
                log.info("Task %s: finalizada como cancelada", task_id)
            elif not resultado_indica_erro:
                log.info("Task %s: concluída em %.1fs", task_id, task.fim - task.inicio)
            else:
                log.error("Task %s: falhou (code=%d): %s", task_id, returncode, str(erro)[:500])

    except subprocess.TimeoutExpired:
        if _tarefa_cancelada(task_id, task):
            _marcar_tarefa_cancelada(task)
            log.info("Task %s: finalizada como cancelada", task_id)
        else:
            task.status = TaskStatus.ERROR
            task.erro = "Timeout (2h)"
            task.fim = time.monotonic()
            log.error("Task %s: timeout", task_id)
        _encerrar_processo(proc)
    except Exception as e:
        if _tarefa_cancelada(task_id, task):
            _marcar_tarefa_cancelada(task)
            log.info("Task %s: finalizada como cancelada", task_id)
        else:
            task.status = TaskStatus.ERROR
            task.erro = f"{type(e).__name__}: {e}"
            task.fim = time.monotonic()
            log.exception("Task %s: exceção", task_id)
    finally:
        with _TAREFAS_LOCK:
            _PROCESSOS.pop(task_id, None)
        _executar_finalizador(task)


def iniciar_tarefa(
    script_relativo: str,
    args: list[str] | None = None,
    env_extra: dict | None = None,
    finalizador: Callable[[TaskResult], None] | None = None,
    ativar_edge: bool = True,
) -> str:
    """Dispara tarefa em background, retorna task_id.

    finalizador (opcional) roda uma única vez ao final, no mesmo processo,
    podendo transformar task.resultado (ex.: ler o TEMP.xlsx gerado).
    """
    task_id = uuid.uuid4().hex[:10]
    task = TaskResult(
        task_id=task_id,
        status=TaskStatus.PENDING,
        inicio=time.monotonic(),
    )
    with _TAREFAS_LOCK:
        _TAREFAS[task_id] = task
        if finalizador is not None:
            _FINALIZADORES[task_id] = finalizador

    threading.Thread(
        target=_worker,
        args=(task_id, script_relativo, args or [], env_extra, ativar_edge),
        daemon=True,
        name=f"Task-{task_id}",
    ).start()
    return task_id


def registrar_finalizador(task_id: str, callback: Callable[[TaskResult], None]) -> None:
    """Registra um callback executado uma única vez quando a task terminar."""
    with _TAREFAS_LOCK:
        task = _TAREFAS.get(task_id)
        if task is None:
            return
        ja_terminou = task.status not in (TaskStatus.PENDING, TaskStatus.RUNNING)
        if not ja_terminou:
            _FINALIZADORES[task_id] = callback
    if ja_terminou:
        callback(task)


def processar_finalizador(task_id: str) -> TaskResult | None:
    """Se a task terminou, executa (uma vez) o pós-processamento registrado."""
    task = obter_tarefa(task_id)
    if task is None:
        return None
    if task.status in (TaskStatus.PENDING, TaskStatus.RUNNING):
        return task
    _executar_finalizador(task)
    return task


def obter_tarefa(task_id: str) -> TaskResult | None:
    with _TAREFAS_LOCK:
        return _TAREFAS.get(task_id)


def tem_tarefa_ativa() -> bool:
    """Indica se há automação em fila/execução neste processo servidor."""
    with _TAREFAS_LOCK:
        return any(
            t.status in (TaskStatus.PENDING, TaskStatus.RUNNING)
            for t in _TAREFAS.values()
        )


def cancelar_tarefa(task_id: str) -> bool:
    """Cancela a tarefa e encerra a árvore de processos do subprocesso."""
    with _TAREFAS_LOCK:
        task = _TAREFAS.get(task_id)
        if task is None or task.status not in (TaskStatus.PENDING, TaskStatus.RUNNING):
            return False
        _CANCELADOS.add(task_id)
        _marcar_tarefa_cancelada(task, "Cancelado pelo usuário.")
        proc = _PROCESSOS.get(task_id)
    if proc is not None:
        _encerrar_processo(proc)
    log.warning("Task %s: cancelada pelo usuário", task_id)
    return True


def encerrar_tarefas_ativas(motivo: str = "Encerrado pelo usuário.") -> int:
    """Cancela todas as tarefas em andamento e encerra seus subprocessos.

    Usado quando o painel/servidor é fechado ou reiniciado para não deixar
    fluxos Python (nem os drivers do Playwright) rodando sem painel.
    """
    with _TAREFAS_LOCK:
        alvos = []
        for task_id, task in _TAREFAS.items():
            if task.status in (TaskStatus.PENDING, TaskStatus.RUNNING):
                _CANCELADOS.add(task_id)
                _marcar_tarefa_cancelada(task, motivo)
                alvos.append((task_id, _PROCESSOS.get(task_id)))
    for task_id, proc in alvos:
        if proc is not None:
            _encerrar_processo(proc)
        log.warning("Task %s: encerrada (%s)", task_id, motivo)
    return len(alvos)


def limpar_tarefas_antigas(max_idade_seg: int = 3600, max_qtd: int = 100):
    """Remove tarefas antigas (chamar periodicamente)."""
    agora = time.monotonic()
    with _TAREFAS_LOCK:
        ids_remover = [
            tid for tid, t in _TAREFAS.items()
            if t.fim and (agora - t.fim) > max_idade_seg
        ]
        # Mantém só as mais recentes se exceder max_qtd
        if len(_TAREFAS) > max_qtd:
            ordenadas = sorted(_TAREFAS.items(), key=lambda x: x[1].inicio, reverse=True)
            for tid, _ in ordenadas[max_qtd:]:
                if tid not in ids_remover:
                    ids_remover.append(tid)
        for tid in ids_remover:
            _TAREFAS.pop(tid, None)
            _CANCELADOS.discard(tid)