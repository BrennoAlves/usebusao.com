from app.models.rota import Rota

def test_rota_creation_defaults():
    """Test basic creation and defaults of Rota model."""
    rota = Rota(
        numero="100",
        nome="Teste Rota",
        empresa_id=1
    )
    
    assert rota.numero == "100"
    assert rota.nome == "Teste Rota"
    assert rota.empresa_id == 1
    # Note: SQLAlchemy defaults are not applied until flush/commit or if explicitly set in __init__
    # so rota.ativa will be None here in a unit test without DB.

def test_rota_values():
    """Test setting implicit values."""
    rota = Rota(
        numero="200",
        nome="Rota 2",
        empresa_id=1,
        ativa=False,
        origem="A",
        destino="B"
    )
    assert rota.ativa is False
    assert rota.origem == "A"
    assert rota.destino == "B"
