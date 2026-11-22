"""Modo treinamento: o SGA conversando com o MV de homologação.

Ligado o modo, TODA ida ao MV — leitura e escrita — vai para o TST14692, e o
MV de produção não é tocado. Serve para treinar gente nova e para ensaiar um
fluxo inteiro (aviso de cirurgia, orçamento, crédito, agendamento de exame)
sem medo, porque nada ali chega ao hospital.

Três decisões que sustentam isso:

  POR PESSOA   o modo mora na sessão de quem ligou. Fosse global, alguém
               treinando levaria o hospital junto; e quem está atendendo de
               verdade não pode depender de outro lembrar de desligar.

  PRODUÇÃO É O PADRÃO   sessão nova, script, sincronizador, cron: tudo nasce em
               produção. Só entra em treinamento quem liga explicitamente.

  ESCRITA LIBERADA   as travas SGC_*_MV existem para proteger o MV de verdade.
               Em treinamento elas não fazem sentido: é justamente gravar que
               se quer exercitar. A trava continua valendo em produção.

O ambiente de treinamento precisa das variáveis MV_TESTE_* no .env; sem elas o
modo não é oferecido, porque ligar sem destino mandaria as gravações de volta
para produção — o oposto do que se pediu.
"""
import os

from flask import session

CHAVE = "mv_treinamento"
ROTULO = "Treinamento"


def _ligado(valor):
    return (valor or "").strip().lower() in ("1", "true", "sim", "on")


def configurado():
    """Há um MV de treinamento configurado? Sem isto, o modo não existe."""
    return bool(os.getenv("MV_TESTE_SERVICE", "").strip()
                and os.getenv("MV_TESTE_HOST", "").strip())


def permitido():
    """Quem pode ligar. Fechado por padrão: SGC_TREINAMENTO=1 abre."""
    return configurado() and _ligado(os.getenv("SGC_TREINAMENTO", "0"))


def ativo():
    """O usuário desta requisição está em treinamento?"""
    if not permitido():
        return False
    try:
        return bool(session.get(CHAVE))
    except Exception:
        # Fora de requisição (script, sincronizador): nunca treinamento.
        return False


def definir(ligar):
    """Liga/desliga para o usuário atual. Devolve o estado final."""
    if not permitido():
        session.pop(CHAVE, None)
        return False
    if ligar:
        session[CHAVE] = True
    else:
        session.pop(CHAVE, None)
    session.modified = True
    return bool(session.get(CHAVE))


def escrita_liberada(variavel, padrao="0"):
    """A trava de gravação daquela integração, com treinamento sempre liberado.

    Em treinamento a base é de teste: recusar a gravação transformaria o
    treino num passeio pela tela, sem o passo que importa.
    """
    if ativo():
        return True
    return _ligado(os.getenv(variavel, padrao))


def resolvedor():
    """Função que o conexao_mv consulta a cada conexão."""
    from conexao_mv import PRODUCAO, TESTE
    return TESTE if ativo() else PRODUCAO


def instalar(app):
    """Liga o resolvedor e publica o estado para os templates."""
    import conexao_mv

    conexao_mv.definir_resolvedor(resolvedor)

    @app.context_processor
    def _injetar():
        try:
            em_treino = ativo()
        except Exception:
            em_treino = False
        return dict(mv_treinamento=em_treino,
                    mv_treinamento_disponivel=permitido())
