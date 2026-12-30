"""Prepara las canciones para Karaoke Familiar.

Entrada :  entrada/<Género>/<Artista> - <Título>.mp3   (o m4a, wav, flac, ogg, opus…)
Salida  :  canciones/<Género>/<Artista> - <Título>/instrumental.mp3
                                                   voz.mp3
                                                   letra.lrc   (si se encuentra)

Por cada archivo: separa la voz del resto (Demucs) y busca la letra sincronizada
en LRCLIB (lrclib.net). Lo ya preparado se salta, así que se puede volver a
correr cada vez que se agregan canciones.

Uso:  PREPARAR.bat        (o:  .venv\\Scripts\\python herramientas\\preparar.py)
      --solo-letras       vuelve a buscar solo las letras que faltan
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import tempfile
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
ENTRADA = RAIZ / "entrada"
SALIDA = RAIZ / "canciones"
AUDIO = {".mp3", ".m4a", ".aac", ".wav", ".flac", ".ogg", ".opus", ".wma", ".webm"}
FRECUENCIA = 44100


def ffmpeg() -> str:
    import imageio_ffmpeg

    return imageio_ffmpeg.get_ffmpeg_exe()


def correr(args: list[str]) -> None:
    r = subprocess.run(args, capture_output=True)
    if r.returncode != 0:
        raise RuntimeError(r.stderr.decode("utf-8", "replace")[-400:])


# ---------------------------------------------------------------- letras
def pedir(url: str):
    req = urllib.request.Request(url, headers={"User-Agent": "karaoke-familiar/1.0"})
    for _ in range(2):
        try:
            with urllib.request.urlopen(req, timeout=25) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return None
        except Exception:
            pass
    return None


MARCA = re.compile(r"\[(\d+):(\d+(?:\.\d+)?)\]")


def tiempos_lrc(lrc: str) -> list[float]:
    """Segundo en que empieza cada línea que tiene texto."""
    t = []
    for linea in lrc.splitlines():
        m = MARCA.match(linea.strip())
        if m and MARCA.sub("", linea).strip():
            t.append(int(m.group(1)) * 60 + float(m.group(2)))
    return t


def mover_lrc(lrc: str, seg: float) -> str:
    def f(m):
        t = max(0.0, int(m.group(1)) * 60 + float(m.group(2)) + seg)
        return f"[{int(t // 60):02d}:{t % 60:05.2f}]"
    return MARCA.sub(f, lrc)


def actividad_voz(voz: Path):
    """La pista de voz reducida a 20 valores por segundo: 1 si alguien canta, 0 si no."""
    import numpy as np

    r = subprocess.run([ffmpeg(), "-v", "error", "-i", str(voz), "-ac", "1", "-ar", "8000", "-f", "s16le", "-"], capture_output=True)
    x = np.frombuffer(r.stdout, dtype=np.int16).astype(np.float32) / 32768
    n = len(x) // 400
    e = np.sqrt((x[: n * 400].reshape(n, 400) ** 2).mean(1))
    return (e > 0.12 * (np.percentile(e, 95) + 1e-9)).astype(np.float32)


def cuadrar(act, tiempos: list[float]) -> dict:
    """Compara la letra con la voz real de la grabación.

    Una línea bien puesta empieza donde la voz arranca: poca voz justo antes y voz justo
    después. Se prueban desfases de -10 a +30 s (las versiones de video suelen traer una
    introducción) y se queda el que mejor hace coincidir los arranques. Devuelve:
      puntaje  contraste medio en el mejor desfase (-1 a 1)
      nitidez  cuánto sobresale ese desfase frente a todos los demás (en desviaciones)
      segundo  lo mismo para el mejor desfase que esté a más de 1 s del elegido
    Una letra de otra versión no produce un pico claro: nitidez baja o casi igual a segundo.
    """
    import numpy as np

    nada = {"desfase": 0.0, "puntaje": -1.0, "nitidez": 0.0, "segundo": 0.0}
    if len(tiempos) < 6 or len(act) < 400:
        return nada
    c = np.concatenate([[0.0], np.cumsum(act)])
    n = len(act)
    t = np.asarray(tiempos)[None, :]
    desfases = np.arange(-10.0, 30.001, 0.05)
    d = desfases[:, None]

    def media(a, b):
        ia = np.clip(((t + d + a) * 20).astype(int), 0, n)
        ib = np.clip(((t + d + b) * 20).astype(int), 0, n)
        return (c[ib] - c[ia]) / np.maximum(ib - ia, 1)

    contraste = media(0.0, 0.8) - media(-0.6, -0.1)
    dentro = ((t + d) >= 0.6) & ((t + d) <= n / 20 - 1.0)
    valido = dentro.mean(1) >= 0.85
    if valido.sum() < 40:
        return nada
    puntajes = (contraste * dentro).sum(1) / np.maximum(dentro.sum(1), 1)
    # ante dos desfases casi igual de buenos, gana el más pequeño
    i = int(np.argmax(np.where(valido, puntajes - 0.004 * np.abs(desfases), -9.0)))
    media_p, desv_p = puntajes[valido].mean(), puntajes[valido].std() + 1e-9
    lejos = valido & (np.abs(desfases - desfases[i]) > 1.0)
    return {
        "desfase": float(round(desfases[i], 2)),
        "puntaje": float(round(puntajes[i], 3)),
        "nitidez": float(round((puntajes[i] - media_p) / desv_p, 1)),
        "segundo": float(round((puntajes[lejos].max() - media_p) / desv_p, 1)) if lejos.any() else 0.0,
    }


def cuadra(r: dict) -> bool:
    """¿Se puede dar por sincronizada? Arranques muy marcados, o un pico único y claro."""
    return r["puntaje"] >= 0.18 or (r["nitidez"] >= 3.0 and r["nitidez"] - r["segundo"] >= 0.5)


def buscar_letra(artista: str, titulo: str, duracion: float, voz: Path | None = None) -> dict | None:
    """Busca en LRCLIB la letra sincronizada que mejor cuadra con ESTA grabación.

    Una misma canción tiene varias versiones (álbum, en vivo, remasterizada) con tiempos
    distintos; se prueban todas contra la pista de voz y se elige la de mejor puntaje.
    """
    q = urllib.parse.urlencode
    vistas, candidatas = set(), []

    def agregar(c):
        if c and c.get("syncedLyrics") and c.get("id") not in vistas:
            vistas.add(c.get("id"))
            candidatas.append(c)

    agregar(pedir("https://lrclib.net/api/get?" + q({"artist_name": artista, "track_name": titulo, "duration": round(duracion)})))
    consultas = [{"track_name": titulo, "artist_name": artista}] if artista else []
    consultas += [{"q": f"{artista} {titulo}".strip()}, {"track_name": titulo}]
    for params in consultas:
        for c in pedir("https://lrclib.net/api/search?" + q(params)) or []:
            agregar(c)
        if len(candidatas) >= 12:
            break
    if artista:  # que una búsqueda solo por título no traiga la canción de otro artista
        clave = sin_tildes(artista).split()[0]
        propias = [c for c in candidatas if clave in sin_tildes(c.get("artistName") or "")]
        candidatas = propias or candidatas
    candidatas.sort(key=lambda c: abs((c.get("duration") or 0) - duracion))
    candidatas = candidatas[:10]
    if not candidatas:
        return None
    if voz is None:
        return {"lrc": candidatas[0]["syncedLyrics"], "desfase": 0.0, "puntaje": None, "cuadra": True, "candidatas": len(candidatas)}
    act = actividad_voz(voz)
    mejor = None
    for c in candidatas:
        r = cuadrar(act, tiempos_lrc(c["syncedLyrics"]))
        # primero las que cuadran; entre ellas, la de arranques más marcados
        if mejor is None or (cuadra(r), r["puntaje"]) > (cuadra(mejor), mejor["puntaje"]):
            mejor = dict(r, lrc=c["syncedLyrics"], dif_duracion=round((c.get("duration") or 0) - duracion, 1))
    mejor["candidatas"] = len(candidatas)
    mejor["cuadra"] = cuadra(mejor)
    if abs(mejor["desfase"]) >= 0.15:
        mejor["lrc"] = mover_lrc(mejor["lrc"], mejor["desfase"])
    return mejor


def sin_tildes(s: str) -> str:
    return "".join(ch for ch in unicodedata.normalize("NFD", s.lower()) if unicodedata.category(ch) != "Mn")


# ---------------------------------------------------------------- separación
class Separador:
    def __init__(self) -> None:
        import torch
        from demucs.pretrained import get_model

        self.torch = torch
        self.equipo = "cuda" if torch.cuda.is_available() else "cpu"
        print(f"Cargando el separador de voz ({'tarjeta gráfica' if self.equipo == 'cuda' else 'procesador: irá más lento'})…")
        self.modelo = get_model("htdemucs")
        self.modelo.eval()

    def separar(self, origen: Path, destino: Path) -> float:
        import soundfile as sf
        from demucs.apply import apply_model

        torch = self.torch
        with tempfile.TemporaryDirectory(prefix="kf-") as tmp:
            wav = Path(tmp) / "entrada.wav"
            correr([ffmpeg(), "-y", "-v", "error", "-i", str(origen), "-vn", "-ac", "2", "-ar", str(FRECUENCIA), str(wav)])
            datos, _ = sf.read(str(wav), dtype="float32", always_2d=True)
            mezcla = torch.from_numpy(datos.T.copy())
            ref = mezcla.mean(0)
            media, desv = ref.mean(), ref.std() + 1e-8
            with torch.no_grad():
                try:
                    pistas = apply_model(self.modelo, ((mezcla - media) / desv)[None], device=self.equipo, split=True, overlap=0.25)[0]
                except RuntimeError as e:
                    if self.equipo != "cuda" or "out of memory" not in str(e).lower():
                        raise
                    print("   (la tarjeta gráfica se quedó sin memoria; sigo con el procesador)")
                    torch.cuda.empty_cache()
                    self.equipo = "cpu"
                    pistas = apply_model(self.modelo, ((mezcla - media) / desv)[None], device="cpu", split=True, overlap=0.25)[0]
            pistas = pistas.cpu() * desv + media
            i_voz = self.modelo.sources.index("vocals")
            voz = pistas[i_voz]
            instrumental = pistas.sum(0) - voz
            destino.mkdir(parents=True, exist_ok=True)
            for nombre, pista in (("instrumental", instrumental), ("voz", voz)):
                w = Path(tmp) / f"{nombre}.wav"
                sf.write(str(w), pista.clamp(-1, 1).T.numpy(), FRECUENCIA, subtype="PCM_16")
                # Se escribe con otro nombre y se renombra al final: si se corta a la mitad no queda un mp3 dañado.
                parcial = destino / f"{nombre}.parcial.mp3"
                correr([ffmpeg(), "-y", "-v", "error", "-i", str(w), "-b:a", "192k", str(parcial)])
                parcial.replace(destino / f"{nombre}.mp3")
            return mezcla.shape[1] / FRECUENCIA


def duracion_mp3(ruta: Path) -> float:
    r = subprocess.run([ffmpeg(), "-i", str(ruta)], capture_output=True)
    for linea in r.stderr.decode("utf-8", "replace").splitlines():
        if "Duration:" in linea:
            h, m, s = linea.split("Duration:")[1].split(",")[0].strip().split(":")
            return int(h) * 3600 + int(m) * 60 + float(s)
    return 0.0


def escribir_catalogo() -> int:
    """canciones/catalogo.json: lo lee la página cuando se abre con KARAOKE.bat."""
    lista = []
    ruta = SALIDA / "informe.json"
    informe = json.loads(ruta.read_text(encoding="utf-8")) if ruta.exists() else {}
    for carpeta in sorted(SALIDA.glob("*/*")):
        if (carpeta / "instrumental.mp3").exists() and (carpeta / "voz.mp3").exists():
            letra = True if (carpeta / "letra.lrc").exists() else "dudosa" if (carpeta / "letra.dudosa.lrc").exists() else False
            if letra == "dudosa" and informe.get(f"{carpeta.parent.name}/{carpeta.name}", {}).get("letra") in ("parcial", "automatica"):
                letra = informe[f"{carpeta.parent.name}/{carpeta.name}"]["letra"]
            lista.append({"genero": carpeta.parent.name, "nombre": carpeta.name, "letra": letra})
    (SALIDA / "catalogo.json").write_text(json.dumps(lista, ensure_ascii=False, indent=1), encoding="utf-8")
    return len(lista)


def main() -> int:
    ap = argparse.ArgumentParser(description="Prepara las canciones del karaoke")
    ap.add_argument("--solo-letras", action="store_true", help="no separa nada; solo busca las letras que faltan")
    ap.add_argument("--rehacer-letras", action="store_true", help="vuelve a buscar y cuadrar todas las letras")
    op = ap.parse_args()
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    ENTRADA.mkdir(exist_ok=True)
    archivos = sorted(p for p in ENTRADA.rglob("*") if p.is_file() and p.suffix.lower() in AUDIO)
    if not archivos:
        print(f"No hay canciones en {ENTRADA}\nPon ahí los archivos así:  entrada\\Salsa\\Artista - Título.mp3")
        return 1

    ruta_informe = SALIDA / "informe.json"
    informe = json.loads(ruta_informe.read_text(encoding="utf-8")) if ruta_informe.exists() else {}
    separador = None
    fallidas, nuevas = [], 0
    for n, origen in enumerate(archivos, 1):
        genero = origen.parent.name if origen.parent != ENTRADA else "Varios"
        nombre = origen.stem.strip()
        artista, _, titulo = nombre.partition(" - ")
        if not titulo:
            artista, titulo = "", nombre
        destino = SALIDA / genero / nombre
        clave = f"{genero}/{nombre}"
        print(f"[{n}/{len(archivos)}] {clave}", flush=True)
        try:
            listo = (destino / "instrumental.mp3").exists() and (destino / "voz.mp3").exists()
            if not listo:
                if op.solo_letras:
                    continue
                separador = separador or Separador()
                dur = separador.separar(origen, destino)
                nuevas += 1
            else:
                dur = duracion_mp3(destino / "instrumental.mp3")
            lrc = destino / "letra.lrc"
            if op.rehacer_letras or not (lrc.exists() or (destino / "letra.dudosa.lrc").exists()):
                r = buscar_letra(artista.strip(), titulo.strip(), dur, destino / "voz.mp3")
                dato = {"duracion": round(dur, 1), "letra": "no hay"}
                if r:
                    dato.update({k: r.get(k) for k in ("desfase", "puntaje", "nitidez", "segundo", "candidatas", "dif_duracion")})
                    # la que no cuadra se guarda con otro nombre: la página la muestra avisando que no está verificada
                    bueno, malo = (lrc, destino / "letra.dudosa.lrc") if r["cuadra"] else (destino / "letra.dudosa.lrc", lrc)
                    bueno.write_text(r["lrc"], encoding="utf-8")
                    malo.unlink(missing_ok=True)
                    dato["letra"] = "cuadra" if r["cuadra"] else "dudosa"
                    print(f"   letra {dato['letra']}: puntaje {r['puntaje']}, nitidez {r.get('nitidez')}, desfase {r['desfase']:+.2f} s", flush=True)
                else:
                    print("   sin letra sincronizada", flush=True)
                informe[clave] = dato
                SALIDA.mkdir(exist_ok=True)
                ruta_informe.write_text(json.dumps(informe, ensure_ascii=False, indent=1), encoding="utf-8")
        except Exception as e:  # una canción dañada no debe tumbar las demás
            fallidas.append(f"{clave}: {e}")
            print(f"   ERROR: {e}", flush=True)

    total = escribir_catalogo()
    print(f"\nListo: {nuevas} canciones nuevas separadas, {total} en el repertorio. Carpeta: {SALIDA}")
    for estado, titulo_estado in (("dudosa", "Con letra SIN VERIFICAR: no cuadra bien con esta grabación; consigue la versión de estudio"), ("no hay", "Sin letra sincronizada")):
        lista = [k for k, v in informe.items() if v.get("letra") == estado]
        if lista:
            print(f"\n{titulo_estado} ({len(lista)}):")
            for k in lista:
                print("  -", k)
    if fallidas:
        print(f"\nNo se pudieron preparar ({len(fallidas)}):")
        for f in fallidas:
            print("  -", f)
    return 0


if __name__ == "__main__":
    sys.exit(main())
