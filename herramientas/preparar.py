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
import subprocess
import sys
import tempfile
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
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            return json.load(r)
    except Exception:
        return None


def buscar_letra(artista: str, titulo: str, duracion: float) -> str | None:
    """Devuelve la letra en formato LRC, o None si no hay versión sincronizada."""
    q = urllib.parse.urlencode
    exacta = pedir("https://lrclib.net/api/get?" + q(
        {"artist_name": artista, "track_name": titulo, "duration": round(duracion)}))
    if exacta and exacta.get("syncedLyrics"):
        return exacta["syncedLyrics"]
    params = {"track_name": titulo}
    if artista:
        params["artist_name"] = artista
    candidatas = [c for c in (pedir("https://lrclib.net/api/search?" + q(params)) or []) if c.get("syncedLyrics")]
    if not candidatas:
        return None
    # La grabación que más se parezca en duración es la que mejor va a cuadrar con el audio.
    mejor = min(candidatas, key=lambda c: abs((c.get("duration") or 0) - duracion))
    if abs((mejor.get("duration") or 0) - duracion) > 12:
        return None
    return mejor["syncedLyrics"]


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


def main() -> int:
    ap = argparse.ArgumentParser(description="Prepara las canciones del karaoke")
    ap.add_argument("--solo-letras", action="store_true", help="no separa nada; solo busca las letras que faltan")
    op = ap.parse_args()
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    ENTRADA.mkdir(exist_ok=True)
    archivos = sorted(p for p in ENTRADA.rglob("*") if p.is_file() and p.suffix.lower() in AUDIO)
    if not archivos:
        print(f"No hay canciones en {ENTRADA}\nPon ahí los archivos así:  entrada\\Salsa\\Artista - Título.mp3")
        return 1

    separador = None
    sin_letra, fallidas, nuevas = [], [], 0
    for n, origen in enumerate(archivos, 1):
        genero = origen.parent.name if origen.parent != ENTRADA else "Varios"
        nombre = origen.stem.strip()
        artista, _, titulo = nombre.partition(" - ")
        if not titulo:
            artista, titulo = "", nombre
        destino = SALIDA / genero / nombre
        print(f"[{n}/{len(archivos)}] {genero} / {nombre}")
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
            if not lrc.exists():
                letra = buscar_letra(artista.strip(), titulo.strip(), dur)
                if letra:
                    lrc.write_text(letra, encoding="utf-8")
                else:
                    sin_letra.append(f"{genero} / {nombre}")
                    print("   sin letra sincronizada")
        except Exception as e:  # una canción dañada no debe tumbar las demás
            fallidas.append(f"{genero} / {nombre}: {e}")
            print(f"   ERROR: {e}")

    print(f"\nListo: {nuevas} canciones nuevas separadas. Carpeta: {SALIDA}")
    if sin_letra:
        print(f"\nSin letra sincronizada ({len(sin_letra)}). Revisa que el nombre sea «Artista - Título» exacto,")
        print("o guarda tú un archivo letra.lrc en la carpeta de la canción:")
        for s in sin_letra:
            print("  -", s)
    if fallidas:
        print(f"\nNo se pudieron preparar ({len(fallidas)}):")
        for s in fallidas:
            print("  -", s)
    return 0


if __name__ == "__main__":
    sys.exit(main())
