# SOLICITAÇÃO DE MATERIAIS

Repositório oficial do aplicativo SOLICITAÇÃO DE MATERIAIS.

## Versão atual

- Versão publicada: `1.0.1`
- Manifesto: [atualizacoes/manifest.json](atualizacoes/manifest.json)
- Instalação inicial: [Release 1.0.1](https://github.com/logeqtl/materiais/releases/tag/v1.0.1)

## Como publicar uma atualização

Não é necessário executar comandos nem editar o arquivo JSON.

1. Envie os arquivos novos e substitua os modificados nas pastas correspondentes: `modulos/`, `py/`, `static/` ou `templates/`.
2. Faça o commit diretamente na branch `main`.
3. O GitHub Actions calcula os hashes, aumenta automaticamente a versão e atualiza `atualizacoes/manifest.json`.
4. Quando a execução terminar com sucesso, a atualização estará disponível para os computadores.

A versão segue o formato MAJOR.MINOR.PATCH. Nas atualizações comuns, o GitHub aumenta automaticamente o último número: por exemplo, `1.0.1` para `1.0.2`.

## Atualização nos computadores

O aplicativo consulta o manifesto e sinaliza quando existem arquivos diferentes. O usuário escolhe quando baixar e instalar. Só os arquivos novos ou modificados são baixados.

## Arquivos locais protegidos

O processo não publica nem substitui dados, históricos, bancos de dados, planilhas, logs, backups, credenciais, configurações pessoais ou `py/mro.py`.
