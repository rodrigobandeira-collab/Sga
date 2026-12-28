# Portal do credenciado — sessão aberta por uma pessoa

Uma pessoa marca o "Não sou um robô" e clica em ENTRAR; o programa guarda a sessão e a reaproveita até ela
expirar. O código nunca toca no captcha.

## Instalar (computador com tela e Chrome)

    npm install
    cp .env.example .env      # usuário e senha entre aspas simples (no Windows: copy)
    npm run build

## Usar

    npm run login             # abre o Chrome; a pessoa marca o captcha e entra
    npm start                 # lê data/input.json e grava data/resultado.json

Se a sessão ainda vale, `npm start` vai direto. Se expirou, chama a pessoa de novo (até 180 s).
Em tarefa agendada use `npm start -- --sem-humano`: sem sessão, para com código 3 e não tenta o login.

## MedSênior e SGI

    # no servidor, em /home/administrador/www/Cirurgia
    .venv/bin/python scripts/medsenior_sessao.py exportar            # cria data/input.json
    # no computador com Chrome: copiar o input.json para data/, rodar npm start
    # e copiar data/resultado.json de volta para o servidor
    .venv/bin/python scripts/medsenior_sessao.py importar            # mostra o que mudaria
    .venv/bin/python scripts/medsenior_sessao.py importar --aplicar  # grava no SGI

A leitura vale 12 horas; depois disso a importação recusa o arquivo. Guia que mudou de etapa depois da leitura é pulada.

## Configurar

- `config/portal.json`: endereços e todos os seletores.
- `config/actions.json`: os fluxos. `@nome` busca em `portal.json`; `{{numero}}` e `{{novoStatus}}` vêm do `input.json`.
  - `consultar` (padrão): só leitura.
  - `atualizarStatus`: **modelo**. Os seletores estão como `PREENCHER`, e o fluxo não roda até serem trocados.
- `npm run inspect`: abre o gravador do Playwright para descobrir seletores. Os cliques valem de verdade no portal.

Fluxo que grava (`"grava": true`) só simula, a não ser com `npm start -- --fluxo NOME --gravar`. O passo que salva
leva `"confirma": true`: depois dele nada é repetido sozinho, e sem confirmação o pedido fica `incerto`.
O que já foi gravado fica em `data/gravados-NOME.json`; se o último registro do pedido já tem o status pedido, ele é pulado.

## Cuidados

`.browser-profile/` e `storage-state.json` dão acesso ao portal como se fossem a senha. Não copie nem envie.
