"""Actualización automática del Tablero Informativo Aranzazu.

Lee las fuentes ya descargadas y actualiza data.json SOLO si algo cambió.

Uso:
  python3 herramientas/actualizar.py \
      --rh  <tablero_rh.html>            (Artifact read del Tablero RH Aranzazu)
      [--nombres <base-personal-nombres.csv>]  (solo si el informe pide nombres)
      [--libro <texto del libro DesaProd>]     (read_resource del .xlsx, hoja Resumen)
      [--avisos <avisos.txt>]                  (read_resource de Avisos.xlsx)
      [--ccrm <ccrm.txt>]                      (read_resource de CCRM DIARIO (<MES> <AÑO>).xlsx, hoja CCRM)
      [--capacitacion <cap.txt> --archivo-cap AAAAMMDD.xlsx]  (read_resource del archivo más nuevo de Capacitacion/Habilidades por Vencer Tablero)
      [--hoy AAAA-MM-DD]

Escribe data.json (si hubo cambios) y deja un informe en herramientas/_informe.json:
  {"cambios": [...], "necesita_nombres": bool, "fotos": [rutas eventos/*.jpg], "fotos_quitar": [...]}
"""
import argparse, datetime, json, os, re, sys
from zoneinfo import ZoneInfo

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
DATA = os.path.join(ROOT, "data.json")
MES3 = ["ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "sep", "oct", "nov", "dic"]
MESES = ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre", "octubre", "noviembre", "diciembre"]
TEMAS = {1: "ene-feb", 2: "ene-feb", 3: "mar-abr", 4: "mar-abr", 5: "mayo", 9: "sep", 10: "oct", 11: "nov", 12: "dic"}
SMALL = {"de", "del", "la", "las", "los", "y"}


def tc(s):
    out = []
    for i, w in enumerate(str(s or "").strip().split()):
        lw = w.lower()
        out.append(lw if (i > 0 and lw in SMALL) else lw[:1].upper() + lw[1:])
    return " ".join(out)


def num(s):
    s = str(s or "").strip()
    m = re.search(r"\[[=≈]\s*([^\]]+)\]", s)  # valor guardado que el lector agrega: "158 [≈157.8065]"
    if m:
        s = m.group(1)
    s = s.replace(" ", "")
    if not s or s.startswith("#"):
        return None
    s = s.replace("%", "")
    if "," in s:
        s = s.replace(".", "").replace(",", ".")
    try:
        return float(s)
    except ValueError:
        return None


def clave_corte(txt):
    """'24 oct 2026' -> (2026, 10, 24); None si no se puede leer."""
    m = re.match(r"\s*(\d{1,2})\s+([a-záéíóú]{3})\w*\s+(\d{4})", str(txt or "").lower())
    if not m or m.group(2) not in MES3:
        return None
    return (int(m.group(3)), MES3.index(m.group(2)) + 1, int(m.group(1)))


# ---------------- Resultados operativos (hoja Resumen) ----------------
def leer_resumen(path):
    txt = open(path, encoding="utf-8").read()
    if txt.lstrip().startswith("{"):
        try:
            txt = "\n".join(c.get("text", "") for c in json.loads(txt).get("contents", []))
        except ValueError:
            pass
    m = re.search(r"## Sheet: Resumen[^\n]*\n(.*?)(?:\nFormulas:|\n## Sheet:)", txt, re.S)
    if not m:
        raise SystemExit("No encontré la hoja Resumen en el libro.")
    rows = [r.split("\t") for r in m.group(1).split("\n")]
    head = [c.strip() for c in rows[0] if c.strip()]
    mes_txt, dia = head[0], int(float(head[1]))
    mes = [x.lower() for x in MESES].index(mes_txt.lower()) + 1
    lab = lambda r: (r[0].strip() if r else "")
    reals = [r for r in rows if lab(r) == "Real"]
    plans = [r for r in rows if lab(r) == "Plan"]
    secas = [r for r in rows if lab(r) == "SECAS"]
    g = lambda r, i: num(r[i]) if len(r) > i else None
    ext_r, des_r = reals[0], reals[1]
    ext_p, des_p = plans[0], plans[1]
    sec = secas[0]
    disp_p = next((r for r in rows if len(r) > 6 and r[6].strip() == "Planeados"), None)
    disp_r = next((r for r in rows if len(r) > 6 and r[6].strip() == "Reales"), None)
    crf = next((r for r in rows if len(r) > 6 and r[6].strip() == "CRF"), None)
    rf = next((r for r in rows if len(r) > 6 and r[6].strip() == "RF"), None)
    return mes, dia, {
        "dia": {"extraccionSecas": g(sec, 1), "extraccionHumedas": g(ext_r, 1), "planExtraccion": g(ext_p, 1),
                "desarrollo": g(des_r, 1), "planDesarrollo": g(des_p, 1),
                "disparos": g(disp_r, 7) if disp_r else None, "disparosPlan": g(disp_p, 7) if disp_p else None,
                "rellenoRF": g(rf, 7) if rf else 0, "rellenoCRF": g(crf, 7) if crf else 0},
        "mes": {"extraccionSecas": g(sec, 4), "extraccionHumedas": g(ext_r, 4), "planExtraccion": g(ext_p, 4),
                "desarrollo": g(des_r, 4), "planDesarrollo": g(des_p, 4),
                "rellenoRF": g(rf, 9) if rf else 0, "rellenoCRF": g(crf, 9) if crf else 0},
    }


# ---------------- Avisos ----------------
# Formato actual: Departamento | Fecha de inicio | Fecha final | Aviso (texto en la columna sin encabezado / "Aviso").
# Fecha de inicio = desde qué día se muestra (00:00); Fecha final = vigencia (se quita al terminar ese día, 23:59).
# Sin fechas, el aviso se muestra siempre. Formato anterior (texto en columna B, sin fechas) sigue funcionando.
def _fecha_aviso(v):
    v = (v or "").strip()
    if not v:
        return None
    m = re.match(r"^(\d{1,2})[/\-.](\d{1,2})[/\-.](\d{2,4})", v)
    if m:
        d, mo, y = int(m.group(1)), int(m.group(2)), int(m.group(3))
        y = y + 2000 if y < 100 else y
        return f"{y:04d}-{mo:02d}-{d:02d}"
    m = re.match(r"^(\d{4})-(\d{2})-(\d{2})", v)
    if m:
        return m.group(0)
    if re.match(r"^\d{5}(\.\d+)?$", v):  # número de serie de Excel
        return (datetime.date(1899, 12, 30) + datetime.timedelta(days=int(float(v)))).strftime("%Y-%m-%d")
    return None


def leer_avisos(path):
    """Devuelve [{texto, desde, hasta, depto}] (desde/hasta 'AAAA-MM-DD' o None)."""
    raw = open(path, encoding="utf-8").read()
    if raw.lstrip().startswith("{"):
        try:
            j = json.loads(raw)
            raw = "\n".join(c.get("text", "") for c in j.get("contents", []))
        except ValueError:
            pass
    m = re.search(r"## Sheet:[^\n]*\n(.*?)(?:\nFormulas:|\n## Sheet:|\Z)", raw, re.S)
    rows = [r.split("\t") for r in (m.group(1) if m else raw).split("\n")]
    head = [h.strip().lower() for h in rows[0]] if rows else []
    # Si el encabezado del texto perdió las columnas vacías del final (tabulador recortado),
    # complétalo hasta el ancho real de las filas para no confundir la columna de fecha con la del aviso.
    ncols = max((len(r) for r in rows), default=0)
    head += [""] * (ncols - len(head))
    ci = next((k for k, h in enumerate(head) if "inicio" in h or "incio" in h or "desde" in h), None)
    cf = next((k for k, h in enumerate(head) if "final" in h or "vigencia" in h or "hasta" in h or h == "fin"), None)
    if ci is None and cf is None:  # formato anterior: texto en columna B
        return [{"texto": c[1].strip(), "desde": None, "hasta": None}
                for c in rows if len(c) > 1 and c[1].strip()]
    ct = next((k for k, h in enumerate(head) if "aviso" in h or "mensaje" in h or "texto" in h), None)
    if ct is None:
        ct = next((k for k, h in enumerate(head) if not h and k not in (0, ci, cf)), len(head) - 1)
    out = []
    for c in rows[1:]:
        t = c[ct].strip() if ct < len(c) else ""
        if not t:
            continue
        g = lambda k: c[k] if k is not None and k < len(c) else ""
        out.append({"texto": t, "desde": _fecha_aviso(g(ci)), "hasta": _fecha_aviso(g(cf)),
                    "depto": c[0].strip().rstrip(":") if c else ""})
    return out


def avisos_vigentes(avisos, hoy):
    k = hoy.strftime("%Y-%m-%d")
    return [a["texto"] for a in avisos if (not a.get("desde") or a["desde"] <= k) and (not a.get("hasta") or k <= a["hasta"])]


# ---------------- CCRM (hoja CCRM del libro "CCRM DIARIO (<MES> <AÑO>).xlsx") ----------------
def leer_ccrm(path):
    """Devuelve el bloque "CCRM AL DIA N DE <MES> <AÑO>" más reciente que ya tenga verificaciones."""
    raw = open(path, encoding="utf-8").read()
    if raw.lstrip().startswith("{"):
        try:
            j = json.loads(raw)
            raw = "\n".join(c.get("text", "") for c in j.get("contents", []))
        except ValueError:
            pass
    m = re.search(r"## Sheet: CCRM\b[^\n]*\n(.*?)(?:\n## Sheet:|\Z)", raw, re.S)
    if not m:
        raise SystemExit("No encontré la hoja CCRM.")
    rows = [r.split("\t") for r in m.group(1).split("\n")]
    cell = lambda r, c: rows[r][c].strip() if r < len(rows) and c < len(rows[r]) else ""
    ent = lambda v: int(round(num(v))) if num(v) is not None else 0
    bloques = []
    for i, r in enumerate(rows):
        for c, v in enumerate(r):
            t = re.match(r"CCRM (?:AL D[IÍ]A|AVANCE DIARIO) (\d{1,2}) (?:DE )?([A-ZÁÉÍÓÚ]+) (?:DE(?:L)? )?(\d{4})", v.strip().upper())
            if not t:
                continue
            dia, mes_txt, anio = int(t.group(1)), t.group(2).lower(), int(t.group(3))
            if mes_txt not in MESES:
                continue
            b = {"dia": dia, "mes": MESES.index(mes_txt) + 1, "anio": anio, "dias": None, "filas": {}}
            for k in range(i + 1, min(i + 10, len(rows))):
                lab = cell(k, c).upper()
                if lab.startswith("CCRM AL D") or lab.startswith("CCRM AVANCE"):
                    break
                if lab.startswith("DIAS ACUMULADOS"):
                    b["dias"] = ent(cell(k + 1, c))
                for key, pat in (("total", "TOTAL"), ("Gerentes", "GERENTES"), ("Supervisores", "SUPERVISORES"), ("Operadores", "OPERADORES")):
                    if pat in lab and key not in b["filas"]:
                        b["filas"][key] = {"dia": ent(cell(k, c + 2)), "acum": ent(cell(k, c + 3)), "meta": ent(cell(k, c + 4)),
                                           "plan": ent(cell(k, c + 6)), "pctProgramado": ent(cell(k, c + 7))}
            bloques.append(b)
    validos = [b for b in bloques if b["filas"].get("total", {}).get("acum", 0) > 0 and len(b["filas"]) == 4]
    if not validos:
        raise SystemExit("No encontré un bloque de CCRM con verificaciones.")
    b = max(validos, key=lambda x: (x["anio"], x["mes"], x["dia"]))
    tot = b["filas"]["total"]
    niveles = [dict(nombre=n, **{k: b["filas"][n][k] for k in ("dia", "acum", "meta", "plan")}) for n in ("Gerentes", "Supervisores", "Operadores")]
    if sum(n["acum"] for n in niveles) != tot["acum"] or sum(n["meta"] for n in niveles) != tot["meta"]:
        raise SystemExit("El CCRM no cuadra: la suma de niveles no coincide con el total.")
    return {"corte": f"{b['dia']} {MES3[b['mes']-1]} {b['anio']}", "diasAcumulados": b["dias"],
            "total": tot, "niveles": niveles}


# ---------------- Capacitación: "Habilidades por Vencer Tablero/<AAAAMMDD>.xlsx" ----------------
import unicodedata
def _sa(s):
    return "".join(c for c in unicodedata.normalize("NFD", str(s or "")) if unicodedata.category(c) != "Mn").upper().strip()

# Acentos de nombres y apellidos frecuentes (la base de personal los guarda sin acento)
ACENTOS = {w.upper().translate(str.maketrans("ÁÉÍÓÚÑ", "AEIOUN")): w for w in (
    "José Jesús Martín Ramón Rubén Raúl Andrés Hernán Tomás Sebastián Joaquín Julián Germán Adrián Damián Efraín Simón Agustín Fermín Ángel Héctor Óscar Iván Víctor "
    "Martínez González Hernández García Méndez Rodríguez López Pérez Sánchez Ramírez Gómez Díaz Jiménez Gutiérrez Fernández Domínguez Vázquez Velázquez "
    "Juárez Suárez Núñez Ibáñez Muñoz Peña Alemán Durán Guzmán Beltrán Chávez Álvarez Benítez Cortés Galván Ordóñez Márquez Téllez Rosalío Báez Valdés").split()}

def nombre_bonito(base):
    return " ".join(ACENTOS.get(_sa(w), w) for w in base.split())

# Habilidades: frases conocidas y arreglos de abreviaturas / ortografía
HAB_FRASES = {
    "INSTALAC. ELECTRICAS": "Instalaciones eléctricas", "INSTALACIONES ELECTRICAS": "Instalaciones eléctricas",
    "BLOQUEO ENERGIA": "Bloqueo de energía", "BLOQUEO DE ENERGIA": "Bloqueo de energía",
    "OP. TELEHANDER": "Operación de telehandler", "OP. TELEHANDLER": "Operación de telehandler",
    "TRABAJO EN ALTURA": "Trabajo en altura", "TRABAJOS EN ALTURA": "Trabajos en altura",
    "MANEJO DE EXPLOSIVOS": "Manejo de explosivos", "SUSTANCIAS QUIMICAS": "Sustancias químicas",
}
PALABRAS = {"ELECTRICAS": "eléctricas", "ELECTRICO": "eléctrico", "ELECTRICA": "eléctrica", "ENERGIA": "energía", "QUIMICAS": "químicas",
            "MECANICO": "mecánico", "MECANICA": "mecánica", "HIDRAULICA": "hidráulica", "BARRENACION": "barrenación", "OPERACION": "operación",
            "VOLADURA": "voladura", "TELEHANDER": "telehandler", "INYECCION": "inyección", "EXTRACCION": "extracción", "ALMACEN": "almacén",
            "CAMION": "camión", "GRUA": "grúa", "ROBOTICO": "robótico", "LANZADO": "lanzado"}

def _frase(s, pref_op):
    s = re.sub(r"\s+", " ", str(s or "")).strip()
    k = _sa(s)
    if k in HAB_FRASES:
        return HAB_FRASES[k], True
    w = s.split()
    out, conocido = [], True
    for i, x in enumerate(w):
        kx = _sa(x).rstrip(".")
        if i == 0 and kx in ("OP", "OPER"):
            out.append(pref_op); out.append("de"); continue
        if i == 0 and kx in ("AYTE", "AYUD"):
            out.append("Ayudante")
            if not (i + 1 < len(w) and _sa(w[i + 1]).rstrip(".") == "GENERAL"):
                out.append("de")
            continue
        if kx == "L" and i == len(w) - 1 and i > 0:
            out.append("larga"); continue
        out.append(PALABRAS.get(kx, x.lower()))
    r = " ".join(out)
    r = re.sub(r"\bde de\b", "de", r)
    return r[:1].upper() + r[1:], conocido

# Puestos confirmados por Capacitación/RH cuando el programa trae otro (idBase → puesto)
PUESTO_CONFIRMADO = {349: "Supervisor eléctrico"}  # Ramírez Bueno Ángel (15 nov 2026)

DIAS_SEM = {"LUN": 0, "MAR": 1, "MIE": 2, "JUE": 3, "VIE": 4, "SAB": 5, "DOM": 6}


# ---- Formato "CURSO OBLIGATORIO" (un curso, un día, lista con vencimientos) ----
PUESTO_FRASES = {"ASIST. RESIDENTE": "Asistente residente", "OP. CAMION VOLTEO": "Operador de camión de volteo",
    "OP. J. ANCLADOR": "Operador de jumbo anclador", "OP. RETROEXCAV.": "Operador de retroexcavadora",
    "AYTE. BARRENAC. L.": "Ayudante de barrenación larga", "MECANICO": "Mecánico", "AYTE. DE MECANICO": "Ayudante de mecánico"}

def _parecido(a, b):
    import difflib
    a, b = a.rstrip("."), b
    if len(a) <= 4 and b.startswith(a[:1]):
        it = iter(b)
        if all(ch in it for ch in a):
            return True
    return b.startswith(a) or a.startswith(b) or difflib.SequenceMatcher(None, a, b).ratio() >= 0.72

def buscar_persona(nombre, personal):
    t = _sa(nombre).replace(".", ". ").split()
    t = [x.rstrip(".") for x in t if x.strip(".")]
    exacto = {_sa(p["nombre"]): p for p in personal or []}
    if " ".join(t) in exacto:
        return exacto[" ".join(t)], False
    cands = []
    for p in personal or []:
        b = _sa(p["nombre"]).split()
        if b[:2] != t[:2]:
            continue
        resto, br = t[2:], b[2:]
        if resto and br and all(any(_parecido(x, y) for y in br) for x in resto) and len(resto) == len(br):
            cands.append(p)
    return (cands[0], True) if len(cands) == 1 else (None, False)

def _deletreo(s):
    s = s.strip().strip('"“”').strip()
    pal = [w.replace(" ", "") for w in re.split(r"\s{2,}", s) if w.strip()]
    return " ".join(w if (len(w) <= 4 and w.isupper() and not re.search(r"[ÁÉÍÓÚ]", w)) else w.capitalize() for w in pal)

def leer_curso(cuerpo, f_arch, archivo, personal):
    avisos, lista = [], []
    titulo = lugar = horario = nota = ""
    fecha = None
    depto = ""
    lineas = cuerpo.split("\n")
    for i, ln in enumerate(lineas):
        c = [x.strip() for x in ln.split("\t")]
        while len(c) < 4:
            c.append("")
        k = _sa(c[0])
        if not k or k.startswith("["):
            continue
        if k.startswith("CURSO"):
            continue
        if c[0].startswith('"') or c[0].startswith("“") or ('"' in c[0] and not titulo and fecha is None and not lugar):
            titulo = _deletreo(c[0]); continue
        if k.startswith("DIA:"):
            md = re.search(r"([A-Za-zÁÉÍÓÚáéíóú]+)\s+(\d{1,2})[-/ ]([A-Za-z]{3})\w*[-/ ](\d{2,4})", c[0])
            if not md:
                raise SystemExit(f"Capacitación: no entiendo el día '{c[0]}'.")
            an = int(md.group(4)); an = an + 2000 if an < 100 else an
            fecha = datetime.date(an, MES3.index(md.group(3).lower()) + 1, int(md.group(2)))
            ds = _sa(md.group(1))[:3]
            if ds in DIAS_SEM and DIAS_SEM[ds] != fecha.weekday():
                avisos.append(f"el día dice '{md.group(1)} {md.group(2)}' pero el {fecha.day} de {MESES[fecha.month-1]} de {fecha.year} es {['lunes','martes','miércoles','jueves','viernes','sábado','domingo'][fecha.weekday()]}; se usa la fecha")
            continue
        if k.startswith("LUGAR"):
            lugar = c[0].split(":", 1)[1].strip().replace('"', "“", 1).replace('"', "”", 1); continue
        if k.startswith("HORARIO"):
            hs = re.findall(r"(\d{1,2}:\d{2})", c[0]); horario = "–".join(hs[:2]); continue
        if k.startswith("NOTA"):
            nota = c[0].split(":", 1)[1].strip()
            if i + 1 < len(lineas) and lineas[i + 1].strip() and not lineas[i + 1].lstrip().startswith("["):
                nota += " " + lineas[i + 1].split("\t")[0].strip()
            continue
        if k.startswith("NUM"):
            continue
        if re.match(r"^\d+$", c[0]) and c[1]:
            if fecha is None:
                raise SystemExit("Capacitación: el curso no trae día.")
            p, corregido = buscar_persona(c[1], personal)
            if p:
                nom = nombre_bonito(p["nombre"])
                if corregido:
                    avisos.append(f"'{c[1]}' se identificó como {nom} (base de personal)")
            else:
                nom = tc(c[1]); avisos.append(f"'{c[1]}' no está en la base de personal; se muestra como viene")
            pue = PUESTO_FRASES.get(_sa(c[2]).strip()) or _frase(c[2], "Operador")[0]
            vence = None
            mv = re.match(r"(\d{1,2})/(\d{1,2})/(\d{2,4})", c[3])
            if mv:
                an = int(mv.group(3)); an = an + 2000 if an < 100 else an
                vence = datetime.date(an, int(mv.group(2)), int(mv.group(1))).isoformat()
            lista.append({"idBase": p["id"] if p else None, "nombre": nom, "puesto": pue, "habilidades": [titulo or "Curso"],
                          "cuadrilla": "dia", "fecha": fecha.isoformat(), "hora": "", "cambiaTurno": False,
                          "vence": vence, "depto": depto})
            continue
        if not c[1] and not c[2]:
            depto = _deletreo(c[0]) if re.search(r"\b\w \w \w", c[0]) else c[0].strip().capitalize()
    if not lista:
        raise SystemExit("Capacitación: el archivo no trae colaboradores.")
    if fecha < f_arch:
        raise SystemExit(f"Capacitación: el curso ({fecha}) es anterior a la fecha del archivo {archivo}; no concuerda.")
    if fecha > f_arch + datetime.timedelta(days=31):
        raise SystemExit(f"Capacitación: el curso ({fecha}) está a más de un mes del archivo {archivo}; no concuerda.")
    vencidas = [r for r in lista if r["vence"] and r["vence"] < fecha.isoformat()]
    if vencidas:
        avisos.append(f"{len(vencidas)} con la capacitación ya vencida al día del curso: " + ", ".join(f"{r['nombre']} ({r['vence']})" for r in vencidas))
    t = titulo or "Curso obligatorio"
    partes = t.rsplit(" ", 1) if " " in t else [t, ""]
    return {"activo": True, "archivo": os.path.basename(archivo), "tipo": "curso", "titulo": t, "encabezado": partes,
            "etiqueta": "Curso obligatorio", "lugar": lugar, "hora": horario, "capacitadores": [],
            "notaNoche": "", "nota": nota or "Si tu capacitación está vencida o por vencer y no estás en la lista, acércate a Capacitación.",
            "minCcrm": 5, "minCapacitacion": 4, "lista": lista}, avisos

def leer_capacitacion(path, archivo, personal, hoy):
    raw = open(path, encoding="utf-8").read()
    if raw.lstrip().startswith("{"):
        try:
            raw = "\n".join(c.get("text", "") for c in json.loads(raw).get("contents", []))
        except ValueError:
            pass
    m = re.search(r"## Sheet: ([^\n]*)\n(.*?)(?:\n## Sheet:|\nFormulas:|\Z)", raw, re.S)
    if not m:
        raise SystemExit("Capacitación: no encontré la hoja.")
    hoja, cuerpo = m.group(1), m.group(2)
    mf = re.match(r"(\d{4})(\d{2})(\d{2})", os.path.basename(archivo or ""))
    if not mf:
        raise SystemExit(f"Capacitación: el nombre del archivo '{archivo}' no es AAAAMMDD.xlsx.")
    f_arch = datetime.date(int(mf.group(1)), int(mf.group(2)), int(mf.group(3)))
    if re.search(r"(?mi)^\s*CURSO\b", cuerpo) and re.search(r"(?mi)^\s*D[IÍ]A:", cuerpo):
        return leer_curso(cuerpo, f_arch, archivo, personal)
    base = {_sa(p["nombre"]): p for p in personal or []}
    avisos, lista = [], []
    lugar = capac = nota = ""
    cuad, hora, fecha, cambia = None, "", None, False
    for ln in cuerpo.split("\n"):
        c = [x.strip() for x in ln.split("\t")]
        while len(c) < 4:
            c.append("")
        k = _sa(c[0])
        if not k or k.startswith("[") or k.startswith("C A P"):
            continue
        if k.startswith("LUGAR"):
            lugar = c[0].split(":", 1)[1].strip(); continue
        if k.startswith("CAPACITADORES"):
            capac = c[0].split(":", 1)[1].strip(); continue
        if k.startswith("NOTA"):
            nota = c[0].split(":", 1)[1].strip(); continue
        if k.startswith("PROGRAMA") or k.startswith("COLABORADOR"):
            continue
        if k.startswith("CUADRILLA"):
            cuad = "noche" if "NOCHE" in k else "dia"
            hs = re.findall(r"(\d{1,2}:\d{2})", c[0])
            hora = "–".join(hs) if hs else ""
            cambia = cuad == "noche" and bool(hs) and int(hs[0].split(":")[0]) < 12
            fecha = None
            continue
        if not c[2]:
            continue
        if c[3]:
            md = re.match(r"\s*([A-Za-zÁÉÍÓÚáéíóú]+)\.?\s+(\d{1,2})\s+([A-Za-z]{3})\w*[-/ ](\d{2,4})", c[3])
            if not md:
                raise SystemExit(f"Capacitación: no entiendo la fecha '{c[3]}'.")
            mes = MES3.index(md.group(3).lower()) + 1
            an = int(md.group(4)); an = an + 2000 if an < 100 else an
            fecha = datetime.date(an, mes, int(md.group(2)))
            ds = _sa(md.group(1))[:3]
            if ds in DIAS_SEM and DIAS_SEM[ds] != fecha.weekday():
                avisos.append(f"el día dice '{md.group(1)} {md.group(2)}' pero el {fecha.day} de {MESES[fecha.month-1]} de {fecha.year} es {['lunes','martes','miércoles','jueves','viernes','sábado','domingo'][fecha.weekday()]}; se usa la fecha")
        if fecha is None:
            raise SystemExit(f"Capacitación: '{c[0]}' no tiene día.")
        p = base.get(_sa(c[0]))
        if not p:
            p, corregido = buscar_persona(c[0], personal)
            if p and corregido:
                avisos.append(f"'{c[0]}' se identificó como {nombre_bonito(p['nombre'])} (base de personal)")
        if p:
            nom = nombre_bonito(p["nombre"])
        else:
            nom = tc(c[0]); avisos.append(f"'{c[0]}' no está en la base de personal; se muestra como viene")
        hab, _ = _frase(c[2], "Operación")
        pue, _ = _frase(c[1], "Operador")
        if p and p["id"] in PUESTO_CONFIRMADO:
            pue = PUESTO_CONFIRMADO[p["id"]]
        fs = fecha.isoformat()
        prev = next((r for r in lista if r["nombre"] == nom and r["fecha"] == fs and r["cuadrilla"] == cuad), None)
        if prev:
            if hab not in prev["habilidades"]:
                prev["habilidades"].append(hab)
            continue
        if p and _sa(pue) != _sa(p.get("puesto")):
            avisos.append(f"{nom}: el programa dice '{pue}' y la base '{p.get('puesto')}'")
        lista.append({"idBase": p["id"] if p else None, "nombre": nom, "puesto": pue, "habilidades": [hab],
                      "cuadrilla": cuad or "dia", "fecha": fs, "hora": hora, "cambiaTurno": cambia})
    if not lista:
        raise SystemExit("Capacitación: el archivo no trae colaboradores.")
    fechas = sorted({r["fecha"] for r in lista})
    if fechas[0] < f_arch.isoformat():
        raise SystemExit(f"Capacitación: el archivo {archivo} trae fechas ({fechas[0]}) anteriores a su propia fecha; no concuerda.")
    if fechas[-1] > (f_arch + datetime.timedelta(days=31)).isoformat():
        raise SystemExit(f"Capacitación: el archivo {archivo} trae fechas a más de un mes ({fechas[-1]}); no concuerda.")
    mh = re.search(r"(\d{1,2})[-/](\d{1,2})[-/](\d{2,4})", hoja)
    if mh:
        an = int(mh.group(3)); an = an + 2000 if an < 100 else an
        fh = datetime.date(an, int(mh.group(2)), int(mh.group(1))).isoformat()
        if fh != fechas[0]:
            avisos.append(f"la hoja se llama '{hoja.split(' — ')[0]}' pero la primera capacitación es el {fechas[0]}")
    horas = [r["hora"] for r in lista if r["hora"]]
    hora = max(set(horas), key=horas.count).split("–")[0] if horas else ""
    for r in lista:
        if r["hora"].split("–")[0] == hora:
            r["hora"] = ""
    capa = [tc(x) for x in re.split(r"\s+Y\s+|,", capac, flags=re.I) if x.strip()]
    capa = [nombre_bonito(x) for x in capa]
    lug = _frase(lugar.replace(" - ", " "), "Operación")[0] if lugar else ""
    lug = re.sub(r"(?i)^sala capacitación", "Sala de Capacitación", lug.replace("capacitación", "Capacitación"))
    lug = re.sub(r"(?i) a un costado de (almacén)", r", a un costado del \1", lug)
    nota_txt = "¿Se te venció una habilidad o está por vencer y no estás en la lista? Acércate a Capacitación." if nota else ""
    return {"activo": True, "archivo": os.path.basename(archivo), "titulo": "Programa de habilidades por vencer",
            "lugar": lug, "hora": hora, "capacitadores": capa, "notaNoche": "Noche: cambia a turno de día",
            "nota": nota_txt, "minCcrm": 5, "minCapacitacion": 4, "lista": lista}, avisos


# ---------------- Tablero RH: base de datos y eventos ----------------
def leer_rh(path):
    src = open(path, encoding="utf-8").read()
    snap = json.loads(re.search(r'<script id="snap" type="application/json">(.*?)</script>', src, re.S).group(1))
    events = json.loads(re.search(r"const EVENTS=(\[.*?\]);\s*$", src, re.M).group(1))
    return snap["bd"], events


def personal_desde(bd, names_csv):
    lines = [l.strip() for l in open(names_csv, encoding="utf-8").read().lstrip("﻿").splitlines()]
    lines = [l for l in lines if l and not l.startswith("[")]
    ver = lines[0].split(",")[1]
    names = lines[1:]
    if ver != bd["csvh"] or len(names) != len(bd["P"]):
        raise SystemExit(f"La lista de nombres ({ver}, {len(names)}) no corresponde a la base ({bd['csvh']}, {len(bd['P'])}).")
    out = []
    for i, (p, n) in enumerate(zip(bd["P"], names)):
        if p[0] != "A":
            continue
        out.append({"id": i + 1, "nombre": tc(n), "puesto": tc(p[11]), "unidad": tc(p[3]),
                    "cumpleanos": f"{int(p[9]):02d}-{int(p[10]):02d}" if p[9] and p[10] else "",
                    "ingreso": p[12] or "", "foto": ""})
    return out


def eventos_desde(events):
    events = sorted(events, key=lambda e: e["d"], reverse=True)[:4]
    slides = []
    for e in events:
        y, mo, d = map(int, e["d"].split("-"))
        desc = (e.get("txt") or "").split("\n")[0].strip()
        if len(desc) > 150:
            desc = desc[:147].rsplit(" ", 1)[0] + "…"
        fotos = e.get("fotos") or []
        for k, f in enumerate(fotos[:8]):
            slides.append({"id": f"{e['id']}-{k}", "evento": e["id"], "categoria": e.get("cat", ""), "titulo": e["t"],
                           "fecha": f"{d} {MES3[mo-1]}", "lugar": e.get("lugar", ""), "descripcion": desc,
                           "imagen": f"eventos/{f}.jpg", "foto": k + 1, "fotosEvento": min(len(fotos), 8)})
    return slides


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--rh"); ap.add_argument("--nombres"); ap.add_argument("--libro"); ap.add_argument("--avisos"); ap.add_argument("--ccrm")
    ap.add_argument("--archivo-libro", default="")
    ap.add_argument("--capacitacion"); ap.add_argument("--archivo-cap", default="")
    ap.add_argument("--hoy", default=datetime.date.today().isoformat())
    a = ap.parse_args()
    hoy = datetime.date.fromisoformat(a.hoy)
    data = json.load(open(DATA, encoding="utf-8"))
    antes = json.dumps(data, sort_keys=True, ensure_ascii=False)
    cambios, informe = [], {"necesita_nombres": False, "fotos": [], "fotos_quitar": []}
    meta = data.setdefault("meta", {})

    if a.libro:
        mes, dia, res = leer_resumen(a.libro)
        r0 = data.get("resultados", {})
        dd = res["dia"]
        dd["extraccionPendiente"] = bool(dd.get("extraccionSecas") is None and not dd.get("extraccionHumedas"))
        nuevo = dict(res, corte=f"{dia} {MES3[mes-1]} {hoy.year}", diaReporte=dia,
                     fuente=f"{a.archivo_libro or 'Reporte DesaProd'} · hoja Resumen")
        viejo, llega = clave_corte(r0.get("corte")), clave_corte(nuevo["corte"])
        if viejo and llega and llega < viejo:
            informe.setdefault("omitidos", []).append(f"resultados: el reporte trae el corte {nuevo['corte']}, más viejo que el publicado ({r0.get('corte')}); no se retrocede")
        elif r0.get("diaReporte") != dia or r0.get("corte", "").split(" ")[1:2] != [MES3[mes-1]] or r0.get("dia") != nuevo["dia"] or r0.get("mes") != nuevo["mes"]:
            data["resultados"] = nuevo
            cambios.append(f"resultados → día {dia} {MES3[mes-1]}")

    if a.avisos:
        av = leer_avisos(a.avisos)
        if av and av != data.get("avisos"):
            data["avisos"] = av
            cambios.append(f"avisos ({len(av)}, con fechas)")
        if av:  # respaldo para pantallas con versión anterior: solo los vigentes de hoy
            data["avisosTicker"] = avisos_vigentes(av, hoy)

    if a.ccrm:
        cc = leer_ccrm(a.ccrm)
        seg = data.setdefault("seguridad", {})
        c0 = seg.get("ccrm") or {}
        nuevo = dict(c0, **cc)
        viejo, llega = clave_corte(c0.get("corte")), clave_corte(cc["corte"])
        if viejo and llega and llega < viejo:
            informe.setdefault("omitidos", []).append(f"CCRM: el archivo trae el corte {cc['corte']}, más viejo que el publicado ({c0.get('corte')}); no se retrocede")
        elif nuevo != c0:
            seg["ccrm"] = nuevo
            cambios.append(f"CCRM → {cc['corte']} ({cc['total']['acum']} de {cc['total']['meta']})")

    if a.rh:
        bd, events = leer_rh(a.rh)
        fr = meta.get("fuenteRH") or {}
        if bd.get("csvh") != fr.get("csvh") or bd.get("at") != fr.get("baseDatos"):
            if a.nombres:
                per = personal_desde(bd, a.nombres)
                if per != data.get("personal"):
                    data["personal"] = per
                    cambios.append(f"cumpleaños ({len(per)} activos)")
                meta["fuenteRH"] = {"tablero": "Tablero RH Aranzazu", "baseDatos": bd.get("at"), "csvh": bd.get("csvh")}
            else:
                informe["necesita_nombres"] = True
        ev = eventos_desde(events)
        viejas = {s["imagen"] for s in data.get("eventosFotos", [])}
        nuevas = [s["imagen"] for s in ev]
        if ev != data.get("eventosFotos"):
            data["eventosFotos"] = ev
            cambios.append("eventos: " + ", ".join(dict.fromkeys(s["titulo"] for s in ev)))
        informe["fotos"] = nuevas
        informe["fotos_quitar"] = sorted(viejas - set(nuevas))

    if a.capacitacion:
        cap, av = leer_capacitacion(a.capacitacion, a.archivo_cap, data.get("personal"), hoy)
        c0 = data.get("capacitacion") or {}
        if c0.get("archivo") and c0["archivo"] > cap["archivo"]:
            informe.setdefault("omitidos", []).append(f"capacitación: {cap['archivo']} es más viejo que el publicado ({c0['archivo']}); no se retrocede")
        elif cap != c0:
            data["capacitacion"] = cap
            fs = sorted({r["fecha"] for r in cap["lista"]})
            cambios.append(f"capacitación → {cap['archivo']} ({len(cap['lista'])} colaboradores, {fs[0][8:]}–{fs[-1][8:]} {MES3[int(fs[-1][5:7])-1]})")
            if av:
                informe["avisos_capacitacion"] = av

    tema = TEMAS.get(hoy.month, "core")
    if meta.get("tema") != tema:
        meta["tema"] = tema
        cambios.append(f"tema del mes → {tema}")

    meta["esDemo"] = False
    despues = json.dumps(data, sort_keys=True, ensure_ascii=False)
    if despues != antes:
        if cambios:
            meta["actualizado"] = datetime.datetime.now(ZoneInfo("America/Mexico_City")).strftime("%Y-%m-%d %H:%M")
        json.dump(data, open(DATA, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    informe["cambios"] = cambios
    json.dump(informe, open(os.path.join(HERE, "_informe.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print(json.dumps(informe, ensure_ascii=False))


if __name__ == "__main__":
    main()
