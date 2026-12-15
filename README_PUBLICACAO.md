# Publicar atualizações do SOLICITAÇÃO DE MATERIAIS

## O que você precisa fazer

1. Abra https://github.com/logeqtl/materiais
2. Envie os arquivos novos ou substitua os modificados nas pastas certas:
   - `modulos/`: módulos Flask do aplicativo.
   - `py/`: automações e scripts Python, exceto `mro.py`.
   - `static/`: JavaScript e CSS.
   - `templates/`: páginas HTML.
3. Faça o commit diretamente na branch `main`.

**Pronto. Não abra CMD, não execute Python e não edite `atualizacoes/manifest.json`.**

## O que o GitHub fará sozinho

- Detecta o envio de arquivos do aplicativo.
- Calcula os hashes SHA-256.
- Aumenta automaticamente a versão PATCH (ex.: 1.0.1 para 1.0.2).
- Atualiza o manifesto completo em `atualizacoes/manifest.json`.
- Publica a versão para o atualizador consultar.

Acompanhe em **Actions** no GitHub. Aguarde a execução **Atualizar manifesto automaticamente** terminar com sucesso. Se falhar, a atualização não deve ser considerada publicada.

## Depois da publicação

Os computadores identificam os arquivos diferentes e mostram a notificação no botão ATUALIZAR. Cada usuário escolhe quando instalar. O sistema baixa somente os arquivos necessários, faz backup dos substituídos e tenta reverter em caso de falha.

Não é necessário criar um ZIP nem uma Release para as atualizações seguintes.

## Arquivos que não devem ser enviados

Não publicar dados locais, históricos, planilhas, bancos SQLite, logs, backups, credenciais, configurações pessoais nem `py/mro.py`.
