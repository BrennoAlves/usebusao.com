from app.services.estatisticas import EstatisticasService


def test_normalizar_origem_valida():
    assert EstatisticasService.normalizar_origem("Cartaz Centro") == "cartaz_centro"
    assert EstatisticasService.normalizar_origem("QR-CARNAVAL_2026") == "qr-carnaval_2026"


def test_normalizar_origem_bloqueia_payload_url_e_metadata():
    assert EstatisticasService.normalizar_origem("http://169.254.169.254/latest/meta-data/iam/security-credentials") is None
    assert EstatisticasService.normalizar_origem("https://example.com/?source=abc") is None
    assert EstatisticasService.normalizar_origem("../etc/passwd") is None


def test_normalizar_origem_limita_tamanho():
    origem = "a" * 80
    normalizada = EstatisticasService.normalizar_origem(origem)
    assert normalizada is not None
    assert len(normalizada) == 50
