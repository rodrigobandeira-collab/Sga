"""Baixa (só GET) o detalhe dos pedidos do NEOH a migrar. Retoma de onde parou.
Uso: NEOH_DADOS=dir baixar.py lista.json [workers]  (sem sessão ASP.NET: o servidor não serializa)"""
import json, os, re, sys, html, time, threading, urllib.request, urllib.parse, http.cookiejar
from concurrent.futures import ThreadPoolExecutor
BASE='https://maxday.intelectah.com.br'; API='https://neohapiprd-eastus2.azurewebsites.net/api/'
DADOS=os.environ.get('NEOH_DADOS','.'); DIR=os.path.join(DADOS,'det'); os.makedirs(DIR, exist_ok=True); os.chmod(DIR,0o700)
EST=os.path.join(DADOS,'estado.json')
lock=threading.Lock()
def carregar():
    s=json.load(open(EST))
    ck='; '.join(f"{c['name']}={c['value']}" for c in s['cookies'] if 'intelectah' in c['domain'] and c['name'] not in ('ASP.NET_SessionId','ARRAffinity','ARRAffinitySameSite'))
    tok=next(c['value'] for c in s['cookies'] if c['name']=='token')
    return ck,tok
CK,TOK=carregar()
def get(url, api=False, raw=False):
    h={'User-Agent':'Mozilla/5.0'}
    if api: h.update({'Authorization':'Bearer '+TOK,'client_id':'2434658000137'})
    else: h['Cookie']=CK
    req=urllib.request.Request(url, headers=h)  # sempre GET
    with urllib.request.urlopen(req, timeout=120) as r:
        if 'Account/Login' in r.geturl(): raise RuntimeError('sessão expirou')
        b=r.read()
    return b if raw else b.decode('utf-8','replace')
def txt(s): return re.sub(r'\s+',' ',html.unescape(re.sub(r'<[^>]+>',' ',s or ''))).strip()
def campo(h, nome):
    m=re.search(r'<input\b[^>]*\b(?:name|id)="%s"[^>]*>'%re.escape(nome), h)
    if not m: return None
    v=re.search(r'\bvalue="([^"]*)"', m.group(0)); return html.unescape(v.group(1)).strip() if v else None
def selecionado(h, nome):
    m=re.search(r'<select\b[^>]*\bid="%s"[^>]*>(.*?)</select>'%re.escape(nome), h, re.S)
    if not m: return None
    o=re.search(r'<option[^>]*\bselected\b[^>]*value="([^"]*)"[^>]*>(.*?)</option>|<option[^>]*value="([^"]*)"[^>]*\bselected\b[^>]*>(.*?)</option>', m.group(1), re.S)
    if not o: return None
    return {'valor': o.group(1) or o.group(3), 'texto': txt(o.group(2) or o.group(4))}
def area(h, nome):
    m=re.search(r'<textarea\b[^>]*\bid="%s"[^>]*>(.*?)</textarea>'%re.escape(nome), h, re.S)
    return html.unescape(m.group(1)).strip() if m else None
def tabela(h, tid):
    i=h.find(f'id="{tid}"'); 
    if i<0: return []
    j=h.find('</table>',i); t=h[i:j]
    b=t.find('<tbody'); linhas=[]
    for tr in re.findall(r'<tr\b.*?</tr>', t[b:] if b>0 else '', re.S):
        tds=[txt(x) for x in re.findall(r'<td\b[^>]*>(.*?)</td>', tr, re.S)]
        tuss=re.search(r'data-cd-tuss="([^"]*)"', tr)
        if tds and not (len(tds)==1 and 'Nenhum' in tds[0]): linhas.append({'cols':tds,'tuss':tuss.group(1) if tuss else None})
    return linhas
def detalhe(ida):
    h=get(f'{BASE}/HospAgendamento/Pedido/?ID_AGENDAMENTO={ida}')
    d={k:campo(h,k) for k in ('IdAgendamento','NmFaseAtual','DataSolicitacao','NmSolicitante','IdMedico','UfCrmMedico','CrmMedico','NmMedico','DsEspecialidade','NmPaciente','DataNascimento','TelefonePaciente','CpfPaciente','Carteirinha','DataPrevista','NumeroGuia','SenhaGuia','CdPaciente')}
    for k in ('SexoPaciente','IdCid1','IdCid2','CustomIdConvenio','CustomIdPlano','HoraPrevista','Duracao','CaraterAtendimento','RegimeInternacao','TipoAcomodacao','PossuiOpme','Lateralidade'):
        d[k]=selecionado(h,k)
    for k in ('IndicacaoClinica','ObservacoesMedico','ObservacoesExtras','ObservacaoPaciente','JustificativaTecnica'):
        d[k]=area(h,k)
    d['procedimentos']=tabela(h,'tbl-procedimento'); d['opme']=tabela(h,'tbl-opme')
    return d
def api(u,p):
    try: return json.loads(get(API+u+'?'+urllib.parse.urlencode(p), api=True))
    except Exception as e: return {'erro':str(e)[:120]}
def um(ida):
    arq=f'{DIR}/{ida}.json'
    if os.path.exists(arq): return 'já'
    for tent in range(3):
        try:
            d=detalhe(ida)
            if not d.get('IdAgendamento'): raise RuntimeError('página sem pedido')
            d['comentarios']=api('ComentarioSistema/GetAllByAgendamento',{'ID_AGENDAMENTO':ida})
            d['logs']=api('logsistema/GetAll',{'MODULO':4,'PK_MODULO':ida})
            d['anexos']=api('Anexos/GetAll',{'ID_AGENDAMENTO':ida})
            with open(arq,'w') as f: json.dump(d,f,ensure_ascii=False)
            os.chmod(arq,0o600); return 'ok'
        except Exception as e:
            err=str(e)
            if 'sessão expirou' in err: raise
            time.sleep(3)
    return 'erro '+err[:100]
if __name__=='__main__':
    ids=json.load(open(sys.argv[1])); w=int(sys.argv[2]) if len(sys.argv)>2 else 4
    t=time.time(); n=0
    with ThreadPoolExecutor(w) as ex:
        for ida,r in zip(ids, ex.map(um, ids)):
            n+=1
            if r not in ('ok','já'): print(ida,r,flush=True)
            if n%100==0: print(n,'/',len(ids),f'{time.time()-t:.0f}s',flush=True)
    print('fim',n,flush=True)
