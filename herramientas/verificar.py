"""Verifica y corrige la sincronía de las letras escuchando la voz.

Por cada canción de canciones/:
  1. Un reconocedor de voz (Whisper) oye la pista voz.mp3 y anota en qué segundo
     se canta cada palabra.
  2. Se buscan las letras disponibles en LRCLIB (sincronizadas y de solo texto).
  3. Cada letra se casa palabra por palabra con lo que se oyó. La hora de cada línea
     sale de la grabación misma, así que da igual si el audio trae introducción,
     si es otra versión o si un intermedio dura distinto.
  4. Se queda la letra con más líneas confirmadas y se reescribe letra.lrc.

Resultado por canción (canciones/informe.json):
  verificada  la mayoría de las líneas se oyeron en su sitio
  dudosa      no se pudo confirmar; la página la muestra con aviso

Uso:  .venv\\Scripts\\python herramientas\\verificar.py [--todo] [--modelo medium]
"""
from __future__ import annotations

import argparse
import difflib
import json
import re
import statistics
import subprocess
import sys
import urllib.parse
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import preparar as P  # noqa: E402

UMBRAL = 0.5       # fracción de líneas confirmadas para dar la letra por verificada
MINIMO = 8         # y al menos estas líneas confirmadas
PARCIAL = 0.35     # entre esto y UMBRAL se muestra avisando; por debajo se usa lo que oyó el reconocedor
BASURA = ("subtitul", "amara", "gracias por ver", "suscrib")  # frases que el reconocedor inventa en los silencios
ADELANTO = 0.25    # la línea aparece un instante antes de que se cante


def palabras_de(texto: str) -> list[str]:
    return re.findall(r"[a-z0-9ñ]+", P.sin_tildes(texto))


# ---------------------------------------------------------------- oír la voz
class Oido:
    def __init__(self, nombre: str) -> None:
        import torch
        import whisper

        self.equipo = "cuda" if torch.cuda.is_available() else "cpu"
        print(f"Cargando el reconocedor de voz «{nombre}» ({self.equipo})…", flush=True)
        self.modelo = whisper.load_model(nombre, device=self.equipo)

    def oir(self, voz: Path, idioma: str | None) -> list[list]:
        import numpy as np

        r = subprocess.run([P.ffmpeg(), "-v", "error", "-i", str(voz), "-ac", "1", "-ar", "16000", "-f", "s16le", "-"], capture_output=True)
        audio = np.frombuffer(r.stdout, dtype=np.int16).astype(np.float32) / 32768
        res = self.modelo.transcribe(audio, language=idioma, word_timestamps=True, condition_on_previous_text=False,
                                     temperature=0, fp16=self.equipo == "cuda", verbose=None)
        oido, crudo = [], []
        for seg in res.get("segments", []):
            for w in seg.get("words", []):
                crudo.append([w["word"].strip(), round(float(w["start"]), 2), round(float(w["end"]), 2)])
                for p in palabras_de(w["word"]):
                    oido.append([p, round(float(w["start"]), 2)])
        return {"palabras": oido, "crudo": crudo}


def letra_automatica(crudo: list[list]) -> list[tuple[float, str]]:
    """Último recurso: la letra tal como la oyó el reconocedor. Va en su segundo exacto, pero puede traer errores."""
    lineas, actual, inicio, fin_previo = [], [], 0.0, None
    for texto, ini, fin in crudo:
        if actual and (len(actual) >= 7 or (fin_previo is not None and ini - fin_previo > 0.8)):
            lineas.append((inicio, " ".join(actual)))
            actual = []
        if not actual:
            inicio = ini
        actual.append(texto)
        fin_previo = fin
    if actual:
        lineas.append((inicio, " ".join(actual)))
    salida = []
    for t, txt in lineas:
        if len(palabras_de(txt)) and not any(b in P.sin_tildes(txt) for b in BASURA):
            salida.append((round(max(t - ADELANTO, 0.0), 2), txt[:1].upper() + txt[1:]))
    return salida


