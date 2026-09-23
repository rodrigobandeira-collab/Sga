#!/usr/bin/env python3
"""
Script para gerar o Manual do Usuário do SGC (Sistema de Gerenciamento Cirúrgico) em formato Word (.docx).
Execute: python scripts/gerar_manual_usuario.py
O arquivo será salvo em: docs/Manual_do_Usuario_SGC.docx
"""

import os
from pathlib import Path

try:
    from docx import Document
    from docx.shared import Pt, Cm
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.enum.style import WD_STYLE_TYPE
except ImportError:
    print("Instale o python-docx: pip install python-docx")
    raise

OUTPUT_DIR = Path(__file__).resolve().parent.parent / "docs"
OUTPUT_FILE = OUTPUT_DIR / "Manual_do_Usuario_SGC.docx"


def add_heading(doc, text, level=1):
    p = doc.add_heading(text, level=level)
    return p


def add_para(doc, text, bold=False):
    p = doc.add_paragraph()
    run = p.add_run(text)
    if bold:
        run.bold = True
    return p


def add_bullet(doc, text):
    p = doc.add_paragraph(text, style="List Bullet")
    return p


def add_numbered(doc, text):
    p = doc.add_paragraph(text, style="List Number")
    return p


def main():
    os.makedirs(OUTPUT_DIR, exist_ok=True)
    doc = Document()

    # Estilos
    style = doc.styles["Normal"]
    font = style.font
    font.name = "Calibri"
    font.size = Pt(11)

    # ========== CAPA ==========
    title = doc.add_paragraph()
    title.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run = title.add_run("Manual do Usuário")
    run.bold = True
    run.font.size = Pt(28)
    run.font.name = "Calibri"

    subtitle = doc.add_paragraph()
    subtitle.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run2 = subtitle.add_run("Sistema de Gerenciamento Cirúrgico (SGC)")
    run2.font.size = Pt(18)
    run2.font.name = "Calibri"

    doc.add_paragraph()
    doc.add_paragraph()
    doc.add_paragraph("Este documento descreve todas as funcionalidades do sistema para uso pelos usuários.")
    doc.add_paragraph()
    doc.add_page_break()

    # ========== 1. INTRODUÇÃO ==========
    add_heading(doc, "1. Introdução", level=1)
    add_para(doc, "O Sistema de Gerenciamento Cirúrgico (SGC) é uma aplicação web para gerenciar solicitações de cirurgias, autorizações, agendamentos e acompanhamento do fluxo cirúrgico. O sistema integra-se com domínio (AD/LDAP) e permite também login local com senha cadastrada.")
    doc.add_paragraph()

    # ========== 2. ACESSO E LOGIN ==========
    add_heading(doc, "2. Acesso e Login", level=1)
    add_heading(doc, "2.1 Tela de Login", level=2)
    add_para(doc, "Para acessar o sistema, informe seu usuário e senha na tela de login.")
    add_para(doc, "Opções de autenticação:", bold=True)
    add_bullet(doc, "Login por domínio (AD): Use seu usuário e senha do domínio da empresa. O sistema tenta autenticar primeiro no LDAP.")
    add_bullet(doc, "Login local: Marque a opção \"Usar apenas senha local\" quando você possui senha cadastrada no sistema (sem domínio) ou quando o domínio estiver indisponível.")
    add_bullet(doc, "Usuários com ambos (domínio + senha local): Deixe desmarcado para tentar domínio primeiro; se o domínio estiver fora, a senha local será usada automaticamente.")
    add_para(doc, "Após o primeiro login com domínio, você pode ser solicitado a preencher Nome, E-mail e Telefone.")
    doc.add_paragraph()

    add_heading(doc, "2.2 Sair do Sistema", level=2)
    add_para(doc, "Clique em \"Sair\" no canto superior direito para encerrar sua sessão.")
    doc.add_paragraph()

    # ========== 3. PAINEL INICIAL ==========
    add_heading(doc, "3. Painel Inicial", level=1)
    add_para(doc, "O painel exibe indicadores de sincronização e cirurgias:")
    add_bullet(doc, "Sincronização de Ontem / Hoje / Mês: Quantidade de solicitações solicitadas vs. sincronizadas.")
    add_bullet(doc, "Cirurgias de Hoje: Total de cirurgias agendadas ou confirmadas para o dia.")
    add_bullet(doc, "Cirurgias Realizadas no Mês: Total de cirurgias realizadas no mês atual.")
    add_para(doc, "Quando existem solicitações/procedimentos órfãos (sincronizados pelo SGC mas ausentes no Naja), uma tabela é exibida com opção de excluir cada item.")
    doc.add_paragraph()

    # ========== 4. SOLICITAÇÕES ==========
    add_heading(doc, "4. Solicitações de Cirurgias", level=1)
    add_para(doc, "A tela de Solicitações lista todas as solicitações com filtros e permite diversas ações.")
    add_heading(doc, "4.1 Filtros", level=2)
    add_bullet(doc, "Data Início / Data Fim: Período das solicitações.")
    add_bullet(doc, "Pesquisa: Busca por nome do paciente ou código da solicitação.")
    add_bullet(doc, "Empresa: Filtro múltiplo por empresa.")
    add_bullet(doc, "Médico: Filtro múltiplo por médico.")
    add_bullet(doc, "Marca: Filtro múltiplo por marca (OFTA, VC, SEOP, IRIS, CEOP).")
    add_bullet(doc, "Convênio: Filtro múltiplo por convênio.")
    add_heading(doc, "4.2 Ações nas Solicitações", level=2)
    add_bullet(doc, "Editar: Alterar convênio, lateralidade e telefone.")
    add_bullet(doc, "Classificar Marca: Atribuir ou alterar a marca (OFTA, VC, SEOP, IRIS, CEOP).")
    add_bullet(doc, "Inserir Solicitação Externa: Cadastrar solicitação manual (convênio).")
    add_bullet(doc, "Inserir Solicitação SUS: Cadastrar solicitação manual SUS.")
    add_bullet(doc, "Duplicar: Criar cópia da solicitação.")
    add_bullet(doc, "Adicionar Procedimento: Incluir novo procedimento na solicitação.")
    add_bullet(doc, "Anexos: Visualizar, enviar ou remover anexos.")
    add_bullet(doc, "Auditoria: Ver histórico de alterações.")
    add_bullet(doc, "Comentários: Adicionar ou visualizar comentários.")
    add_bullet(doc, "Pendências: Registrar, resolver ou devolver pendências.")
    add_bullet(doc, "Lembretes: Criar e gerenciar lembretes.")
    doc.add_paragraph()

    # ========== 5. AGENDA ==========
    add_heading(doc, "5. Agenda", level=1)
    add_para(doc, "A Agenda exibe os agendamentos do dia (ou da data selecionada) com filtros por orientador e busca.")
    add_heading(doc, "5.1 Funcionalidades", level=2)
    add_bullet(doc, "Calendário: Selecione a data (Ontem, Hoje, Amanhã ou qualquer data).")
    add_bullet(doc, "Filtro por Orientador: Visualizar apenas agendamentos de um orientador específico.")
    add_bullet(doc, "Busca: Pesquisar por paciente ou código.")
    add_bullet(doc, "Agendar: Clicar em uma solicitação para abrir o formulário de agendamento de cirurgia.")
    add_bullet(doc, "Encaixe: Realizar encaixe de paciente.")
    add_bullet(doc, "Reagendar: Alterar data e/ou orientador da cirurgia.")
    add_para(doc, "Cada card exibe dados do paciente, procedimentos, convênio, médico e status.")
    doc.add_paragraph()

    # ========== 6. AUTORIZAÇÃO ==========
    add_heading(doc, "6. Autorização", level=1)
    add_para(doc, "As telas de Autorização permitem gerenciar o fluxo de autorização das solicitações (convênio e SUS).")
    add_heading(doc, "6.1 Telas de Autorização", level=2)
    add_bullet(doc, "Autorização: Convênios não SUS.")
    add_bullet(doc, "Autorização SUS: Convênios SUS.")
    add_bullet(doc, "Autorização Orientador: Visão para orientadores.")
    add_bullet(doc, "Autorização SUS Orientador: Visão SUS para orientadores.")
    add_heading(doc, "6.2 Filtros", level=2)
    add_bullet(doc, "Paciente ou Código, Médico, Convênio, Empresa: Filtros múltiplos.")
    add_heading(doc, "6.3 Ações na Autorização", level=2)
    add_bullet(doc, "Alterar Status: Mover a solicitação para outro status (ex.: Liberado, Negado, Pendente).")
    add_bullet(doc, "Desfazer Status: Reverter a última alteração de status.")
    add_bullet(doc, "Autorizar: Confirmar autorização.")
    add_bullet(doc, "Vincular Cirurgia: Associar cirurgia à solicitação.")
    add_bullet(doc, "Vincular Requisição: Associar requisição à solicitação.")
    add_bullet(doc, "Desvincular Requisição: Remover vínculo de requisição.")
    add_bullet(doc, "Tratamento: Registrar tratamento da autorização.")
    add_para(doc, "Os cards são organizados por status (colunas). Contadores no topo mostram quantas solicitações há em cada status.")
    doc.add_paragraph()

    # ========== 7. HISTÓRICO ==========
    add_heading(doc, "7. Histórico", level=1)
    add_para(doc, "O Histórico exibe o histórico de solicitações, principalmente para médicos vinculados.")
    add_bullet(doc, "Filtros: Período, médico, marca, convênio, etc.")
    add_bullet(doc, "Detalhes: Clique em uma solicitação para ver o histórico completo de status e comentários.")
    add_bullet(doc, "Modo Médico: Usuários vinculados a médico veem apenas suas solicitações.")
    doc.add_paragraph()

    # ========== 8. RELATÓRIOS ==========
    add_heading(doc, "8. Relatórios", level=1)
    add_para(doc, "O módulo de Relatórios permite gerar relatórios com filtros e exportar em Excel ou PDF.")
    add_heading(doc, "8.1 Relatórios Disponíveis", level=2)
    add_numbered(doc, "Solicitações liberadas por período")
    add_numbered(doc, "Solicitações revalidadas por período")
    add_numbered(doc, "Solicitações negadas por período")
    add_numbered(doc, "Tempo entre Solicitação e Cirurgia por Convênio")
    add_numbered(doc, "Tempo médio de autorização por convênio")
    add_numbered(doc, "Solicitações Esquecidas no Agendamento")
    add_numbered(doc, "Liberados fora de Cirurgia Agendada/Confirmada/Realizada")
    add_numbered(doc, "Requisições de Cirurgias Realizadas")
    add_heading(doc, "8.2 Como Usar", level=2)
    add_bullet(doc, "Selecione o relatório no dropdown.")
    add_bullet(doc, "Preencha os filtros (datas, médico, marca, convênio, etc.).")
    add_bullet(doc, "Clique em \"Executar\".")
    add_bullet(doc, "Exporte o resultado em Excel ou PDF.")
    doc.add_paragraph()

    # ========== 9. CONFIGURAÇÕES ==========
    add_heading(doc, "9. Configurações", level=1)
    add_para(doc, "O módulo de Configurações é destinado a administradores e permite gerenciar:")
    add_heading(doc, "9.1 Usuários", level=2)
    add_bullet(doc, "Criar, editar e desativar usuários.")
    add_bullet(doc, "Definir acesso por domínio (AD) e/ou senha local.")
    add_bullet(doc, "Vincular usuário a orientador, autorizador ou médico.")
    add_bullet(doc, "Atribuir marcas ao usuário.")
    add_heading(doc, "9.2 Outras Configurações", level=2)
    add_bullet(doc, "Orientadores: Cadastro de orientadores.")
    add_bullet(doc, "Autorizadores: Cadastro de autorizadores.")
    add_bullet(doc, "Médicos: Cadastro de médicos.")
    add_bullet(doc, "Perfis: Perfis de acesso e módulos.")
    add_bullet(doc, "Status: Status do fluxo de autorização.")
    add_bullet(doc, "Fluxo de Status: Transições permitidas entre status.")
    add_bullet(doc, "Telas: Configuração de telas de autorização.")
    add_bullet(doc, "Menus de Etapa: Menus exibidos na barra lateral.")
    doc.add_paragraph()

    # ========== 10. PERFIS E PERMISSÕES ==========
    add_heading(doc, "10. Perfis e Permissões", level=1)
    add_bullet(doc, "Perfil SUS: Acesso restrito às telas SUS e histórico.")
    add_bullet(doc, "Perfil comum: Acesso conforme módulos (Solicitação, Agenda, Autorização, Histórico, Configurações).")
    add_bullet(doc, "Modo Médico: Usuário vinculado a médico; vê apenas suas solicitações e histórico.")
    add_bullet(doc, "Marcas: O usuário só visualiza dados das marcas atribuídas a ele ou ao seu perfil.")
    doc.add_paragraph()

    # ========== 11. PAINEL TV ==========
    add_heading(doc, "11. Painel TV (Cirurgias Hoje)", level=1)
    add_para(doc, "Tela simplificada para exibição em TV, mostrando as cirurgias do dia.")
    doc.add_paragraph()

    # ========== 12. NAVEGAÇÃO ==========
    add_heading(doc, "12. Navegação e Menu", level=1)
    add_para(doc, "O menu lateral (sidebar) varia conforme o perfil do usuário:")
    add_bullet(doc, "Solicitações: Lista de solicitações.")
    add_bullet(doc, "Agenda: Agenda do dia.")
    add_bullet(doc, "Autorização / Autorização SUS / Autoriz. Orientador: Telas de autorização.")
    add_bullet(doc, "Histórico: Histórico de solicitações.")
    add_bullet(doc, "Relatórios: Módulo de relatórios.")
    add_bullet(doc, "Configurações: Módulo de configurações (administradores).")
    add_para(doc, "No topo da tela aparecem o nome do usuário, o badge \"Modo Médico\" (quando aplicável) e o botão Sair.")
    doc.add_paragraph()

    # ========== 13. GLOSSÁRIO ==========
    add_heading(doc, "13. Glossário", level=1)
    add_para(doc, "Solicitação: Pedido de autorização de cirurgia para um paciente.")
    add_para(doc, "Procedimento: Procedimento cirúrgico incluído na solicitação.")
    add_para(doc, "Marca: Classificação da solicitação (OFTA, VC, SEOP, IRIS, CEOP).")
    add_para(doc, "Orientador: Profissional responsável pela orientação/agendamento.")
    add_para(doc, "Autorizador: Profissional que autoriza as solicitações.")
    add_para(doc, "Status: Etapa atual da solicitação no fluxo (ex.: Pendente, Liberado, Negado).")
    add_para(doc, "Sincronização: Processo de integração entre SGC e sistema Naja.")
    add_para(doc, "Órfã: Solicitação/procedimento que existe no SGC mas não mais no Naja.")
    doc.add_paragraph()

    # Salvar
    doc.save(OUTPUT_FILE)
    print(f"Manual gerado com sucesso: {OUTPUT_FILE}")


if __name__ == "__main__":
    main()
