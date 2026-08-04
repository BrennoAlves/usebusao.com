"""Endpoints de SEO: robots.txt, sitemap.xml, ads.txt, favicon, service worker
e as imagens de compartilhamento (Open Graph) geradas por linha."""

from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Response
from fastapi.responses import FileResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from ..database import get_db
from ..models import Rota
from ..services.corredores import agrupar_corredores
from ..services.og_image import gerar_card_rota
from ..utils.cache import cache_1h
from ..utils.cores import cor_linha
from ..utils.timeutils import agora_sp

router = APIRouter()

_APP_PATH = Path(__file__).parent.parent


@router.get("/robots.txt", response_class=Response, include_in_schema=False)
async def robots_txt():
    # Nunca listar /adoado aqui: o painel é "secreto por obscuridade" e um
    # Disallow publicaria o caminho. As páginas admin trazem <meta robots noindex>
    # e exigem autenticação, então não são indexadas mesmo sem entrada no robots.
    content = (
        "User-agent: *\n"
        "Allow: /\n"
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


@router.get("/og/rota/{slug}.png", include_in_schema=False)
async def og_rota(slug: str, db: AsyncSession = Depends(get_db)):
    """Card de compartilhamento da linha, usado no ``og:image`` da página.

    Cache longo de propósito: o WhatsApp e o Facebook guardam a imagem por
    muito tempo de qualquer jeito, e o conteúdo do card só muda quando a linha
    muda de nome.
    """
    rota = (
        await db.execute(select(Rota).options(selectinload(Rota.empresa)).where(Rota.slug == slug))
    ).scalar_one_or_none()
    if not rota:
        raise HTTPException(status_code=404, detail="Rota não encontrada")

    png = gerar_card_rota(
        numero=rota.numero,
        nome=rota.nome,
        empresa=rota.empresa.nome if rota.empresa else "",
        origem=rota.origem,
        destino=rota.destino,
        cor=cor_linha(rota.numero),
    )
    return Response(
        content=png,
        media_type="image/png",
        headers={"Cache-Control": "public, max-age=86400"},
    )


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
    today = agora_sp().strftime("%Y-%m-%d")

    xml = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">',
    ]

    static_routes = [
        ("/", "daily", "1.0"),
        ("/rotas", "weekly", "0.8"),
        ("/corredores", "weekly", "0.8"),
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
        result = await db.execute(
            select(Rota).options(selectinload(Rota.empresa)).where(Rota.ativa == True)  # noqa: E712
        )
        rotas = result.scalars().all()
        for rota in rotas:
            updated = rota.updated_at.strftime("%Y-%m-%d") if rota.updated_at else today
            xml.append(
                f"\n    <url>\n        <loc>{base_url}/rota/{rota.slug}</loc>\n"
                f"        <lastmod>{updated}</lastmod>\n"
                f"        <changefreq>weekly</changefreq>\n"
                f"        <priority>0.9</priority>\n    </url>"
            )

        # Corredores: a página que responde "como vou de X para Y", que é a
        # forma como as pessoas de fato buscam. São ~30 URLs derivadas das
        # próprias rotas — não é geração combinatória de páginas rasas.
        for slug in sorted(agrupar_corredores(rotas)):
            xml.append(
                f"\n    <url>\n        <loc>{base_url}/corredor/{slug}</loc>\n"
                f"        <lastmod>{today}</lastmod>\n"
                f"        <changefreq>weekly</changefreq>\n"
                f"        <priority>0.8</priority>\n    </url>"
            )

        # /empresa/{slug} foi consolidado em /rotas?viacao= (301) no redesign v2 —
        # não entra mais no sitemap (evita URLs que só redirecionam / conteúdo duplicado).
        break

    xml.append("\n</urlset>")
    return "".join(xml)
