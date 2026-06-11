"""Endpoints de SEO: robots.txt, sitemap.xml, ads.txt, favicon, service worker."""

from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Response
from fastapi.responses import FileResponse
from sqlalchemy import select

from ..database import get_db
from ..models import Empresa, Rota
from ..utils.cache import cache_1h

router = APIRouter()

_APP_PATH = Path(__file__).parent.parent


@router.get("/robots.txt", response_class=Response, include_in_schema=False)
async def robots_txt():
    content = (
        "User-agent: *\n"
        "Allow: /\n"
        "Disallow: /adoado/\n"
        "Disallow: /adote/enviar\n"
        "Disallow: /api/\n"
        "Disallow: /busca\n"
        "Sitemap: https://usebusao.com/sitemap.xml\n"
    )
    return Response(content=content, media_type="text/plain")


@router.get("/ads.txt", response_class=Response, include_in_schema=False)
async def ads_txt():
    content = "google.com, pub-8618336741097903, DIRECT, f08c47fec0942fa0"
    return Response(content=content, media_type="text/plain")


@router.get("/sw.js", include_in_schema=False)
async def service_worker():
    return FileResponse(_APP_PATH / "static/sw.js", media_type="application/javascript")


@router.get("/favicon.ico", include_in_schema=False)
async def favicon_ico():
    return FileResponse(_APP_PATH / "static/img/icon-192.png", media_type="image/png")


@router.get("/sitemap.xml", response_class=Response, include_in_schema=False)
async def sitemap_xml():
    content = await _gerar_sitemap()
    return Response(
        content=content,
        media_type="application/xml",
        headers={"Cache-Control": "public, max-age=3600"},
    )


@cache_1h
async def _gerar_sitemap() -> str:
    base_url = "https://usebusao.com"
    # Data local de São Paulo, explícita — não depende do fuso do servidor.
    today = datetime.now(ZoneInfo("America/Sao_Paulo")).strftime("%Y-%m-%d")

    xml = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">',
    ]

    static_routes = [
        ("/", "daily", "1.0"),
        ("/rotas", "weekly", "0.8"),
        ("/adote", "daily", "0.7"),
        ("/sobre", "monthly", "0.6"),
        ("/privacidade", "monthly", "0.5"),
        ("/contato", "monthly", "0.5"),
    ]
    for path, freq, prio in static_routes:
        xml.append(
            f"\n    <url>\n        <loc>{base_url}{path}</loc>\n"
            f"        <lastmod>{today}</lastmod>\n"
            f"        <changefreq>{freq}</changefreq>\n"
            f"        <priority>{prio}</priority>\n    </url>"
        )

    async for db in get_db():
        result = await db.execute(select(Rota).where(Rota.ativa == True))  # noqa: E712
        for rota in result.scalars().all():
            updated = rota.updated_at.strftime("%Y-%m-%d") if rota.updated_at else today
            xml.append(
                f"\n    <url>\n        <loc>{base_url}/rota/{rota.slug}</loc>\n"
                f"        <lastmod>{updated}</lastmod>\n"
                f"        <changefreq>weekly</changefreq>\n"
                f"        <priority>0.9</priority>\n    </url>"
            )

        result = await db.execute(select(Empresa).where(Empresa.ativa == True))  # noqa: E712
        for empresa in result.scalars().all():
            updated = (
                empresa.ultima_atualizacao.strftime("%Y-%m-%d")
                if empresa.ultima_atualizacao
                else today
            )
            xml.append(
                f"\n    <url>\n        <loc>{base_url}/empresa/{empresa.slug}</loc>\n"
                f"        <lastmod>{updated}</lastmod>\n"
                f"        <changefreq>weekly</changefreq>\n"
                f"        <priority>0.8</priority>\n    </url>"
            )
        break

    xml.append("\n</urlset>")
    return "".join(xml)
