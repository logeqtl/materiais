# SOLICITAÇÃO DE MATERIAIS — publicação e atualização

Repositório oficial: https://github.com/logeqtl/materiais

O aplicativo consulta o manifesto público:

`https://raw.githubusercontent.com/logeqtl/materiais/main/atualizacoes/manifest.json`

## Publicar uma atualização

1. Faça as alterações nos arquivos do aplicativo.
2. Na raiz do repositório, execute `python py/publicar_atualizacao.py 1.0.1 --note "Descreva a melhoria"`.
3. Envie os arquivos alterados e `atualizacoes/manifest.json` no mesmo commit da branch `main`.

O manifesto mantém a lista completa dos arquivos distribuíveis com SHA-256 e tamanho. Os clientes baixam somente os arquivos cujo hash local diverge do manifesto.

## Arquivos distribuíveis

O atualizador aceita arquivos em `modulos/`, `py/` (exceto `py/mro.py`), `static/`, `templates/`, além de `solicitar.vbs` e `instalar_dependencias.bat`.

## Dados que nunca devem ser publicados ou substituídos

Históricos e banco SQLite, pastas `dados/`, `json/`, `txt/`, `log/`, `atd/`, `iqy/`, `edge/`, backups, credenciais, configurações pessoais e `py/mro.py` permanecem locais. O atualizador rejeita esses caminhos.

## Segurança

Os downloads são verificados por SHA-256 antes de qualquer substituição. Os arquivos antigos são copiados para backup e a instalação é revertida se houver falha. A integridade depende de manter as permissões de escrita da branch `main` restritas aos mantenedores autorizados.

As instalações antigas precisam receber uma única vez o pacote inicial que contém o botão de atualização. Depois disso, as versões futuras podem ser instaladas pelo próprio painel.
