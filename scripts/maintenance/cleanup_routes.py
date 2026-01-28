import asyncio
from sqlalchemy import create_engine, select, delete
from sqlalchemy.orm import sessionmaker
from app.config import get_settings
from app.database import get_sync_database_url
from app.models import Rota, Horario, Empresa

def cleanup_empty_routes():
    settings = get_settings()
    db_url = get_sync_database_url()
    
    engine = create_engine(db_url)
    Session = sessionmaker(bind=engine)
    db = Session()
    
    try:
        print("Starting cleanup of empty routes...")
        
        # Find routes with 0 schedules
        routes = db.query(Rota).all()
        count = 0
        deleted_count = 0
        
        for route in routes:
            schedule_count = db.query(Horario).filter(Horario.rota_id == route.id).count()
            if schedule_count == 0:
                print(f"Deactivating route: [{route.id}] {route.numero} - {route.nome}")
                # We can either delete or deactivate. Deactivating is safer for now.
                # Actually, if they are "zombie" routes like "Linha 102" which is just an announcement, 
                # we might want to delete them if they have no other meaningful data.
                # But let's stick to deactivating to be safe, or setting active=False.
                
                if route.ativa:
                    route.ativa = False
                    count += 1
        
        db.commit()
        print(f"Deactivated {count} empty routes.")
        
    except Exception as e:
        print(f"An error occurred: {e}")
        db.rollback()
    finally:
        db.close()

if __name__ == "__main__":
    cleanup_empty_routes()
