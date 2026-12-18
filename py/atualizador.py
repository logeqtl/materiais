# -*- coding: utf-8 -*-
"""Aplicador incremental e transacional de atualizações do SOLICITAÇÃO DE MATERIAIS."""
import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from datetime import datetime
from pathlib import Path
from urllib.request import Request, urlopen

RAIZ = Path(__file__).resolve().parents[1]
REPOSITORIO = "logeqtl/materiais"
BRANCH = "main"
VERSAO_FILE = RAIZ / "atualizador" / "versao.json"
LOG_FILE = RAIZ / "log" / "atualizador.log"
COMPONENTES_BLOQUEADOS = {
    ".git", ".github", "atualizacoes", "bootstrap",
    "dados", "json", "historico", "atd", "iqy", "log",
    "backup", "backups", "atualizador", "node_modules",
    ".venv", "venv", "__pycache__", "dist", "build",
}
ARQUIVOS_BLOQUEADOS = {
    ".gitignore", "README.md", "README_PUBLICACAO.md",
    "py/mro.py",
}
EXTENSOES_BLOQUEADAS = {
    ".csv", ".xlsx", ".xls", ".xlsm", ".sqlite", ".sqlite3",
    ".db", ".log", ".pyc", ".pyo", ".token", ".key", ".pem",
}
NOMES_BLOQUEADOS = {".env", "credentials.json", "token.json"}


def registrar(mensagem):
    linha = f"{datetime.now():%Y-%m-%d %H:%M:%S} | {mensagem}"
    try:
        LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
        with LOG_FILE.open("a", encoding="utf-8") as f:
            f.write(linha + "\n")
    except OSError:
        pass


def caminho_seguro(relativo):
    if not isinstance(relativo, str) or not relativo or "\\" in relativo:
        raise ValueError("Caminho inválido.")
    p = Path(relativo)
    if p.is_absolute() or any(x in ("", ".", "..") for x in p.parts):
        raise ValueError("Tentativa de sair da pasta do aplicativo.")
    normalizado = p.as_posix()
    if normalizado in ARQUIVOS_BLOQUEADOS:
        raise ValueError("Arquivo local protegido.")
    if any(parte in COMPONENTES_BLOQUEADOS for parte in p.parts):
        raise ValueError(f"Área local ou de infraestrutura protegida: {normalizado}")
    if any(parte.startswith(".") for parte in p.parts):
        raise ValueError(f"Arquivos ocultos não são distribuídos: {normalizado}")
    nome = p.name.lower()
    if nome in NOMES_BLOQUEADOS or nome.startswith(".env."):
        raise ValueError(f"Arquivo de credencial protegido: {normalizado}")
    if p.suffix.lower() in EXTENSOES_BLOQUEADAS:
        raise ValueError(f"Arquivo de dados locais protegido: {normalizado}")
    for parte in p.parts:
        if parte.rstrip(" .") != parte or any(c in parte for c in '<>:"|?*'):
            raise ValueError(f"Nome de arquivo inválido no Windows: {normalizado}")
        reservado = parte.split(".")[0].upper()
        if reservado in {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)), *(f"LPT{i}" for i in range(1, 10))}:
            raise ValueError(f"Nome reservado no Windows: {normalizado}")
    return p


def sha256_bytes(dados):
    return hashlib.sha256(dados).hexdigest()


def baixar(url, limite=50 * 1024 * 1024):
    req = Request(url, headers={"User-Agent": "SolicitacaoMateriais-Updater/1.0"})
    with urlopen(req, timeout=30) as resposta:
        dados = resposta.read(limite + 1)
    if len(dados) > limite:
        raise ValueError("Arquivo remoto excede o limite de 50 MB.")
    return dados


