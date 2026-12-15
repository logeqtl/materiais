# SOLICITAÇÃO DE MATERIAIS — publicação e atualização

Repositório oficial: https://github.com/logeqtl/materiais

O aplicativo consulta o manifesto público:

`https://raw.githubusercontent.com/logeqtl/materiais/main/atualizacoes/manifest.json`

## Primeira publicação

1. Baixe o pacote inicial `SOLICITACAO_MATERIAIS_ATUALIZADOR_1.0.0.zip`.
2. Envie esse ZIP uma única vez para a pasta `bootstrap/` na branch `main`.
3. O GitHub Actions `Importar pacote inicial do aplicativo` será disparado. Ele valida os caminhos, verifica o SHA-256 e o tamanho de cada arquivo listado no manifesto, extrai os arquivos autorizados para a raiz e remove o ZIP.
4. Confirme no histórico de Actions que a execução terminou com sucesso e que `atualizacoes/manifest.json` está publicado.

**O aplicativo instalado não baixa esse ZIP.** Após a carga inicial, ele consulta somente o manifesto e baixa individualmente, pela URL raw do GitHub, os arquivos cujo SHA-256 local difere do manifesto.

## Publicar versões futuras

1. Faça as alterações no código na raiz do repositório.
2. Execute `python py/publicar_atualizacao.py 1.0.1 --note "Descreva a melhoria"`.
3. Revise `atualizacoes/manifest.json`.
4. Envie os arquivos alterados e o manifesto juntos em um commit na branch `main`.

O manifesto mantém a lista completa dos arquivos distribuíveis, não somente os alterados no último lançamento. Assim, computadores que pulem versões também chegam à mais recente. O cliente baixa apenas arquivos cujo SHA-256 local seja diferente do publicado.

## Caminhos distribuíveis

- `modulos/`, `py/` (exceto `py/mro.py`), `static/` e `templates/`.
- Na raiz: `solicitar.vbs` e `instalar_dependencias.bat`.

## Dados que permanecem locais

Históricos e SQLite, pastas `dados/`, `json/`, `txt/`, `log/`, `atd/`, `iqy/`, `edge/`, backups, credenciais, configurações pessoais e `py/mro.py` não são publicados nem substituídos.

## Segurança e recuperação

O atualizador valida os caminhos, tamanho e SHA-256 antes de substituir qualquer arquivo. Faz backup dos arquivos substituídos e tenta restaurá-los se a aplicação da atualização falhar. A integridade depende de manter a escrita na branch `main` restrita aos mantenedores autorizados.

As instalações antigas precisam receber o pacote inicial uma única vez porque ainda não possuem o botão nem o componente atualizador. Depois disso, as versões futuras são distribuídas pelo próprio painel.
