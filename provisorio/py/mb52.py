# -*- coding: utf-8 -*-
r"""Entrada legada da MB52.

A execução oficial agora é feita diretamente pelo endpoint Flask /mb52_fiori,
que chama modulos.mb52_playwright no processo proprietário do Edge C:\EDGE.
Não execute este arquivo isoladamente: a conexão persistente pertence ao servidor.
"""

if __name__ == "__main__":
    raise SystemExit(
        "A MB52 deve ser executada pelo painel Solicitação de Materiais. "
        "Abra solicitar.vbs e use o botão de execução da MB52."
    )
