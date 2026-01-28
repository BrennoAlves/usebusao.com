import sys
import asyncio
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker, joinedload
from app.config import get_settings
from app.database import get_sync_database_url
from app.models import Rota, Horario, Empresa

def check_empty_routes():
    settings = get_settings()
    # Convert async URL to sync URL for this debug script
    db_url = get_sync_database_url()
    
    engine = create_engine(db_url)
    Session = sessionmaker(bind=engine)
    db = Session()
    
    try:
        # Get all routes with their company
        routes = db.query(Rota).options(joinedload(Rota.empresa)).all()
        
        empty_routes = []
        for route in routes:
            schedule_count = db.query(Horario).filter(Horario.rota_id == route.id).count()
            if schedule_count == 0:
                empty_routes.append(route)
        
        print(f"Total routes found: {len(routes)}")
        print(f"Routes with 0 schedules: {len(empty_routes)}")
        
        if empty_routes:
            print("\n--- Empty Routes ---")
            by_company = {}
            for route in empty_routes:
                company_name = route.empresa.nome if route.empresa else "Unknown"
                if company_name not in by_company:
                    by_company[company_name] = []
                by_company[company_name].append(route)
            
            for company, routes in by_company.items():
                print(f"\nCompany: {company} ({len(routes)} routes)")
                for r in routes:
                    print(f"  - [{r.id}] {r.numero} - {r.nome} (Active: {r.ativa}) - Updated: {r.updated_at}")
                    
    except Exception as e:
        print(f"An error occurred: {e}")
    finally:
        db.close()

if __name__ == "__main__":
    check_empty_routes()
