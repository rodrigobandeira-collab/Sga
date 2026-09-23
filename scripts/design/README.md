# Ferramentas de verificação visual

Sem isso, redesenhar é trabalhar às cegas — foi o que aconteceu na primeira
tentativa na tela de Solicitações, que precisou ser revertida.

## Capturar as telas

    .venv/bin/python scripts/design/capturar_telas.py ~/telas-sgc/antes

Sobe o SGC numa porta própria (não mexe no serviço), injeta um cookie de sessão
autenticado e tira screenshot de 11 telas em 1440x900.

## Comparar antes e depois

    .venv/bin/python scripts/design/comparar_telas.py ~/telas-sgc/antes ~/telas-sgc/depois salvar

Compara pixel a pixel e diz o que mudou, em quantos pixels e em que região.
Com `salvar`, grava `_diff_<tela>.png` destacando a diferença.

## Ruído de base

Duas capturas seguidas da MESMA versão não são 100% idênticas: em
`autorizacao_sus` e `classificar` cerca de 200-250 px na faixa y=846-866 variam
sozinhos (glifos de emoji e animação de card). Sempre rode uma captura de
controle antes de concluir que uma diferença veio da sua mudança.

## Limitações conhecidas

- O banco de homologação tem quase nenhum dado: as telas de autorização saem
  vazias, então não dá para avaliar o desenho dos cards por aqui.
- O servidor não tem fonte de emoji instalada. Os emojis do sistema
  (🧾 ✏️ 🏷️) aparecem como quadrado nos screenshots, mas funcionam no
  navegador do usuário. Motivo a mais para trocá-los por Font Awesome, que
  renderiza igual em todo lugar.