# ---------------------------------------------------------------- letras candidatas
def candidatas(artista: str, titulo: str, duracion: float) -> list[dict]:
    q = urllib.parse.urlencode
    vistas, lista = set(), []

    def agregar(c):
        if c and (c.get("syncedLyrics") or c.get("plainLyrics")) and c.get("id") not in vistas:
            vistas.add(c.get("id"))
            lista.append(c)

    agregar(P.pedir("https://lrclib.net/api/get?" + q({"artist_name": artista, "track_name": titulo, "duration": round(duracion)})))
    consultas = [{"track_name": titulo, "artist_name": artista}] if artista else []
    consultas += [{"q": f"{artista} {titulo}".strip()}, {"track_name": titulo}, {"q": titulo}]
    for params in consultas:
        for c in P.pedir("https://lrclib.net/api/search?" + q(params)) or []:
            agregar(c)
    return lista


def lineas_de(c: dict) -> list[list[tuple[float | None, str]]]:
    """Una candidata puede dar dos versiones: la sincronizada y la de solo texto."""
    salida = []
    if c.get("syncedLyrics"):
        salida.append(lineas_lrc(c["syncedLyrics"]))
    if c.get("plainLyrics"):
        salida.append([(None, ln.strip()) for ln in c["plainLyrics"].splitlines() if ln.strip()])
    return salida


def lineas_lrc(lrc: str) -> list[tuple[float | None, str]]:
    ls = []
    for linea in lrc.splitlines():
        m = P.MARCA.match(linea.strip())
        if m:
            ls.append((int(m.group(1)) * 60 + float(m.group(2)), re.sub(r"<[^>]*>", "", P.MARCA.sub("", linea)).strip()))
    return sorted(ls, key=lambda x: x[0])


# ---------------------------------------------------------------- casar letra y voz
def alinear(lineas: list[tuple[float | None, str]], oido: list[list]) -> dict:
    """Devuelve las líneas con su hora real y qué fracción quedó confirmada."""
    letra = [(i, p) for i, (_, txt) in enumerate(lineas) for p in palabras_de(txt)]
    con_texto = [i for i, (_, txt) in enumerate(lineas) if palabras_de(txt)]
    if len(con_texto) < 6 or len(oido) < 20:
        return {"cobertura": 0.0, "lineas": []}
    sm = difflib.SequenceMatcher(None, [p for _, p in letra], [p for p, _ in oido], autojunk=False)
    casadas = sum(b.size for b in sm.get_matching_blocks())
    aciertos: dict[int, list[tuple[int, float]]] = {}
    inicio_linea: dict[int, int] = {}
    for k, (i, _) in enumerate(letra):
        inicio_linea.setdefault(i, k)
    for blq in sm.get_matching_blocks():
        for k in range(blq.size):
            i = letra[blq.a + k][0]
            aciertos.setdefault(i, []).append((blq.a + k - inicio_linea[i], oido[blq.b + k][1]))

    # hora oída de cada línea: la de su primera palabra reconocida, descontando las que van antes
    oida: dict[int, float] = {}
    for i in con_texto:
        n = len(palabras_de(lineas[i][1]))
        ac = aciertos.get(i, [])
        if len(ac) >= max(1, min(2, n)) and len(ac) >= 0.4 * n:
            pos, t = min(ac)
            oida[i] = t - min(pos * 0.35, 1.5)

    sincronizada = lineas[0][0] is not None
    if sincronizada:
        # Lo oído debe ser coherente con las vecinas: el corrimiento frente al .lrc original
        # cambia poco de una línea a la siguiente (solo salta donde la versión difiere).
        delta = {i: oida[i] - lineas[i][0] for i in oida}
        firmes: dict[int, float] = {}
        orden = sorted(delta)
        for n, i in enumerate(orden):
            vecinas = [delta[j] for j in orden[max(0, n - 3): n + 4] if abs(delta[j] - delta[i]) <= 0.7]
            if len(vecinas) >= 3:
                firmes[i] = statistics.median(vecinas)
        if not firmes:
            return {"cobertura": 0.0, "lineas": []}
        claves = sorted(firmes)

        def corrimiento(i: int) -> float:
            if i in firmes:
                return firmes[i]
            antes = [j for j in claves if j < i]
            despues = [j for j in claves if j > i]
            if not antes:
                return firmes[despues[0]]
            if not despues:
                return firmes[antes[-1]]
            a, b = antes[-1], despues[0]
            f = (lineas[i][0] - lineas[a][0]) / max(lineas[b][0] - lineas[a][0], 1e-6)
            return firmes[a] + f * (firmes[b] - firmes[a])

        tiempos = [lineas[i][0] + corrimiento(i) for i in range(len(lineas))]
        confirmadas = len(firmes)
    else:
        # Letra de solo texto: las líneas oídas fijan la hora; las demás se reparten entre ellas.
        claves = sorted(oida)
        limpias = []  # se descartan las que rompen el orden
        for i in claves:
            if not limpias or oida[i] > oida[limpias[-1]]:
                limpias.append(i)
        if len(limpias) < 4:
            return {"cobertura": 0.0, "lineas": []}
        tiempos = []
        for i in range(len(lineas)):
            if i in limpias:
                tiempos.append(oida[i])
                continue
            antes = [j for j in limpias if j < i]
            despues = [j for j in limpias if j > i]
            if not antes:
                tiempos.append(oida[despues[0]] - 3.0 * (despues[0] - i))
            elif not despues:
                tiempos.append(oida[antes[-1]] + 3.0 * (i - antes[-1]))
            else:
                a, b = antes[-1], despues[0]
                tiempos.append(oida[a] + (oida[b] - oida[a]) * (i - a) / (b - a))
        confirmadas = len(limpias)

    salida, previo = [], 0.0
    for (_, txt), t in zip(lineas, tiempos):
        t = max(t - ADELANTO, previo + 0.05, 0.0)
        salida.append((round(t, 2), txt))
        previo = t
    return {"cobertura": round(confirmadas / len(con_texto), 3), "confirmadas": confirmadas, "lineas": salida, "sincronizada": sincronizada,
            # qué parte de lo que se oyó está en esta letra: una letra recortada (sin los coros repetidos) explica poco
            "oido_explicado": round(casadas / len(oido), 3)}


