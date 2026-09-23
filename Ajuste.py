@cirurgia_bp.route('/inserir', methods=['POST'])
@login_required
@perfil_required("Solicitacao")
def inserir_cirurgia():
    from datetime import datetime
    from flask import jsonify, request, session
    steps = []

    try:
        print(">> mimetype:", request.mimetype, "| content_type:", request.content_type)
    except Exception:
        pass

    # === Entrada flexível: JSON OU form-urlencoded/multipart ===
    if request.is_json:
        data = request.get_json(silent=True) or {}
        steps.append("Entrada: JSON")
    else:
        f = request.form
        steps.append("Entrada: FORM")
        data = {
            "solicitacaoId": (f.get("solicitacaoId") or f.get("solicitacao") or "").strip(),
            "dataCirurgia":  (f.get("dataCirurgia") or "").strip(),
            "horaInicio":    (f.get("horaInicio") or "").strip(),
            "horaFim":       (f.get("horaFim") or "").strip(),
            "telefonePaciente": (f.get("telefonePaciente") or "").strip(),
            "convenioCodigo":   ((f.get("convenio") or "").split(" - ")[0] if f.get("convenio") else (f.get("convenioCodigo") or "").strip()),
            "anestesiaCodigo":  (f.get("anestesiaCodigo") or "").strip(),
            "salaCodigo":       (f.get("salaCodigo") or "").strip(),
            "cirurgiao":        (f.get("cirurgiao") or "").strip(),
            "anestesista":      (f.get("anestesista") or "").strip(),
            "observacao":       (f.get("observacao") or "").strip(),
            "origem":           (f.get("origem") or "").strip(),
        }

        solicitados = request.form.getlist("procedimentoSolicitado")
        vinculados  = request.form.getlist("procedimentoVinculado")
        nao_enviar  = request.form.getlist("naoEnviar")
        procs = []
        maxlen = max(len(solicitados), len(vinculados), len(nao_enviar or []))
        for i in range(maxlen):
            sol = solicitados[i] if i < len(solicitados) else ""
            vin = vinculados[i]  if i < len(vinculados)  else ""
            ne  = False
            if nao_enviar and i < len(nao_enviar):
                ne = str(nao_enviar[i]).lower() in ("on", "1", "true", "yes")
            procs.append({"solicitado": sol, "vinculado": vin, "naoEnviar": ne})
        data["procedimentos"] = procs

    if not data:
        return jsonify({"status": "error", "msg": "Nenhum dado recebido (JSON ou FORM).", "steps": steps}), 400

    conn_sql = cur_sql = conn_mysql = cur_mysql = None

    try:
        steps.append("Recebendo payload ok")
        solicitacao_id = str(data.get("solicitacaoId") or "").strip()
        if not solicitacao_id:
            steps.append("❌ solicitacaoId ausente")
            return jsonify({"status": "error", "msg": "SolicitacaoID não informado.", "steps": steps}), 400

        steps.append(f"Solicitação: {solicitacao_id}")

        # ==========================================================
        # 0️⃣ Abrir conexões e iniciar transações
        # ==========================================================
        # SQL Server
        steps.append("Abrindo conexão SQL Server e iniciando transação")
        conn_sql = get_sqlserver_connection()
        conn_sql.autocommit = False
        cur_sql = conn_sql.cursor()

        # MySQL
        steps.append("Abrindo conexão MySQL e iniciando transação")
        conn_mysql = get_mysql_connection()
        conn_mysql.autocommit = False
        cur_mysql = conn_mysql.cursor()

        # Dados de usuário (sessão)
        usuario_id = session.get("usuario_id")
        usuario_nome = session.get("user", {}).get("Nome", "Desconhecido")

        # ==========================================================
        # 1️⃣ SQL Server — Inserir Cirurgia + Produtos + Anexos
        # ==========================================================
        cur_sql.execute("SELECT ISNULL(MAX(CIR_Num), 0) + 1 FROM Cirurgia")
        novo_cir = cur_sql.fetchone()[0]
        cur_sql.execute("SELECT ISNULL(MAX(PRC_Isn), 0) + 1 FROM ProdCirurgia")
        novo_prc = cur_sql.fetchone()[0]

        cur_sql.execute("UPDATE Codigo SET COD_ProxValor=? WHERE COD_NomeCampo LIKE '%CIR_Num%'", (novo_cir,))
        cur_sql.execute("UPDATE Codigo SET COD_ProxValor=? WHERE COD_NomeCampo LIKE '%PRC_Isn%'", (novo_prc,))
        steps.append(f"Atualizada tabela Codigo (CIR_Num={novo_cir}, PRC_Isn={novo_prc})")

        fone = (data.get("telefonePaciente") or "").strip()[:15]
        data_cirurgia = (data.get("dataCirurgia") or "").strip()
        if not data_cirurgia:
            raise Exception("Data da cirurgia não informada.")

        def hhmm(x):
            if not x:
                return ""
            parts = x.split(":")
            return (parts[0] + (parts[1] if len(parts) > 1 else "00"))[:4]

        hora_ini = hhmm(data.get("horaInicio") or "")
        hora_fim = hhmm(data.get("horaFim") or "")

        obs_usuario = (data.get("observacao") or "").strip()
        observacao_final = f"Solicitação: {solicitacao_id}\n-----------------------------\nAgendamento gerado pelo SGC."
        if obs_usuario:
            observacao_final += f"\n-----------------------------\nObservações adicionais:\n{obs_usuario}"

        cirurgiao_str = (data.get("cirurgiao") or "").strip()
        anestesista_str = (data.get("anestesista") or "").strip()
        med_cir_cod = (cirurgiao_str.split(" - ")[0] if " - " in cirurgiao_str else cirurgiao_str or "0").strip()
        med_cir_nome = (cirurgiao_str.split(" - ")[1] if " - " in cirurgiao_str else "").strip()
        med_ane_cod = (anestesista_str.split(" - ")[0] if " - " in anestesista_str else anestesista_str or "0").strip()

        convenio_cod  = data.get("convenioCodigo") or 1
        sala_cod      = (data.get("salaCodigo") or "01").strip()
        anestesia_cod = data.get("anestesiaCodigo") or 1

        # 🔹 Inserir Cirurgia
        cur_sql.execute("""
            INSERT INTO Cirurgia (
                CIR_Num, CIR_Data, CIR_IniPrev, CIR_FimPrev,
                CIR_CON_Cod, CIR_PAC_Cod, CIR_NomePac, CIR_FonePac,
                CIR_TAN_Cod, CIR_TCI_Cod, CIR_SCI_Cod,
                CIR_MED_Cir, CIR_NomeMedCir, CIR_MED_Ane,
                CIR_Obs, CIR_Status, CIR_StaCong, CIR_StaFat
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'A', 0, 0)
        """, (
            novo_cir, data_cirurgia, hora_ini, hora_fim,
            convenio_cod, data.get("pacienteCodigo"), data.get("pacienteNome"), fone,
            anestesia_cod, 1, sala_cod,
            int(med_cir_cod) if med_cir_cod.isdigit() else 0,
            med_cir_nome,
            int(med_ane_cod) if med_ane_cod.isdigit() else 0,
            observacao_final
        ))

        # 🔹 Inserir Produtos
        passos_prod = 0
        for p in (data.get("procedimentos") or []):
            if p.get("naoEnviar"):
                continue
            cod_proc = (p.get("vinculado") or p.get("solicitado") or "").split(" - ")[0].strip()
            if cod_proc:
                cur_sql.execute("""
                    INSERT INTO ProdCirurgia (
                        PRC_Isn, PRC_CIR_Num, PRC_PRO_Cod, PRC_Qtde,
                        PRC_CPO_Cod, PRC_VAC_Cod, PRC_TecUtilizada, PRC_FormaPag
                    )
                    VALUES (?, ?, ?, 1, 'OD', 3, 1, 1)
                """, (novo_prc, novo_cir, cod_proc))
                passos_prod += 1
                novo_prc += 1

        steps.append(f"Inseridos {passos_prod} produtos na cirurgia {novo_cir}")

        # 🔹 Sincronizar Anexos
        steps.append("Sincronizando anexos com ANX_CodFatoGerador=CIR_Num")
        ax = sincronizar_anexos(solicitacao_id, novo_cir, conn_sql=conn_sql, cur_sql=cur_sql)
        if ax.get("error"):
            raise Exception(f"Erro ao sincronizar anexos: {ax['error']}")

        steps.append("SQL Server OK (Cirurgia+Produtos+Anexos) — aguardando MySQL")

        # ==========================================================
        # 🔖 1️⃣.5 — Inserir Anotação no Naja (comentários selecionados)
        # ==========================================================
        def montar_texto_anotacao(cur_mysql, solicitacao_id, comentarios):
            """
            Monta o texto da anotação: "Usuario - Data : Comentario", um por linha.
            Aceita lista de {UsuarioNome, DataRegistro, ComentarioTexto}, lista de strings ou string.
            """
            if not comentarios:
                return None

            if isinstance(comentarios, str):
                s = comentarios.strip()
                return s if s else None

            if not isinstance(comentarios, list):
                return None

            linhas = []
            for c in comentarios:
                if isinstance(c, dict):
                    u = (c.get("UsuarioNome") or "Usuário").strip()
                    d = (c.get("DataRegistro") or "").strip()
                    t = (c.get("ComentarioTexto") or "").strip()
                    if not t:
                        continue
                    if d:
                        linhas.append(f"{u} - {d} : {t}")
                    else:
                        linhas.append(f"{u} : {t}")
                elif c and str(c).strip():
                    linhas.append(f"- {str(c).strip()}")
            return "\n".join(linhas) if linhas else None
                


        # ==========================================
        # 🔹 Dados recebidos do frontend
        # ==========================================
        json_data = request.get_json(silent=True) or {}

        comentarios_selecionados = json_data.get("comentarios", [])

        # ==========================================
        # 🔖 Inserir Anotação no Naja
        # ==========================================
        texto_anotacao = montar_texto_anotacao(
            cur_mysql,
            solicitacao_id,
            comentarios_selecionados
        )

        if texto_anotacao:
            steps.append("Gerando anotação no Naja com comentários selecionados")

            cur_sql.execute("SELECT ISNULL(MAX(ANT_Isn), 0) + 1 FROM Anotacao")
            novo_ant = cur_sql.fetchone()[0]

            cur_sql.execute("""
                INSERT INTO Anotacao (
                    ANT_Isn,
                    ANT_FatoGerador,
                    ANT_CodFatoGerador,
                    ANT_Texto,
                    ANT_USU_Criador,
                    ANT_TpAnotacao,
                    ANT_Status,
                    ANT_DtHrCriacao
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, GETDATE())
            """, (
                novo_ant,
                1,
                str(novo_cir),
                texto_anotacao,
                usuario_id or 1,
                1,
                1
            ))

            cur_sql.execute("SELECT MAX(ANT_Isn) FROM Anotacao")
            max_ant = (cur_sql.fetchone() or [0])[0]
            cur_sql.execute(
                "UPDATE Codigo SET COD_ProxValor=? WHERE COD_NomeCampo LIKE '%ANT_Isn%'",
                (max_ant,)
            )

            steps.append(f"Anotação {novo_ant} inserida no Naja")
        else:
            steps.append("Nenhum comentário selecionado — anotação não criada")


        # ==========================================================
        # 2️⃣ MySQL — Auditoria + Atualizar Solicitacao + Status
        # ==========================================================
        # SET @usuario_id (se usado por triggers)
        cur_mysql.execute("SET @usuario_id = %s", (usuario_id or 0,))

        # 🧾 LOG — Registrar que o usuário enviou a cirurgia ao Naja
        descricao_envio = (
            f"Usuário {usuario_nome} enviou a cirurgia nº {novo_cir} ao Naja "
            f"em {datetime.now().strftime('%d/%m/%Y %H:%M:%S')}."
        )

        cur_mysql.execute("""
            INSERT INTO auditoria (SolicitacaoID, UsuarioID, Modulo, Acao, Descricao, Origem)
            VALUES (%s, %s, 'Cirurgia', 'ENVIO_NAJA', %s, 'SGC')
        """, (solicitacao_id, usuario_id, descricao_envio))
        steps.append("Auditoria ENVIO_NAJA registrada")

        # Atualizar solicitacoes com CIR_Num e horários
        cur_mysql.execute("""
            UPDATE solicitacoes 
               SET CirurgiaISN=%s,
                   DataCirurgia=%s,
                   CIR_HoraIni=%s,
                   CIR_HoraFim=%s
             WHERE SolicitacaoID=%s
        """, (
            novo_cir,
            data_cirurgia,
            hora_ini,   # formato HHMM
            hora_fim,
            solicitacao_id
        ))
        steps.append("Tabela solicitacoes atualizada com CIR_Num, Data e Horários")

        # 🔹 Log de auditoria "UPDATE"
        cur_mysql.execute("""
            INSERT INTO auditoria (SolicitacaoID, UsuarioID, Modulo, Acao, Descricao, Origem)
            VALUES (%s, %s, 'Cirurgia', 'UPDATE',
                    CONCAT('Cirurgia vinculada com CIR_Num ', %s, ' pelo usuário ', %s, ' em ', NOW()), 'SGC')
        """, (solicitacao_id, usuario_id, novo_cir, usuario_nome))
        steps.append("Auditoria UPDATE (vinculo de cirurgia) registrada")

        # ==========================================================
        # 3️⃣ Atualizar Status (12 → 14) + agendamentos
        # ==========================================================
        cur_mysql.execute("""
            SELECT StatusID FROM autorizacaostatushistorico
             WHERE SolicitacaoID=%s
             ORDER BY Posicao DESC, DataRegistro DESC
             LIMIT 1
        """, (solicitacao_id,))
        r = cur_mysql.fetchone()
        status_atual = r[0] if r else None

        if status_atual == 12:
            # Próxima posição
            cur_mysql.execute("""
                SELECT COALESCE(MAX(Posicao), 0) + 1 
                  FROM autorizacaostatushistorico 
                 WHERE SolicitacaoID=%s
            """, (solicitacao_id,))
            nova_pos = cur_mysql.fetchone()[0]

            # Inserir histórico 14
            cur_mysql.execute("""
                INSERT INTO autorizacaostatushistorico 
                    (SolicitacaoID, StatusID, Comentario, DataRegistro, Posicao)
                VALUES (%s, 14, %s, NOW(), %s)
            """, (solicitacao_id, f"Cirurgia agendada (CIR_Num {novo_cir})", nova_pos))
            novo_hist_id = cur_mysql.lastrowid

            # Atualizar tabela autorizacao
            cur_mysql.execute("""
                INSERT INTO autorizacao 
                    (SolicitacaoID, StatusHistoricoID, StatusID, DataRegistro, Comentario)
                VALUES (%s, %s, %s, NOW(), %s)
                ON DUPLICATE KEY UPDATE
                    StatusID = VALUES(StatusID),
                    StatusHistoricoID = VALUES(StatusHistoricoID),
                    DataRegistro = VALUES(DataRegistro),
                    Comentario = VALUES(Comentario)
            """, (solicitacao_id, novo_hist_id, 14, "Cirurgia Agendada"))

            # Atualizar agendamentos
            cur_mysql.execute("""
                UPDATE agendamentos 
                   SET StatusAgendamento = 'Cirurgia Agendada' 
                 WHERE SolicitacaoID = %s
            """, (solicitacao_id,))

            # Auditoria do status
            cur_mysql.execute("""
                INSERT INTO auditoria (SolicitacaoID, UsuarioID, Modulo, Acao, Descricao, Origem)
                VALUES (%s, %s, 'Cirurgia', 'STATUS',
                        CONCAT('Status movido automaticamente 12 → 14 (Cirurgia agendada) pelo usuário ', %s, ' em ', NOW()), 'SGC')
            """, (solicitacao_id, usuario_id, usuario_nome))

            steps.append("Status 12 → 14 atualizado + agendamentos e auditoria de status")

        else:
            steps.append(f"Status atual não é 12 (status_atual={status_atual}), não movido para 14.")



        # ==========================================================
        # 4️⃣ COMMIT GLOBAL — só aqui grava de verdade
        # ==========================================================
        conn_mysql.commit()
        conn_sql.commit()
        steps.append("✔️ Commit global realizado (SQL Server + MySQL)")

        origem = (data.get("origem") or "").lower()
        redirect_url = "/autorizacao_orientador"

        return jsonify({
            "status": "ok",
            "msg": f"✅ Cirurgia nº {novo_cir} inserida e anexos vinculados.",
            "redirect": redirect_url,
            "steps": steps
        })

    except Exception as e:
        # Se der qualquer erro: rollback nos dois
        if conn_sql:
            try:
                conn_sql.rollback()
            except Exception:
                pass
        if conn_mysql:
            try:
                conn_mysql.rollback()
            except Exception:
                pass

        import traceback; traceback.print_exc()
        steps.append(f"❌ EXCEPTION: {str(e)}")

        return jsonify({"status": "error", "msg": str(e), "steps": steps}), 500

    finally:
        if cur_sql:
            cur_sql.close()
        if conn_sql:
            try:
                conn_sql.autocommit = True
            except Exception:
                pass
            conn_sql.close()

        if cur_mysql:
            cur_mysql.close()
        if conn_mysql:
            conn_mysql.close()
