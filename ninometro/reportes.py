"""Pestaña "Reporte diario": un post por update (excesos de lluvia y sequías) leído de reportes_diarios/.

Fuentes, en este orden (decisión 2026-11-02, ver registro):
1. Registros acumulados subidos por la usuaria (registro_resumenes_*.md): histórico hasta el 2-nov.
2. titulares_sequias.json: titulares de conclusión redactados para los días de sequías que no tenían uno.
3. publicados/AAAA-MM-DD_<lluvias|sequias>.md: un archivo por update, con "## <fecha> — <tema>" y "### Titular".
   Si un día está en (1) y en (3), vale (3).
Se excluyen la bitácora técnica de sequías y las secciones de aprendizajes.
"""
from __future__ import annotations

import html
import json
import re
from datetime import date
from pathlib import Path

MES = {"enero": 1, "febrero": 2, "marzo": 3, "abril": 4, "mayo": 5, "junio": 6, "julio": 7, "agosto": 8,
       "septiembre": 9, "setiembre": 9, "octubre": 10, "noviembre": 11, "diciembre": 12}


def _inline(t: str) -> str:
    t = html.escape(t)
    t = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", t)
    t = re.sub(r"(?<!\*)\*(?!\s)(.+?)\*", r"<i>\1</i>", t)
    return re.sub(r"\[(.+?)\]\((https?://[^)\s]+)\)", r'<a href="\2" target="_blank" rel="noopener">\1</a>', t)


def _md(lines: list[str]) -> str:
    out, i = [], 0
    while i < len(lines):
        l = lines[i].rstrip()
        if l.startswith("|"):
            rows = []
            while i < len(lines) and lines[i].startswith("|"):
                c = [x.strip() for x in lines[i].strip().strip("|").split("|")]
                if not all(re.fullmatch(r":?-+:?", x) for x in c):
                    rows.append(c)
                i += 1
            out.append("<table><thead><tr>" + "".join(f"<th>{_inline(x)}</th>" for x in rows[0]) + "</tr></thead><tbody>"
                       + "".join("<tr>" + "".join(f"<td>{_inline(x)}</td>" for x in r) + "</tr>" for r in rows[1:]) + "</tbody></table>")
            continue
        if l.startswith("- "):
            items = []
            while i < len(lines) and lines[i].startswith("- "):
                items.append(_inline(lines[i][2:]))
                i += 1
            out.append("<ul>" + "".join(f"<li>{x}</li>" for x in items) + "</ul>")
            continue
        if l.startswith("> "):
            out.append(f"<blockquote>{_inline(l[2:])}</blockquote>")
        elif l.startswith("#"):
            out.append(f"<h4>{_inline(l.lstrip('#').strip())}</h4>")
        elif l:
            out.append(f"<p>{_inline(l)}</p>")
        i += 1
    return "\n".join(out)


# Notas de trabajo que no se publican (pedido de la usuaria 2026-11-04): secciones completas y líneas sueltas
_INTERNA_SEC = re.compile(r"#+\s*(Aprendizaje|Vacíos materiales|Nota metodológica)", re.I)
_INTERNA_LIN = re.compile(r"\*?(Aprendizaje incorporado|Titular agregado por Claude)", re.I)


def _sin_internas(body: list[str]) -> list[str]:
    out, skip = [], False
    for b in body:
        if b.startswith("#"):
            skip = bool(_INTERNA_SEC.match(b))
        if not skip and not _INTERNA_LIN.match(b.strip()):
            out.append(b)
    return out


def _post(d: date, tipo: str, head: str, body: list[str], tit: str = "") -> dict:
    body = _sin_internas([b for b in body if b.strip() and b.strip() != "---"])
    if "### Titular" in body:  # el titular del día va como título; se quita del cuerpo
        k = body.index("### Titular")
        if k + 1 < len(body):
            tit, body = body[k + 1].strip().strip("*").strip(), body[:k] + body[k + 2:]
    corr = any(re.search(r"orrecci|recisi", b) for b in body if b.startswith("#"))
    # visible: primer párrafo y primera tabla; el resto queda en "Ver más"
    ti = next((i for i, l in enumerate(body) if l.startswith("|")), None)
    pi = next((i for i, l in enumerate(body) if not l.startswith(("|", "#"))), None)
    keep = set()
    if pi is not None and (ti is None or pi < ti):
        keep.add(pi)
    if ti is not None:
        te = ti
        while te < len(body) and body[te].startswith("|"):
            te += 1
        keep |= set(range(ti, te))
        h = ti - 1  # el subtítulo de la tabla ("### Tabla") se quitaría del "Ver más": quedaría vacío
        while h >= 0 and not body[h].strip():
            h -= 1
        if h >= 0 and body[h].startswith("#"):
            body = [l for i, l in enumerate(body) if i != h]
            keep = {i - 1 if i > h else i for i in keep}
    return {"date": d.isoformat(), "tipo": tipo, "head": head, "tit": tit, "corr": corr,
            "first": _md([l for i, l in enumerate(body) if i in keep]),
            "rest": _md([l for i, l in enumerate(body) if i not in keep])}


def _blocks_lluvias(text: str, tipo: str) -> list[dict]:
    out = []
    for blk in re.split(r"\n## ", "\n" + text)[1:]:
        head, *body = blk.split("\n")
        m = re.match(r"(\d+) de (\w+) de (\d{4})\s+[—-]\s+(.+)", head.strip())
        if m and m[2].lower() in MES:
            out.append(_post(date(int(m[3]), MES[m[2].lower()], int(m[1])), tipo, m[4], body))
    return out


def load(folder: Path) -> list[dict]:
    posts: dict[tuple, dict] = {}
    f = next(iter(sorted(folder.glob("registro_resumenes_exceso_lluvias*.md"))), None)
    if f:
        for p in _blocks_lluvias(f.read_text(encoding="utf-8").split("\n# Principales aprendizajes")[0], "lluvias"):
            posts[(p["date"], "lluvias")] = p
    tj = folder / "titulares_sequias.json"
    tits = json.loads(tj.read_text(encoding="utf-8")) if tj.exists() else {}
    f = next(iter(sorted(folder.glob("registro_resumenes_sequias*.md"))), None)
    if f:
        for blk in re.split(r"\n### ", f.read_text(encoding="utf-8").split("\n## 3.")[0])[1:]:
            head, *body = blk.split("\n")
            m = re.match(r"(\d+)/(\d+)/(\d{4})\s+[—-]\s+(.+)", head.strip())
            if m:
                d = date(int(m[3]), int(m[2]), int(m[1]))
                body = [b for b in body if not b.startswith("## ")]
                p = _post(d, "sequias", m[4], body)
                p["tit"] = (tits.get(d.isoformat(), "") + ".") if tits.get(d.isoformat()) else p["tit"]
                posts[(p["date"], "sequias")] = p
    for f in sorted((folder / "publicados").glob("*_*.md")):
        tipo = "sequias" if "sequia" in f.stem else "lluvias"
        for p in _blocks_lluvias(f.read_text(encoding="utf-8"), tipo):
            if tipo == "sequias" and tits.get(p["date"]):  # el titular aprobado por la usuaria prevalece
                p["tit"] = tits[p["date"]] + "."
            posts[(p["date"], tipo)] = p
    return sorted(posts.values(), key=lambda p: (p["date"], p["tipo"]), reverse=True)