def a_lrc(lineas: list[tuple[float, str]], duracion: float) -> str:
    """Escribe el .lrc y marca los intermedios largos para que la página muestre la cuenta regresiva."""
    filas = []
    for n, (t, txt) in enumerate(lineas):
        if t >= duracion - 0.3:
            break
        filas.append((t, txt))
        sig = lineas[n + 1][0] if n + 1 < len(lineas) else duracion
        fin = t + min(9.0, 2.0 + 0.55 * len(palabras_de(txt)))
        if txt and sig - fin > 6.0 and not (n + 1 < len(lineas) and not lineas[n + 1][1]):
            filas.append((round(fin, 2), ""))
    return "\n".join(f"[{int(t // 60):02d}:{t % 60:05.2f}]{txt}" for t, txt in sorted(filas)) + "\n"


# ---------------------------------------------------------------- principal
def main() -> int:
    ap = argparse.ArgumentParser(description="Verifica la sincronía de las letras oyendo la voz")
    ap.add_argument("--todo", action="store_true", help="vuelve a verificar también las ya verificadas")
    ap.add_argument("--modelo", default="medium", help="modelo de Whisper: small, medium, large-v3")
    ap.add_argument("--solo", default="", help="solo las canciones cuyo nombre contenga este texto")
    op = ap.parse_args()
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    ruta_informe = P.SALIDA / "informe.json"
    informe = json.loads(ruta_informe.read_text(encoding="utf-8")) if ruta_informe.exists() else {}
    carpetas = [c for c in sorted(P.SALIDA.glob("*/*")) if (c / "voz.mp3").exists() and op.solo.lower() in c.name.lower()]
    oido_m = None
    for n, carpeta in enumerate(carpetas, 1):
        clave = f"{carpeta.parent.name}/{carpeta.name}"
        previo = informe.get(clave, {})
        if previo.get("letra") == "verificada" and (carpeta / "letra.lrc").exists() and not op.todo:
            continue
        print(f"[{n}/{len(carpetas)}] {clave}", flush=True)
        try:
            dur = P.duracion_mp3(carpeta / "voz.mp3")
            cache = carpeta / "voz.palabras.json"
            oido_c = json.loads(cache.read_text(encoding="utf-8")) if cache.exists() else None
            if isinstance(oido_c, list):  # formato viejo: solo palabras
                oido_c = {"palabras": oido_c, "crudo": None}

            def escuchar():
                nonlocal oido_m
                oido_m = oido_m or Oido(op.modelo)
                r = oido_m.oir(carpeta / "voz.mp3", None if "inglés" in carpeta.parent.name.lower() else "es")
                cache.write_text(json.dumps(r, ensure_ascii=False), encoding="utf-8")
                return r

            if oido_c is None:
                oido_c = escuchar()
            oido = oido_c["palabras"]

            artista, _, titulo = carpeta.name.partition(" - ")
            if not titulo:
                artista, titulo = "", carpeta.name
            guardadas = carpeta / "letras.candidatas.json"
            if guardadas.exists():
                opciones = [[tuple(x) for x in ls] for ls in json.loads(guardadas.read_text(encoding="utf-8"))]
            else:
                opciones = [ls for c in candidatas(artista.strip(), titulo.strip(), dur) for ls in lineas_de(c)]
                guardadas.write_text(json.dumps(opciones, ensure_ascii=False), encoding="utf-8")
            resultados = [r for r in (alinear(ls, oido) for ls in opciones if ls) if r["lineas"]]
            pasa = lambda r: r["cobertura"] >= UMBRAL and r["confirmadas"] >= MINIMO
            sinc = [r for r in resultados if r["sincronizada"] and pasa(r)]
            texto = [r for r in resultados if not r["sincronizada"] and pasa(r)]
            porconf = lambda r: (r["confirmadas"], r["cobertura"])
            mejor = None
            if sinc:
                # La sincronizada a mano es más precisa en las líneas que no se alcanzan a oír;
                # la de solo texto solo gana si confirma muchas más líneas (letra más completa).
                mejor = max(sinc, key=porconf)
                if texto and max(texto, key=porconf)["confirmadas"] > 1.3 * mejor["confirmadas"]:
                    mejor = max(texto, key=porconf)
            elif texto:
                mejor = max(texto, key=porconf)
            elif resultados:
                mejor = max(resultados, key=lambda r: (r["cobertura"], r["sincronizada"]))
            dato = {"duracion": round(dur, 1), "opciones": len(opciones), "palabras_oidas": len(oido)}
            buena, dudosa = carpeta / "letra.lrc", carpeta / "letra.dudosa.lrc"
            if mejor and pasa(mejor):
                estado, lineas = "verificada", mejor["lineas"]
            elif mejor and mejor["cobertura"] >= PARCIAL:
                estado, lineas = "parcial", mejor["lineas"]
            else:
                if not oido_c.get("crudo"):
                    oido_c = escuchar()
                estado, lineas = "automatica", letra_automatica(oido_c["crudo"])
                if len(lineas) < 6:
                    estado = "no hay"
            if mejor and estado in ("verificada", "parcial"):
                dato.update(cobertura=mejor["cobertura"], confirmadas=mejor["confirmadas"], oido_explicado=mejor["oido_explicado"],
                            origen="sincronizada" if mejor["sincronizada"] else "texto")
            if estado != "no hay":
                # comprobación independiente: los arranques de línea frente a los arranques de la voz
                cruce = P.cuadrar(P.actividad_voz(carpeta / "voz.mp3"), [t for t, txt in lineas if txt])
                dato.update(cruce_desfase=cruce["desfase"], cruce_nitidez=cruce["nitidez"], lineas=sum(1 for _, txt in lineas if txt))
                destino, otro = (buena, dudosa) if estado == "verificada" else (dudosa, buena)
                destino.write_text(a_lrc(lineas, dur), encoding="utf-8")
                otro.unlink(missing_ok=True)
            else:
                buena.unlink(missing_ok=True)
                dudosa.unlink(missing_ok=True)
            dato["letra"] = estado
            informe[clave] = dato
            ruta_informe.write_text(json.dumps(informe, ensure_ascii=False, indent=1), encoding="utf-8")
            print(f"   {estado}: {round(dato.get('cobertura', 0) * 100)} % de las líneas confirmadas ({len(opciones)} letras probadas)", flush=True)
        except Exception as e:
            print(f"   ERROR: {e}", flush=True)

    P.escribir_catalogo()
    resumen: dict[str, list[str]] = {}
    for k, v in informe.items():
        resumen.setdefault(v.get("letra", "?"), []).append(k)
    print("\n" + " · ".join(f"{e}: {len(l)}" for e, l in resumen.items()))
    for estado in ("parcial", "automatica", "no hay"):
        for k in resumen.get(estado, []):
            print(f"  {estado}: {k}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