def aguardar_encerramento(pid, timeout=90):
    """Aguarda o processo Flask sair, com espera nativa compatível com Windows."""
    if pid <= 0:
        return
    limite = time.monotonic() + timeout
    if os.name == "nt":
        import ctypes
        from ctypes import wintypes
        PROCESS_SYNCHRONIZE = 0x00100000
        WAIT_OBJECT_0 = 0x00000000
        WAIT_TIMEOUT = 0x00000102
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        kernel32.OpenProcess.restype = wintypes.HANDLE
        kernel32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
        kernel32.WaitForSingleObject.restype = wintypes.DWORD
        kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
        kernel32.CloseHandle.restype = wintypes.BOOL
        handle = kernel32.OpenProcess(PROCESS_SYNCHRONIZE, False, pid)
        if not handle:
            # Se o processo já encerrou entre a resposta HTTP e esta abertura,
            # OpenProcess pode falhar com ERROR_INVALID_PARAMETER (87).
            erro = ctypes.get_last_error()
            if erro == 87:
                return
            raise OSError(erro, "Não foi possível aguardar o encerramento do servidor.")
        try:
            restante = max(0, int((limite - time.monotonic()) * 1000))
            resultado = kernel32.WaitForSingleObject(handle, restante)
            if resultado == WAIT_OBJECT_0:
                return
            if resultado == WAIT_TIMEOUT:
                raise TimeoutError("O painel não encerrou no tempo esperado. Nenhum arquivo foi substituído.")
            raise OSError(ctypes.get_last_error(), "Falha ao aguardar o processo do painel.")
        finally:
            kernel32.CloseHandle(handle)
    else:
        while time.monotonic() < limite:
            try:
                os.kill(pid, 0)
            except OSError:
                return
            time.sleep(0.25)
        raise TimeoutError("O painel não encerrou no tempo esperado. Nenhum arquivo foi substituído.")


def ler_manifesto(url):
    dados = json.loads(baixar(url, limite=1_000_000).decode("utf-8-sig"))
    if not isinstance(dados, dict) or not isinstance(dados.get("files"), list):
        raise ValueError("Manifesto inválido.")
    versao = str(dados.get("version", ""))
    if not re.fullmatch(r"\d+\.\d+\.\d+", versao):
        raise ValueError("Versão do manifesto inválida.")
    prefixo = f"https://raw.githubusercontent.com/{REPOSITORIO}/{BRANCH}/"
    itens, vistos = [], set()
    for item in dados["files"]:
        destino = caminho_seguro(item.get("path"))
        relativo = destino.as_posix()
        if relativo in vistos:
            raise ValueError(f"Arquivo duplicado: {relativo}")
        vistos.add(relativo)
        origem = item.get("source", "")
        origem_rel = caminho_seguro(origem)
        if origem_rel.as_posix() != relativo:
            raise ValueError(f"Origem não permitida: {relativo}")
        destino_local = (RAIZ / destino).resolve()
        if not destino_local.is_relative_to(RAIZ.resolve()):
            raise ValueError(f"O destino sai da pasta do aplicativo: {relativo}")
        hash_esperado = str(item.get("sha256", "")).lower()
        if len(hash_esperado) != 64 or any(c not in "0123456789abcdef" for c in hash_esperado):
            raise ValueError(f"Hash inválido: {relativo}")
        url_arquivo = prefixo + origem
        dados_local = destino_local.read_bytes() if destino_local.is_file() else None
        if dados_local is None or sha256_bytes(dados_local) != hash_esperado:
            itens.append((destino, url_arquivo, hash_esperado, int(item.get("size", 0) or 0)))
    return versao, itens


def mostrar_erro(mensagem):
    if os.name == "nt":
        try:
            import ctypes
            ctypes.windll.user32.MessageBoxW(0, mensagem, "SOLICITAÇÃO DE MATERIAIS — ATUALIZAÇÃO", 0x10)
        except Exception:
            pass


