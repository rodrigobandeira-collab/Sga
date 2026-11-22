#!/usr/bin/env bash
# Publica o código do SGA no GitHub (rodrigobandeira-collab/Sga) SEM o
# histórico antigo.
#
#   bash deploy/publicar-github.sh "mensagem do commit"      # prepara e envia
#   bash deploy/publicar-github.sh --so-preparar "mensagem"  # só prepara
#
# Por quê: a `main` local carrega o histórico do repositório antigo
# (UiraOliveira/sgc-app), que tem o .env com senhas. Ela NUNCA pode ir para o
# repositório novo. O branch local `publicar` tem histórico limpo (começou em
# d863c33) e é ele que vira o `main` do GitHub.
#
# O que faz:
#   1. exige o checkout sem alterações pendentes (o que vai é o último commit);
#   2. barra a publicação se a árvore tiver .env, banco, dump ou planilha;
#   3. cria em `publicar` um commit com o MESMO conteúdo do commit atual
#      (só o conteúdo: o histórico de cá não vai junto);
#   4. envia `publicar` para `github/main` (pede usuário + token do GitHub).
#
# Não mexe nos arquivos da pasta nem troca de branch: o SGA no ar não percebe.
set -euo pipefail
cd "$(dirname "$0")/.."

SO_PREPARAR=0
if [[ "${1:-}" == "--so-preparar" ]]; then SO_PREPARAR=1; shift; fi
MSG="${1:-SGA/SGC — atualização de $(date +%d/%m/%Y)}"
REMOTO=github
RAMO=publicar

git rev-parse --verify -q "$RAMO" >/dev/null || { echo "Branch '$RAMO' não existe."; exit 1; }
git remote get-url "$REMOTO" >/dev/null 2>&1 || { echo "Remoto '$REMOTO' não configurado."; exit 1; }

if [[ -n "$(git status --porcelain)" ]]; then
    echo "Há alterações sem commit. Faça o commit antes de publicar:"
    git status --short | head -20
    exit 1
fi

# Nada que identifique paciente ou credencial pode sair daqui.
PROIBIDOS=$(git ls-tree -r --name-only HEAD \
    | grep -iE '(^|/)\.env($|\.)|\.db$|\.sqlite3?$|\.sql\.gz$|\.gz$|\.xlsx?$|\.csv$|\.rar$|secret_key|^backups/|^anexos_sgc/|^dados/' \
    | grep -v '^\.env\.example$' || true)
if [[ -n "$PROIBIDOS" ]]; then
    echo "Publicação barrada: estes arquivos não podem ir para o GitHub:"
    echo "$PROIBIDOS"
    echo "Tire-os do Git (git rm --cached) e acrescente ao .gitignore."
    exit 1
fi

ARVORE=$(git rev-parse 'HEAD^{tree}')
if [[ "$ARVORE" == "$(git rev-parse "$RAMO^{tree}")" ]]; then
    echo "'$RAMO' já está igual ao commit atual; nada a preparar."
else
    NOVO=$(printf '%s\n\nOrigem local: %s\n' "$MSG" "$(git rev-parse --short HEAD)" \
           | git commit-tree "$ARVORE" -p "$RAMO")
    git update-ref "refs/heads/$RAMO" "$NOVO"
    echo "Preparado: $RAMO -> $(git rev-parse --short "$NOVO")"
fi

if [[ $SO_PREPARAR -eq 1 ]]; then
    echo "Para enviar:  git push $REMOTO $RAMO:main"
    exit 0
fi
git push "$REMOTO" "$RAMO:main"
echo "Publicado em $(git remote get-url "$REMOTO") (main)."
