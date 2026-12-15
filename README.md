# SOLICITAÇÃO DE MATERIAIS

Repositório oficial do aplicativo SOLICITAÇÃO DE MATERIAIS.

## Versão publicada

- Branch oficial: `main`
- Versão inicial: `1.0.1`
- Manifesto: [atualizacoes/manifest.json](atualizacoes/manifest.json)
- Release e pacote de instalação: https://github.com/logeqtl/materiais/releases/tag/v1.0.1
- Download direto: https://github.com/logeqtl/materiais/releases/download/v1.0.1/SOLICITACAO_MATERIAIS_BOOTSTRAP_1.0.1.zip

## Primeira instalação ou ativação do atualizador

1. Feche o aplicativo.
2. Baixe o ZIP da Release.
3. Extraia o conteúdo na pasta em que está o arquivo `solicitar.vbs`.
4. Confirme a substituição dos arquivos do aplicativo, sem apagar as pastas locais.

O pacote inicial instala os componentes do atualizador. Ele não contém históricos, cadastros, bancos de dados ou arquivos operacionais locais.

## Atualizações seguintes

Ao abrir o aplicativo, ele consulta o manifesto público. Quando encontrar diferenças, sinaliza a atualização disponível. O usuário pode conferir os arquivos e selecionar **BAIXAR E INSTALAR**.

Depois da instalação inicial, o aplicativo baixa somente os arquivos cujo SHA-256 mudou. Não baixa novamente o ZIP da Release.

## Proteção de dados locais

O atualizador só aceita arquivos de `modulos/`, `py/`, `static/`, `templates/` e os arquivos de inicialização autorizados na raiz. Pastas de dados, históricos, planilhas, logs, backups, credenciais, configurações pessoais e `py/mro.py` ficam fora da distribuição.
