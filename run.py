"""
Entry point da aplicação Flask
"""
import os
from app import create_app
from app.config import config

# Determina o ambiente (development, production, testing)
env = os.environ.get('FLASK_ENV', 'development')
config_class = config.get(env, config['default'])

# Cria a aplicação
app = create_app(config_class)

from app.utils import demo as _demo

if not _demo.ativo():
    # Régua de escalonamento: verificador em segundo plano, só no serviço (quem
    # importa create_app em script/teste não dispara avisos). Ver app/utils/regua.py.
    from app.utils import regua as _regua
    _regua.iniciar_verificador()

    # Saúde Recife: pede a autorização no portal e acompanha a resposta (só com SR_PORTAL_AUTOMACAO=1).
    from app.utils import sauderecife_auto as _sr
    _sr.iniciar()

    # IRH Sassepe: acompanha no portal as guias já pedidas e move a etapa (só com SASSEPE_AUTOMACAO=1).
    from app.utils import sassepe_auto as _irh
    _irh.iniciar()

    # MedSênior: acompanha no portal os pedidos já feitos e move a etapa (só com MEDSENIOR_AUTOMACAO=1).
    from app.utils import medsenior_auto as _ms
    _ms.iniciar()

    # Cirurgia geral sem cadastro no MV: leva para a guia o prontuário que a recepção vincular ao aviso.
    from app.utils import paciente_sem_cadastro as _psc
    _psc.iniciar()

    # Fluxo Particular do Geral: orçamento criado/pago leva a guia à etapa seguinte.
    from app.utils import fluxo_particular as _fpart
    from app.utils import orcamento_anexo as _orc_anexo
    _orc_anexo.configurar(app)   # orçamento pago vira anexo da guia (no laço do caixa)
    _fpart.iniciar()

else:
    print("[DEMO] régua e automações dos portais não iniciadas (modo demonstração)")

if __name__ == '__main__':
    # Para desenvolvimento local
    app.run(
        host='0.0.0.0',
        port=5050,
        debug=config_class.DEBUG
    )
