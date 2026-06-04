"""Atualiza horários da rota 130 (Biquinha/CTAN) manualmente.

O PDF no site da Del Rei está desatualizado. Os horários novos foram
obtidos do Instagram da viação (março 2026).

Usage:
    python -m scripts.maintenance.update_route_130
"""

from datetime import datetime

from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

from app.database import get_sync_database_url

# Horários segunda à sexta — Saída da Biquinha
BIQUINHA = [
    ("06:15", "T/V.MAT"),
    ("07:10", "V.MAT"),
    ("07:15", "SÃO FRANCISCO"),
    ("09:10", "DIRETO"),
    ("09:10", "V.MAT"),
    ("09:15", "DIRETO"),
    ("12:05", "DIRETO"),
    ("12:10", "DIRETO"),
    ("12:10", "V.MAT"),
    ("12:45", "DIRETO"),
    ("14:25", "DIRETO"),
    ("14:25", "V.MAT"),
    ("16:15", "DIRETO"),
    ("16:15", "V.MAT"),
    ("17:50", "DIRETO"),
    ("18:10", "DIRETO"),
    ("18:10", "V.MAT"),
    ("18:45", "DIRETO"),
    ("20:10", "DIRETO"),
]

# Horários segunda à sexta — Saída do CTAN
CTAN = [
    ("08:00", "C.MAT"),
    ("10:15", "C.MAT"),
    ("12:15", "DIRETO"),
    ("12:15", "C.MAT"),
    ("13:15", "DIRETO"),
    ("15:30", "DIRETO"),
    ("16:10", "C.MAT"),
    ("17:15", "DIRETO"),
    ("17:15", "C.MAT"),
    ("17:25", "DIRETO"),
    ("18:20", "DIRETO"),
    ("19:20", "C.MAT"),
    ("21:20", "B.DIRETO"),
    ("21:20", "C.MAT"),
    ("22:20", "DIRETO"),
    ("22:20", "C.MAT"),
    ("22:55", "AA/SS/CTAN/DIRETO"),
    ("23:10", "DB/MAT/BONFIM"),
]

LEGENDAS = """T/V.MAT: Saída do Lenheiro via Matosinhos. Pertence à Linha 112.
SÃO FRANCISCO: Saída da Igreja São Francisco, direto até CTAN. Pertence à Linha 114.
V.MAT: Saída da Biquinha, com percurso via Matosinhos até o CTAN.
C.MAT: Saída do CTAN, com percurso via Matosinhos até o Biquinha.
B.DIRETO: Saída do CTAN, com percurso direto até o Biquinha. Pertence à Linha 111.
DIRETO: Saída da Biquinha, com percurso direto até o CTAN. Pertence à Linha 112.
DB/MAT/BONFIM: Saída do CTAN segue via Matosinhos, Dom Bosco e Bonfim. Pertence à Linha 113.
AA/SS/CTAN/DIRETO: Percurso parte do Alto das Águas, passando pelo Portal Vila Rica e Solar da Serra. O ônibus vai para o CTAN e depois segue direto para os Lenheiros."""

DIAS_UTEIS = [0, 1, 2, 3, 4]  # seg=0 ... sex=4


def update_route_130():
    db_url = get_sync_database_url()
    engine = create_engine(db_url)
    Session = sessionmaker(bind=engine)
    db = Session()

    try:
        # 1. Buscar rota 130
        result = db.execute(text("SELECT id, numero, nome FROM rotas WHERE numero = '130'"))
        rota = result.fetchone()
        if not rota:
            print("ERRO: Rota 130 não encontrada no banco!")
            return
        rota_id = rota[0]
        print(f"Rota encontrada: id={rota_id}, numero={rota[1]}, nome={rota[2]}")

        # 2. Contar horários existentes
        result = db.execute(
            text("SELECT COUNT(*) FROM horarios WHERE rota_id = :rid"), {"rid": rota_id}
        )
        count_antes = result.scalar()
        print(f"Horários existentes: {count_antes}")

        # 3. Deletar TODOS os horários (rota só opera seg-sex)
        db.execute(text("DELETE FROM horarios WHERE rota_id = :rid"), {"rid": rota_id})
        print(f"Deletados {count_antes} horários.")

        # 4. Inserir novos horários
        now = datetime.utcnow().isoformat()
        inseridos = 0

        for hora_str, nota in BIQUINHA:
            for dia in DIAS_UTEIS:
                db.execute(
                    text(
                        "INSERT INTO horarios (rota_id, dia_semana, hora, observacao, nota, created_at, updated_at) "
                        "VALUES (:rid, :dia, :hora, :obs, :nota, :now, :now)"
                    ),
                    {
                        "rid": rota_id,
                        "dia": dia,
                        "hora": hora_str,
                        "obs": "Saída de BIQUINHA",
                        "nota": nota,
                        "now": now,
                    },
                )
                inseridos += 1

        for hora_str, nota in CTAN:
            for dia in DIAS_UTEIS:
                db.execute(
                    text(
                        "INSERT INTO horarios (rota_id, dia_semana, hora, observacao, nota, created_at, updated_at) "
                        "VALUES (:rid, :dia, :hora, :obs, :nota, :now, :now)"
                    ),
                    {
                        "rid": rota_id,
                        "dia": dia,
                        "hora": hora_str,
                        "obs": "Saída de CTAN",
                        "nota": nota,
                        "now": now,
                    },
                )
                inseridos += 1

        print(
            f"Inseridos {inseridos} horários ({len(BIQUINHA)} Biquinha + {len(CTAN)} CTAN × 5 dias)."
        )

        # 5. Limpar content_hash para forçar re-scrape quando skip expirar
        db.execute(text("UPDATE rotas SET content_hash = NULL WHERE id = :rid"), {"rid": rota_id})

        # 6. Atualizar observações da rota com legendas
        db.execute(
            text("UPDATE rotas SET observacoes = :obs WHERE id = :rid"),
            {"rid": rota_id, "obs": LEGENDAS},
        )

        db.commit()
        print("Commit realizado com sucesso!")

        # 7. Verificação
        result = db.execute(
            text("SELECT COUNT(*) FROM horarios WHERE rota_id = :rid"), {"rid": rota_id}
        )
        count_depois = result.scalar()
        print(f"\nResumo: {count_antes} → {count_depois} horários")

        # Mostrar amostra (segunda-feira)
        print("\n--- Amostra (segunda-feira, dia_semana=0) ---")
        result = db.execute(
            text(
                "SELECT hora, observacao, nota FROM horarios "
                "WHERE rota_id = :rid AND dia_semana = 0 ORDER BY observacao, hora"
            ),
            {"rid": rota_id},
        )
        for row in result:
            print(f"  {row[0]}  {row[1]:20s}  {row[2]}")

    except Exception as e:
        print(f"ERRO: {e}")
        db.rollback()
        raise
    finally:
        db.close()


if __name__ == "__main__":
    update_route_130()
