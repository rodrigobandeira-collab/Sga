# ================================
# 🔹 VINCULAR CIRURGIA (POST) — versão completa com data/hora
# ================================
@app.route('/vincular_cirurgia', methods=['POST'])
def vincular_cirurgia():
    solicitacao_id = request.form.get("SolicitacaoID")
    cirurgia_numero = request.form.get("CirurgiaNumero")

    if not solicitacao_id or not cirurgia_numero:
        flash("Dados incompletos para vincular cirurgia.", "danger")
        return redirect(url_for("autorizacao"))

    conn = get_mysql_connection()
    cursor = conn.cursor(dictionary=True)

    try:
        # 🔍 Buscar cirurgia no NAJA (tabela Cirurgia do SQL Server puxada para MySQL)
        cursor.execute("""
            SELECT 
                CIR_Num,
                CIR_Data,
                CIR_IniPrev,
                CIR_FimPrev,
                CIR_PAC_Cod,
                CIR_NomePac
            FROM cirurgias
            WHERE CIR_Num = %s
        """, (cirurgia_numero,))
        cirurgia = cursor.fetchone()

        if not cirurgia:
            flash("❌ Número da cirurgia não encontrado no NAJA.", "danger")
            return redirect(url_for("autorizacao"))

        # Ajustar horários: NAJA costuma guardar como HHMM ou HH:MM
        def normalizar_hora(h):
            if not h:
                return None
            h = str(h).replace(":", "")
            if len(h) == 3:  # ex.: 930
                return "0" + h
            if len(h) == 4:
                return h
            return None

        hora_ini = normalizar_hora(cirurgia.get("CIR_IniPrev"))
        hora_fim = normalizar_hora(cirurgia.get("CIR_FimPrev"))

        # Atualiza a solicitação vinculando cirurgia + data e hora
        cursor.execute("""
            UPDATE solicitacoes
               SET CirurgiaISN   = %s,
                   DataCirurgia   = %s,
                   CIR_HoraIni    = %s,
                   CIR_HoraFim    = %s
             WHERE SolicitacaoID = %s
        """, (
            cirurgia_numero,
            cirurgia.get("CIR_Data"),
            hora_ini,
            hora_fim,
            solicitacao_id
        ))

        # Registrar auditoria
        cursor.execute("""
            INSERT INTO auditoria (SolicitacaoID, UsuarioID, Modulo, Acao, Descricao, Origem)
            VALUES (%s, %s, 'Cirurgia', 'VINCULO_MANUAL',
                    CONCAT('Cirurgia ', %s, ' vinculada manualmente pelo usuário ', %s, 
                           ' em ', NOW(), '. Data=', %s, ' HoraIni=', %s, ' HoraFim=', %s),
                    'SGC')
        """, (
            solicitacao_id,
            session.get("usuario_id"),
            cirurgia_numero,
            session.get("user", {}).get("Nome", "Desconhecido"),
            cirurgia.get("CIR_Data"),
            hora_ini,
            hora_fim
        ))

        conn.commit()

        flash(f"✔ Cirurgia {cirurgia_numero} vinculada com sucesso! (Data: {cirurgia.get('CIR_Data')})", "success")

    except Exception as e:
        print("Erro ao vincular cirurgia:", e)
        flash("Erro ao vincular cirurgia. Consulte o suporte.", "danger")
        conn.rollback()

    finally:
        cursor.close()
        conn.close()

    return redirect(url_for("autorizacao"))