def aplicar(versao, itens, reiniciar):
    if not itens:
        registrar(f"Nenhum arquivo precisa ser atualizado. Versão {versao}.")
        return

    carimbo = datetime.now().strftime("%Y%m%d_%H%M%S")
    pasta_backup = RAIZ / "backup" / "atualizacao" / carimbo
    pasta_stage = Path(tempfile.mkdtemp(prefix="materiais_update_", dir=str(RAIZ)))
    backups, novos = [], []
    try:
        # Primeiro baixa e valida todos os arquivos. Nada é substituído nesta fase.
        preparados = []
        for destino_rel, url, hash_esperado, tamanho_esperado in itens:
            conteudo = baixar(url)
            if sha256_bytes(conteudo) != hash_esperado:
                raise ValueError(f"Falha na conferência SHA-256 de {destino_rel.as_posix()}.")
            if tamanho_esperado and len(conteudo) != tamanho_esperado:
                raise ValueError(f"Tamanho inesperado em {destino_rel.as_posix()}.")
            staged = pasta_stage / destino_rel
            staged.parent.mkdir(parents=True, exist_ok=True)
            staged.write_bytes(conteudo)
            preparados.append((destino_rel, staged))

        # Depois de validar o lote completo, faz backup e substitui atomicamente.
        for destino_rel, staged in preparados:
            destino = RAIZ / destino_rel
            destino.parent.mkdir(parents=True, exist_ok=True)
            if destino.exists():
                backup = pasta_backup / destino_rel
                backup.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(destino, backup)
                backups.append((destino, backup))
            else:
                novos.append(destino)
            os.replace(staged, destino)

        VERSAO_FILE.parent.mkdir(parents=True, exist_ok=True)
        versao_tmp = VERSAO_FILE.with_suffix(".json.tmp")
        versao_tmp.write_text(
            json.dumps({"versao": versao, "atualizado_em": datetime.now().isoformat(timespec="seconds")}, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        os.replace(versao_tmp, VERSAO_FILE)
        registrar(f"Atualização {versao} aplicada: {len(preparados)} arquivo(s). Backup: {pasta_backup if backups else 'não necessário'}")

        # Mantém somente os cinco backups mais recentes.
        raiz_backups = RAIZ / "backup" / "atualizacao"
        if raiz_backups.exists():
            pastas = sorted((p for p in raiz_backups.iterdir() if p.is_dir()), key=lambda p: p.name, reverse=True)
            for antiga in pastas[5:]:
                shutil.rmtree(antiga, ignore_errors=True)
    except Exception:
        registrar("Falha durante a aplicação. Iniciando reversão.")
        for destino in reversed(novos):
            try:
                destino.unlink(missing_ok=True)
            except OSError:
                pass
        for destino, backup in reversed(backups):
            try:
                destino.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(backup, destino)
            except OSError as erro:
                registrar(f"ERRO na reversão de {destino}: {erro}")
        raise
    finally:
        shutil.rmtree(pasta_stage, ignore_errors=True)

    if reiniciar:
        vbs = RAIZ / "solicitar.vbs"
        if vbs.is_file() and os.name == "nt":
            subprocess.Popen(["wscript.exe", str(vbs)], cwd=str(RAIZ), stdin=subprocess.DEVNULL,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                             creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), close_fds=True)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--wait-pid", type=int, default=0)
    parser.add_argument("--manifest-url", default=f"https://raw.githubusercontent.com/{REPOSITORIO}/{BRANCH}/atualizacoes/manifest.json")
    parser.add_argument("--restart", action="store_true")
    args = parser.parse_args()
    try:
        registrar("Atualizador iniciado.")
        aguardar_encerramento(args.wait_pid)
        versao, itens = ler_manifesto(args.manifest_url)
        if not itens:
            registrar("Nenhuma diferença detectada; reiniciando sem alterações.")
            if args.restart and os.name == "nt":
                vbs = RAIZ / "solicitar.vbs"
                subprocess.Popen(["wscript.exe", str(vbs)], cwd=str(RAIZ), creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            return 0
        aplicar(versao, itens, args.restart)
        return 0
    except Exception as erro:
        registrar(f"ATUALIZAÇÃO CANCELADA: {type(erro).__name__}: {erro}")
        mostrar_erro(f"A atualização não foi concluída. Nenhum dado local foi alterado.\n\nDetalhes: {erro}\n\nConsulte log/atualizador.log.")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
