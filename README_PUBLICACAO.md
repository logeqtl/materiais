# SOLICITAÇÃO DE MATERIAIS | Publicação e atualização

Repositório oficial: https://github.com/logeqtl/materiais

Manifesto público:
`https://raw.githubusercontent.com/logeqtl/materiais/main/atualizacoes/manifest.json`

## Pacote inicial

O pacote inicial permanente está na Release:

https://github.com/logeqtl/materiais/releases/tag/v1.0.1

Arquivo:
`SOLICITACAO_MATERIAIS_BOOTSTRAP_1.0.1.zip`

Para ativar o atualizador em uma instalação existente, feche o aplicativo, extraia o ZIP na pasta do `solicitar.vbs` e permita substituir os arquivos do aplicativo. Não apague as pastas locais.

**Esse ZIP é necessário somente uma vez por instalação.** O aplicativo instalado não baixa outro ZIP para as próximas versões.

## Publicar versões futuras

1. Faça as alterações nos arquivos de código na raiz do repositório.
2. Execute o gerador a partir da raiz, usando uma versão maior que a publicada:

   `python py/publicar_atualizacao.py 1.0.1 --note "Descreva a melhoria"`

3. Revise `atualizacoes/manifest.json`.
4. Envie os arquivos alterados e o manifesto juntos em um commit na branch `main`.

O manifesto contém a lista completa dos arquivos distribuíveis, não apenas os arquivos alterados na última versão. Assim, computadores que pulem versões também conseguem chegar à versão mais recente. O cliente compara SHA-256 e baixa somente arquivos diferentes.

## Caminhos distribuíveis

- Pastas: `modulos/`, `py/` (exceto `py/mro.py`), `static/` e `templates/`.
- Raiz: `solicitar.vbs` e `instalar_dependencias.bat`.

## Conteúdo sempre local

Não publicar nem substituir dados operacionais, históricos, bancos SQLite, cadastros, planilhas, logs, backups, credenciais, configurações pessoais ou `py/mro.py`.

O arquivo `py/mro.py` pode permanecer na instalação local, mas não deve ser colocado no repositório público nem no manifesto.

## Segurança e recuperação

O atualizador valida caminhos, tamanho e SHA-256 antes de substituir qualquer arquivo. Faz backup dos arquivos substituídos e tenta restaurá-los se a aplicação falhar. A distribuição deve permanecer restrita a mantenedores autorizados na branch `main`.
