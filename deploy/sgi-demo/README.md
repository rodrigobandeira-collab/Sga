# SGI Demo

O mesmo código do SGI, rodando como outro serviço com `SGI_DEMO=1` e dados
fictícios, para mostrar o sistema a terceiros. Ver `app/utils/demo.py`.

| Peça | Onde |
|---|---|
| Endereço | `https://agendamento.maxdayhospital.com/demo` (nginx `/demo/` → 127.0.0.1:5071 com X-Forwarded-Prefix; instalar com `sudo deploy/sgi-demo/instalar-subcaminho.sh`) · na rede: `http://<servidor>:5071` · alternativa por subdomínio: `instalar-dns.sh` |
| Banco | MariaDB próprio, só da demo: porta 3317, `127.0.0.1`, dados em `~/sgi-demo/mysql` (`my.cnf`) |
| Ambiente | `~/sgi-demo/demo.env` (fora do git: senha do banco e SECRET_KEY próprios) |
| Serviços | `systemd --user`: `sgi-demo-db.service` (banco) e `sgi-demo.service` (waitress) |
| Log | `~/sgi-demo/run/sgi-demo.log` |
| Usuários | `demo.admin`, `demo.gestor`, `demo.autorizador`, `demo.orientador`, `demo.recepcao`, `demo.medico`, `demo.secretaria`, `demo.enfermeiro`, `demo.anestesista` — senha `demo@2026` (listados na tela de login) |

O banco é outro servidor MariaDB, não só outro schema: a demo não tem como
alcançar a base de produção.

## O que a demo não faz

- **MV:** nenhuma conexão Oracle sai do processo. Busca de paciente, médico,
  procedimento e CID, as salas, o mapa cirúrgico e o criar/cancelar aviso são
  simulados (`demo_dados.py` e a tabela `demo_aviso`). As outras leituras do MV
  voltam vazias, e toda gravação é recusada.
- **Saídas:** e-mail, portais de convênio (Playwright), régua e automações
  ficam desligados.
- **Login:** só com os usuários locais da demo. A senha do MV não entra.

## Comandos

```bash
# subir / reiniciar / parar
systemctl --user restart sgi-demo.service
systemctl --user stop sgi-demo.service sgi-demo-db.service

# recarregar os dados fictícios (apaga o que foi feito na demo; as datas
# acompanham o dia de hoje)
.venv/bin/python scripts/demo/criar_base_demo.py --so-dados

# recriar a estrutura também (depois de migração de tabela em produção)
.venv/bin/python scripts/demo/criar_base_demo.py
```

`criar_base_demo.py` lê de produção só a estrutura e as tabelas de
configuração listadas em `COPIAR` (etapas, perfis, convênios, catálogo de
exames, prazos…). Nenhum paciente, médico ou usuário é copiado.

## Instalar em outra máquina

```bash
mkdir -p ~/sgi-demo/{mysql,run,anexos} && cp deploy/sgi-demo/my.cnf ~/sgi-demo/   # ajuste os caminhos
mariadb-install-db --defaults-file=$HOME/sgi-demo/my.cnf --auth-root-authentication-method=socket --skip-test-db
cp deploy/sgi-demo/*.service ~/.config/systemd/user/ && systemctl --user daemon-reload
systemctl --user enable --now sgi-demo-db.service
# crie o banco gestaocirurgias_demo e o usuário sgi_demo (senha em ~/sgi-demo/.db_senha),
# escreva ~/sgi-demo/demo.env (SGI_DEMO=1, MYSQL_* da demo, SECRET_KEY, SGC_ANEXOS_ROOT)
.venv/bin/python scripts/demo/criar_base_demo.py
systemctl --user enable --now sgi-demo.service
```

Precisa de `loginctl enable-linger <usuário>` para os serviços subirem sem
login.

## Recarga diária (05:30)

`sgi-demo-recarga.timer` roda `criar_base_demo.py --so-dados` todo dia às 05:30 e reinicia a demo,
para as datas ficarem em torno de hoje (apaga o que os visitantes fizeram). Log em `~/sgi-demo/run/recarga.log`.

    cp deploy/sgi-demo/sgi-demo-recarga.{service,timer} ~/.config/systemd/user/
    systemctl --user daemon-reload && systemctl --user enable --now sgi-demo-recarga.timer

## Firewall

O servidor usa ufw; a porta da demo precisa ser liberada (uma vez, com sudo):

    sudo ufw allow from 192.168.1.0/24 to any port 5071 proto tcp
