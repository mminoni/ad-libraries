"""Corre la matriz de pruebas contra los servicios reales.

Uso: python scripts/matriz.py [plataforma ...]
Guarda cada salida cruda en resultados/<plataforma>/<caso>.json (con el comando) y
resume todo en resultados/matriz.md. Las llamadas van en serie, una plataforma por vez.
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "resultados"
CLI = str(ROOT / ".venv" / "bin" / "ad-libraries")

AR = [
    ("Mercado Pago", "mercadopago.com.ar"),
    ("Rappi", "rappi.com.ar"),
    ("Naranja X", "naranjax.com"),
    ("Frávega", "fravega.com"),
    ("PedidosYa", "pedidosya.com.ar"),
]
EU = [("Spotify", "FR"), ("booking.com", "DE")]
LIMIT = {"google": 3}

FIELDS = ["text", "title", "link", "media_urls", "first_shown", "last_shown", "placements", "country", "reach", "active"]


def cases() -> list[tuple[str, str]]:
    ar = [(q, "AR") for pair in AR for q in pair]
    return ar + EU


def slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def filled(ads: list[dict]) -> str:
    return ", ".join(f for f in FIELDS if any(a.get(f) not in (None, "", []) for a in ads)) or "—"


def main() -> None:
    platforms = sys.argv[1:] or ["meta", "apple", "tiktok", "google"]
    rows = []
    for platform in platforms:
        (OUT / platform).mkdir(parents=True, exist_ok=True)
        for query, country in cases():
            cmd = ["ad-libraries", "ads", platform, query, "--country", country, "--limit", str(LIMIT.get(platform, 5))]
            proc = subprocess.run([CLI, *cmd[1:]], check=False, capture_output=True, text=True)
            result = json.loads(proc.stdout)
            result["cmd"] = " ".join(f'"{c}"' if " " in c else c for c in cmd)
            (OUT / platform / f"{slug(query)}-{country}.json").write_text(json.dumps(result, ensure_ascii=False, indent=1))
            ads = result.get("ads", [])
            adv = result.get("advertiser") or {}
            rows.append({
                "platform": platform,
                "query": query,
                "country": country,
                "ok": "OK" if result["ok"] and ads else ("OK (0 anuncios)" if result["ok"] else "FAIL"),
                "seconds": result["seconds"],
                "advertiser": f"{adv.get('name', '')} ({adv.get('id', '')})" if adv else "—",
                "ads": len(ads),
                "fields": filled(ads),
                "error": result.get("error", ""),
            })
            print(json.dumps(rows[-1], ensure_ascii=False), flush=True)
    table = ["| Fuente | Consulta | País | Resultado | Seg. | Anunciante elegido | Anuncios | Campos con datos | Error |", "|---|---|---|---|---|---|---|---|---|"]
    for r in rows:
        error = r["error"].replace("|", "\\|").replace("\n", " ")[:220]
        table.append(f"| {r['platform']} | {r['query']} | {r['country']} | {r['ok']} | {r['seconds']} | {r['advertiser']} | {r['ads']} | {r['fields']} | {error} |")
    name = "matriz-" + "-".join(platforms) + ".md"
    (OUT / name).write_text("\n".join(table) + "\n")


if __name__ == "__main__":
    main()
