"""Evalúa la búsqueda de anuncios de competidores contra la verdad revisada a mano (scripts/verdad.json).

Pide cada caso a un playground que esté corriendo, con refresh=1 (sin la caché de anuncios; el caso trae
dominio, nombre y motivo, así que no hace falta leer marcas), de a un caso por vez, y compara con la verdad:

- recall: competidores que anuncian (en alguna fuente) mostrados con anuncios suyos;
- falso «no anuncia»: anuncia, las dos fuentes respondieron y no mostramos nada (objetivo 0);
- anunciante o página equivocada: mostramos anuncios de otro;
- volumen perdido: mostramos menos de la mitad de lo que la biblioteca tiene activo (hasta el tope de la tarjeta).

Uso: uv run python scripts/evaluar.py [--port 8767] [--out resultado.jsonl] [--only dominio ...]
       [--fuentes meta google] [--pausa segundos]
Con --fuentes se mide una sola (cuando la otra está bloqueada); --pausa espera entre casos (Meta frena
sin avisar si se le pide seguido). Con --out, los casos ya medidos no se vuelven a pedir.
"""

from __future__ import annotations

import argparse
import json
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import requests

VERDAD = Path(__file__).with_name("verdad.json")
CAP = {"meta": 12, "google": 8}  # tarjetas por competidor y fuente
SOURCES = ("meta", "google")


def ask(port: int, src: str, case: dict[str, Any]) -> dict[str, Any]:
    params = {"domain": case["dominio"], "name": case["nombre"], "country": case["pais"], "refresh": "1",
              "reason": case.get("motivo", ""), "brand": case.get("marca_nombre", "")}
    started = time.monotonic()
    try:
        body = requests.get(f"http://127.0.0.1:{port}/api/marca/{src}", params=params, timeout=600).json()
    except (requests.RequestException, ValueError) as exc:
        return {"error": f"{type(exc).__name__}: {exc}"[:200], "seconds": round(time.monotonic() - started, 1)}
    if "error" in body:
        return {"error": body["error"], "seconds": round(time.monotonic() - started, 1)}
    data = body["data"]
    who = data.get("page") or data.get("advertiser") or {}
    return {"id": who.get("id"), "name": who.get("name"), "note": who.get("note"), "n": len(data["ads"]),
            "shared": bool(data.get("shared")), "seconds": round(time.monotonic() - started, 1)}


def grade(truth: dict[str, Any], got: dict[str, Any], src: str) -> str:
    """ok, equivocado, perdido (anuncia y no lo mostramos), volumen (pocos), error o negativo (no anuncia y nada)."""
    if "error" in got:
        return "error"
    if got["n"]:
        if got["id"] not in truth["ids"]:
            return "equivocado"
        return "volumen" if got["n"] < min(CAP[src], truth["activos"]) / 2 else "ok"
    return "perdido" if truth["anuncia"] else "negativo"


def report(rows: list[dict[str, Any]], cases: dict[tuple[str, str], dict[str, Any]]) -> None:
    sources = [s for s in SOURCES if rows and s in rows[0]]

    def pairs(grade_: str) -> list[str]:
        return [f"{r['dominio']} {s}" for r in rows for s in sources if r[s]["grado"] == grade_]

    advertising = [r for r in rows if any(cases[(r["dominio"], r["pais"])][s]["anuncia"] for s in sources)]
    shown = [r for r in advertising if any(r[s]["grado"] in ("ok", "volumen") for s in sources)]
    false_no = [r["dominio"] for r in advertising if all(r[s]["grado"] in ("perdido", "negativo") for s in sources)]
    pct = 100 * len(shown) / len(advertising) if advertising else 100.0
    print(f"\nfuentes {', '.join(sources)}; casos {len(rows)}; anuncian {len(advertising)}")
    print(f"recall {len(shown)}/{len(advertising)} = {pct:.1f}%")
    print(f"falso «no anuncia» {len(false_no)}: {false_no}")
    for label, g in (("anunciante o página equivocada", "equivocado"), ("fuente que anuncia sin anuncios mostrados", "perdido"),
                     ("volumen perdido", "volumen"), ("errores (no respondió)", "error")):
        found = pairs(g)
        print(f"{label} {len(found)}: {found}")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8767)
    ap.add_argument("--out", default="")
    ap.add_argument("--verdad", default=str(VERDAD))
    ap.add_argument("--only", nargs="*", default=[])
    ap.add_argument("--report", default="", help="solo el informe de un --out anterior, sin pedir nada")
    ap.add_argument("--fuentes", nargs="*", default=list(SOURCES), choices=SOURCES)
    ap.add_argument("--pausa", type=float, default=0)
    ap.add_argument("--espera-limite", type=float, default=0,
                    help="si una fuente no responde (límite o bloqueo), esperar esto una sola vez y repetir el caso; la segunda vez, cortar")

    a = ap.parse_args()
    all_cases = json.loads(Path(a.verdad).read_text())["casos"]
    cases = {(c["dominio"], c["pais"]): c for c in all_cases if not a.only or c["dominio"] in a.only or c["marca"] in a.only}
    if a.report:
        rows = [json.loads(line) for line in Path(a.report).read_text().splitlines()]
        for r in rows:  # la verdad pudo cambiar: se vuelve a graduar
            for s in (s for s in SOURCES if s in r):
                r[s]["grado"] = grade(cases[(r["dominio"], r["pais"])][s], r[s], s)
        report([r for r in rows if (r["dominio"], r["pais"]) in cases], cases)
        return
    rows = [json.loads(line) for line in Path(a.out).read_text().splitlines()] if a.out and Path(a.out).exists() else []
    done = {(r["dominio"], r["pais"]) for r in rows}
    waited = False
    with ThreadPoolExecutor(2) as pool:  # Meta y Google del mismo caso a la vez; los casos, de a uno
        for key, case in cases.items():
            if key in done:
                continue
            got = dict(zip(a.fuentes, pool.map(lambda s, c=case: ask(a.port, s, c), a.fuentes)))
            if a.espera_limite and any("error" in g for g in got.values()):
                if waited:
                    print(f"{key}: otra vez sin respuesta después de esperar; corto acá", flush=True)
                    break
                print(f"{key}: sin respuesta ({got}); espero {a.espera_limite:.0f} s una sola vez", flush=True)
                waited = True
                time.sleep(a.espera_limite)
                got = dict(zip(a.fuentes, pool.map(lambda s, c=case: ask(a.port, s, c), a.fuentes)))
                if any("error" in g for g in got.values()):
                    print(f"{key}: sigue sin respuesta después de esperar; corto acá", flush=True)
                    break
            row = {"marca": case["marca"], "dominio": case["dominio"], "pais": case["pais"],
                   **{s: {**got[s], "grado": grade(case[s], got[s], s)} for s in a.fuentes}}
            rows.append(row)
            time.sleep(a.pausa)
            print(json.dumps(row, ensure_ascii=False), flush=True)
            if a.out:
                with open(a.out, "a") as f:
                    f.write(json.dumps(row, ensure_ascii=False) + "\n")
    report(rows, cases)


if __name__ == "__main__":
    main()
