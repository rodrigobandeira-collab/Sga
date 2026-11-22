"""Agendar paciente: marcar consulta ou exame direto na agenda do MV, sem solicitação (app/utils/mv_agendar_paciente.py)."""
from flask import Blueprint, jsonify, render_template, request

from app.routes.auditoria import auditar_acao
from app.utils import mv_agendar_paciente as A
from app.utils import mv_lookups
from app.utils.decorators import login_required, perfil_required

bp = Blueprint("agendar_paciente", __name__, url_prefix="/agendar-paciente")
MODULOS = ("Agenda", "Central")


@bp.route("/")
@login_required
@perfil_required(*MODULOS)
def tela():
    from app.utils.mv_agenda_exame import gravacao_habilitada
    return render_template("central/agendar_paciente.html", grava=gravacao_habilitada())


@bp.route("/pacientes")
@login_required
@perfil_required(*MODULOS)
def pacientes():
    return jsonify(itens=mv_lookups.buscar_paciente(request.args.get("q") or "", limite=12))


@bp.route("/paciente/<int:cd_paciente>")
@login_required
@perfil_required(*MODULOS)
def paciente(cd_paciente):
    """Convênios do paciente e o que ele já tem marcado (para não marcar duas vezes)."""
    return jsonify(carteiras=A.carteiras(cd_paciente), agendados=A.agendamentos_do_paciente(cd_paciente, dias=A.DIAS_PADRAO))


@bp.route("/itens")
@login_required
@perfil_required(*MODULOS)
def itens():
    return jsonify(itens=A.itens(request.args.get("q") or "", cd_convenio=request.args.get("convenio", type=int),
                                 cd_con_pla=request.args.get("plano", type=int)))


@bp.route("/livres/<int:cd_item>")
@login_required
@perfil_required(*MODULOS)
def livres(cd_item):
    return jsonify(A.livres(cd_item, cd_convenio=request.args.get("convenio", type=int)))


@bp.route("/convenios")
@login_required
@perfil_required(*MODULOS)
def convenios():
    return jsonify(itens=A.convenios(request.args.get("item", type=int)))


@bp.route("/planos/<int:cd_convenio>")
@login_required
@perfil_required(*MODULOS)
def planos(cd_convenio):
    return jsonify(itens=A.planos(cd_convenio))


@bp.route("/agendar", methods=["POST"])
@login_required
@perfil_required(*MODULOS)
def agendar():
    d = request.get_json(silent=True) or {}
    try:
        cd_paciente, cd_item = int(d.get("paciente")), int(d.get("item"))
        agenda, slot = int(d.get("agenda_central")), int(d.get("slot"))
    except (TypeError, ValueError):
        return jsonify(ok=False, mensagem="Escolha o paciente, o que agendar e a vaga."), 400
    ok, msg = A.agendar(cd_paciente=cd_paciente, cd_item_agendamento=cd_item, tp_item=d.get("tp_item"),
                        cd_agenda_central=agenda, slot_id=slot)
    msg = (msg or "").replace("Exame agendado no MV.", "Agendado no MV.").replace("Este exame já estava", "Já estava")
    auditar_acao(modulo="Agenda", acao="AGENDAR_PACIENTE" if ok else "AGENDAR_PACIENTE_FALHOU",
                 descricao=f"Agendar paciente {cd_paciente}: item {cd_item}, agenda {agenda}, vaga {slot} — {msg}",
                 campos={"Paciente": ["", str(cd_paciente)], "Item": ["", str(cd_item)], "Vaga": ["", str(slot)]}, origem="SGC")
    return jsonify(ok=ok, mensagem=msg)


@bp.route("/agendar-varios", methods=["POST"])
@login_required
@perfil_required(*MODULOS)
def agendar_varios():
    """Agenda todos os itens escolhidos do paciente, ou nenhum (mv_agenda_exame.agendar_pedido: confere tudo antes,
    agenda um a um e desfaz os que entraram se algum falhar)."""
    from app.utils.mv_agenda_exame import agendar_pedido
    d = request.get_json(silent=True) or {}
    try:
        cd_paciente = int(d.get("paciente"))
        itens = [{"codigo": int(i["item"]), "nome": (i.get("nome") or "")[:120], "cd_item_agendamento": int(i["item"]),
                  "tp_item": i.get("tp_item"), "agenda_central": int(i["agenda_central"]), "slot_id": int(i["slot"]),
                  "convenio": int(i["convenio"]) if i.get("convenio") else None, "plano": int(i["plano"]) if i.get("plano") else None}
                 for i in (d.get("itens") or [])]
    except (TypeError, ValueError, KeyError):
        return jsonify(ok=False, erro="Escolha o paciente e as vagas."), 400
    if not itens:
        return jsonify(ok=False, erro="Nenhum item para agendar."), 400
    if len({i["slot_id"] for i in itens}) != len(itens):
        return jsonify(ok=False, erro="A mesma vaga foi escolhida duas vezes."), 400
    sem_plano = [i["nome"] for i in itens if i["convenio"] and not i["plano"] and A.planos(i["convenio"])]
    if sem_plano:
        return jsonify(ok=False, erro="Escolha o plano do convênio de: " + ", ".join(sem_plano) + "."), 400
    # só o que o convênio/plano cobre (preço na tabela e sem proibição), como a tela oferece
    from app.utils.mv_cobertura import avaliar
    for i in itens:
        if i["convenio"]:
            av = avaliar(i["convenio"], i["plano"], [(i["cd_item_agendamento"], A.tp_atendimento(i["tp_item"]))]).get(i["cd_item_agendamento"]) or {}
            if not av.get("ok", True):
                return jsonify(ok=False, erro=f"{i['nome']}: o convênio escolhido não cobre este item ({av.get('motivo') or 'sem cobertura'})."), 400
    r = agendar_pedido(cd_paciente, itens)
    if r.get("ok"):  # convênio/plano escolhidos (a procedure grava o da carteira mais nova)
        avisos = []
        for i, res in zip(itens, r.get("resultados", [])):
            if i["convenio"]:
                ok_c, m = A.gravar_convenio(cd_paciente, [res.get("slot_id") or i["slot_id"]], i["convenio"], i["plano"])
                if not ok_c:
                    avisos.append(f"{i['nome']}: {m}")
        if avisos:
            r["atencao"] = " ".join(avisos)
    for x in r.get("resultados", []):
        x["msg"] = (x.get("msg") or "").replace("Exame agendado no MV.", "Agendado no MV.").replace("o exame ficou", "o item ficou")
    if r.get("erro"):
        r["erro"] = r["erro"].replace("Nenhum exame do pedido", "Nenhum item").replace("Nenhum exame para agendar.", "Nenhum item para agendar.")
    resumo = "; ".join(f"{i['nome'] or i['codigo']} (agenda {i['agenda_central']}, vaga {i['slot_id']}, convênio {i['convenio'] or 'da carteira'}/{i['plano'] or '-'})" for i in itens)
    auditar_acao(modulo="Agenda", acao="AGENDAR_PACIENTE" if r.get("ok") else "AGENDAR_PACIENTE_FALHOU",
                 descricao=f"Agendar paciente {cd_paciente}: {resumo} — " + ("agendado" if r.get("ok") else (r.get("erro") or "não agendado")),
                 campos={"Paciente": ["", str(cd_paciente)], "Itens": ["", str(len(itens))]}, origem="SGC")
    return jsonify(r)
