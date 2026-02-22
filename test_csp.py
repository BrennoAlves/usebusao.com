from fastapi.testclient import TestClient
from app.main import app

client = TestClient(app)
response = client.get("/")

csp = response.headers.get("Content-Security-Policy")
print(f"CSP Configured: {csp}")
