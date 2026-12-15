# Pacote inicial

Esta pasta recebe uma única vez o arquivo `SOLICITACAO_MATERIAIS_ATUALIZADOR_1.0.0.zip`.

Ao enviar esse ZIP para a branch `main`, o workflow `Importar pacote inicial do aplicativo` valida os caminhos, hashes e tamanhos declarados no manifesto, extrai os arquivos aprovados para a raiz e remove o ZIP.

O ZIP é apenas a carga inicial. O atualizador instalado consulta o `atualizacoes/manifest.json` e baixa individualmente somente os arquivos alterados.
