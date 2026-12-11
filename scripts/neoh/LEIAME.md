# Migração dos pedidos em andamento do NEOH (Geral)

Tudo no NEOH é **só leitura** (GET). Não abrir a página do pedido num navegador
automatizado sem bloquear POST: ela dispara `MedAgendamento/AtualizarConvenio`.

Rodada incremental (não duplica; guia = `N<ID_AGENDAMENTO>`, anotada em `neoh_migracao`):

    export NEOH_DADOS=/caminho/seguro   # chmod 700, fora do git (tem dado de paciente)
    ln -sf <med_mv.json> $NEOH_DADOS/   # opcional: de-para de médicos da importação de usuários
    python scripts/neoh/sessao.py        # login (NEOH_LOGIN/NEOH_SENHA do .env)
    python scripts/neoh/listar.py        # atualiza pedidos.json e lista.json
    python scripts/neoh/baixar.py $NEOH_DADOS/lista.json 6
    python scripts/migrar_neoh.py --dados $NEOH_DADOS            # simulação
    python scripts/migrar_neoh.py --dados $NEOH_DADOS --aplicar
    python scripts/migrar_neoh.py --dados $NEOH_DADOS --anexos --cookie $NEOH_DADOS/estado.json [--limite N]

`neoh_migracao.Anexos`: NULL = anexos a baixar; -1 = adiado (pôr NULL para baixar);
n = quantos vieram. Média ~3 MB por pedido.
