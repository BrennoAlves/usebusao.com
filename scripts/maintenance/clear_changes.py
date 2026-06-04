"""Clear all schedule change records (mudancas_horarios).

Use this for v1.0 launch to remove false change alerts from previous
incorrect data.

Usage:
    python -m scripts.maintenance.clear_changes
"""

from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

from app.database import get_sync_database_url


def clear_changes():
    db_url = get_sync_database_url()
    engine = create_engine(db_url)
    Session = sessionmaker(bind=engine)
    db = Session()

    try:
        result = db.execute(text("SELECT COUNT(*) FROM mudancas_horarios"))
        count = result.scalar()
        print(f"Mudancas existentes: {count}")

        if count == 0:
            print("Nenhuma mudanca para limpar.")
            return

        db.execute(text("DELETE FROM mudancas_horarios"))
        db.commit()
        print(f"Removidas {count} mudancas. Tabela limpa para v1.0!")

    except Exception as e:
        print(f"Erro: {e}")
        db.rollback()
    finally:
        db.close()


if __name__ == "__main__":
    clear_changes()
