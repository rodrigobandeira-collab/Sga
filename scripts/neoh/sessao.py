"""Login no NEOH (só leitura): grava os cookies em $NEOH_DADOS/estado.json."""
import json, os
from dotenv import dotenv_values
from playwright.sync_api import sync_playwright
env = dotenv_values('/home/administrador/www/Cirurgia/.env')
L=''.join(c for c in env['NEOH_LOGIN'] if c.isdigit()); S=env['NEOH_SENHA']
cpf=f'{L[:3]}.{L[3:6]}.{L[6:9]}-{L[9:]}'
def entrar(destino=os.path.join(os.environ.get('NEOH_DADOS','.'),'estado.json')):
    with sync_playwright() as p:
        b=p.chromium.launch(); ctx=b.new_context(locale='pt-BR'); pg=ctx.new_page()
        pg.goto('https://maxday.intelectah.com.br/Account/Login', wait_until='networkidle', timeout=60000)
        pg.evaluate("v=>{const e=document.getElementById('UserName'); if(e.inputmask) e.inputmask.remove(); e.value=v;}", cpf)
        pg.fill('#Password', S); pg.click('#Logar'); pg.wait_for_load_state('networkidle', timeout=60000)
        assert 'Account/Login' not in pg.url, 'login falhou'
        ctx.storage_state(path=destino); b.close()
if __name__=='__main__': entrar(); print('ok')
