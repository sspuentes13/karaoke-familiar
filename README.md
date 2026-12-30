# Karaoke Familiar

Página de karaoke para la casa: se elige la canción por género, suena la música y la
letra sale en grande, pintándose a medida que avanza. La voz original va en una pista
aparte, así que se puede bajar, subir o apagar.

Funciona con y sin internet. La página se instala como aplicación y las canciones se
guardan en el navegador del computador que se conecta al videobeam.

**La música no está en este repositorio** (es de sus autores). Cada quien carga sus
propios archivos de audio desde su computador.

## 1. Preparar las canciones (una vez, con internet)

1. Copia tus archivos de audio a `entrada`, una carpeta por género, con el nombre
   `Artista - Título`:

   ```
   entrada\Salsa\Artista - Título.mp3
   entrada\Vallenato\Artista - Título.m4a
   ```

2. Doble clic en `PREPARAR.bat`. La primera vez instala el separador de voz
   (unos 3 GB). Después, por cada canción:
   - separa la voz del acompañamiento (Demucs),
   - busca la letra sincronizada en [LRCLIB](https://lrclib.net).

3. El resultado queda en `canciones`:

   ```
   canciones\Salsa\Artista - Título\instrumental.mp3
                                    voz.mp3
                                    letra.lrc
   ```

Se puede volver a correr cada vez que se agregan canciones: lo ya preparado se salta.
Al final avisa cuáles quedaron sin letra. Para esas, revisa que el nombre esté bien
escrito, o guarda a mano un archivo `letra.lrc` en la carpeta de la canción.

Después, `PREPARAR.bat` verifica la sincronía oyendo la voz: un reconocedor de voz
anota en qué segundo se canta cada palabra y la letra se casa con eso, línea por línea.
Así la letra cuadra aunque el audio traiga introducción o sea otra versión. En la lista
cada canción queda de una de tres formas:

- sin etiqueta: letra verificada;
- **letra verificada a medias**: se confirmó menos de la mitad de las líneas;
- **letra automática**: no se encontró la letra y se usa lo que oyó el reconocedor,
  que va en su segundo exacto pero puede traer palabras equivocadas.

El detalle queda en `canciones\informe.json`.

## 2. Abrir el karaoke

**En el computador donde están las canciones:** doble clic en `KARAOKE.bat`. Lee el
repertorio directo de la carpeta `canciones`, sin internet y sin cargar nada a mano.
No cierres la ventana negra mientras cantan.

**En otro computador, o desde la página publicada:**

1. Abre la página en Chrome o Edge (la dirección de GitHub Pages, o `index.html`).
2. **Cargar canciones** → elige la carpeta `canciones`.
3. Quedan guardadas en ese navegador. Desde ahí ya no hace falta internet.

Para tenerla como aplicación: en Chrome, menú ⋮ → *Transmitir, guardar y compartir* →
*Instalar página como aplicación*. Hay que abrirla una vez con internet.

Si el computador de la cena es otro, lleva la carpeta `canciones` en una memoria USB
y cárgala allá.

## 3. La noche del karaoke

- Filtra por género o busca por nombre. **Cantar** empieza ya; **+ Cola** la apunta
  para después (con el nombre de quien canta, si quieres).
- Hay una canción de prueba para cuadrar el sonido y el videobeam antes de empezar.

| Tecla | Hace |
|---|---|
| Espacio | Pausa / seguir |
| ← → | Retroceder / adelantar 5 segundos |
| V | Voz original: sí / no |
| ↑ ↓ | Subir / bajar la voz original |
| , . | La letra sale más tarde / más pronto |
| + − | Letra más grande / más pequeña |
| T | Fondo negro / fondo blanco |
| F | Pantalla completa |
| N | Siguiente de la cola |
| R | Reiniciar la canción |
| Esc | Volver al repertorio |

## Cuadrar el videobeam

Antes de empezar pulsa **Probar pantalla**. Muestra un marco en los bordes, la letra
de muestra y ocho cuadros de gris:

- Si el marco se corta en algún borde, sube el **Margen**.
- Si los cuadros oscuros se confunden entre sí, hay mucha luz: cambia el **Tema** y
  quédate con el que se lea mejor desde el fondo de la sala.
- Ajusta el **Tamaño** de la letra. Nunca se sale de la pantalla: una línea larga se
  achica sola.

Con un proyector de poca luz: pared o sábana blanca bien tensada, imagen de no más de
2 m de ancho, salida del computador en la resolución del proyector (1280×720 en los
más comunes) y las luces de la sala detrás del público.

**Si la letra va adelantada o atrasada**, corrígela con `,` y `.`; el ajuste queda
guardado para esa canción.
