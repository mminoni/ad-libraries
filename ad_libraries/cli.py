"""CLI: `ad-libraries search|ads <plataforma> <consulta>`; imprime JSON."""

from __future__ import annotations

import argparse
import json
import sys
import time

from .apple import AppleSource
from .google import GoogleSource
from .meta import MetaSource
from .models import SourceError
from .tiktok import TikTokSource

SOURCES = {"meta": MetaSource, "google": GoogleSource, "tiktok": TikTokSource, "apple": AppleSource}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="ad-libraries")
    parser.add_argument("command", choices=["search", "ads"])
    parser.add_argument("platform", choices=sorted(SOURCES))
    parser.add_argument("query", help="nombre, dominio o id del anunciante")
    parser.add_argument("--country", default="AR", help="ISO-2 (Apple y TikTok: solo UE/EEE)")
    parser.add_argument("--all", action="store_true", help="incluir anuncios inactivos")
    parser.add_argument("--limit", type=int, default=10)
    args = parser.parse_args(argv)

    started = time.monotonic()
    out: dict = {"platform": args.platform, "command": args.command, "query": args.query, "country": args.country}
    try:
        source = SOURCES[args.platform]()
        advertisers = source.search_advertiser(args.query, country=args.country)
        out["advertisers"] = [a.to_dict() for a in advertisers]
        if args.command == "ads":
            if not advertisers:
                raise SourceError(f"ningún anunciante coincide con {args.query!r}")
            out["advertiser"] = advertisers[0].to_dict()
            ads = source.list_ads(advertisers[0], country=args.country, active_only=not args.all, limit=args.limit)
            out["ads"] = [a.to_dict() for a in ads]
        out["ok"] = True
    except Exception as exc:  # el informe registra el error exacto de cada fuente
        out["ok"] = False
        out["error"] = f"{type(exc).__name__}: {exc}"
    out["seconds"] = round(time.monotonic() - started, 1)
    json.dump(out, sys.stdout, ensure_ascii=False, indent=1)
    print()
    return 0 if out["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
