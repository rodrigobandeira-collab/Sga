"""Atualiza $NEOH_DADOS/pedidos.json com os pedidos do NEOH (só GET) e grava
lista.json com os em andamento do Geral cujo detalhe falta baixar.
Uso: NEOH_DADOS=dir listar.py [AAAA-MM inicial, padrão 2024-10]"""
import calendar, json, os, sys, urllib.parse, urllib.request
from datetime import date
D = os.environ.get('NEOH_DADOS', '.')
s = json.load(open(os.path.join(D, 'estado.json')))
tok = next(c['value'] for c in s['cookies'] if c['name'] == 'token')
H = {'Authorization': 'Bearer ' + tok, 'client_id': '2434658000137'}
API = 'https://neohapiprd-eastus2.azurewebsites.net/api/PreAgendamento/GetHospital?'
ini = (sys.argv[1] if len(sys.argv) > 1 else '2024-10').split('-')
y, m = int(ini[0]), int(ini[1])
arq = os.path.join(D, 'pedidos.json')
out = {x['ID_AGENDAMENTO']: x for x in (json.load(open(arq)) if os.path.exists(arq) and not os.path.islink(arq) else [])}
hoje = date.today()
while (y, m) <= (hoje.year, hoje.month):
    p = dict(idHospital='2434658000137', dataInicio=f'{m:02d}/01/{y}', dataFim=f'{m:02d}/{calendar.monthrange(y, m)[1]}/{y}',
             nomePaciente='', idMedico='', numeroPedido='', statusAgendamento='', ordemFase='', idClinica='', loginResponsavel='')
    j = json.load(urllib.request.urlopen(urllib.request.Request(API + urllib.parse.urlencode(p), headers=H), timeout=300))
    for x in j:
        out[x['ID_AGENDAMENTO']] = x
    print(f'{m:02d}/{y}', len(j), flush=True)
    m += 1
    if m > 12:
        y, m = y + 1, 1
json.dump(list(out.values()), open(arq, 'w'), ensure_ascii=False, default=str); os.chmod(arq, 0o600)
det = os.path.join(D, 'det')
falta = [x['ID_AGENDAMENTO'] for x in out.values() if x['DESC_STATUS_AGENDAMENTO'] in ('Aberto', 'Suspenso')
         and 'OFTALMO' not in str(x['DS_FASE']).upper() and not os.path.exists(os.path.join(det, f"{x['ID_AGENDAMENTO']}.json"))]
json.dump(falta, open(os.path.join(D, 'lista.json'), 'w'))
print('pedidos', len(out), '| em andamento do Geral sem detalhe:', len(falta))
