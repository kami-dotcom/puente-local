# Puente Local 0.4.0

Traductor automático ruso o inglés → español para Windows. Captura el audio del PC, el micrófono o ambos. Reconoce voz con Sherpa-ONNX: T-one para ruso y Zipformer para inglés. Traduce con Argos/CTranslate2 en CPU: ruso → inglés → español, o inglés → español directamente. No necesita Internet ni una clave para transcribir y traducir.

## Abrir

Descarga `Puente-Local-0.4.0-Windows-x64.zip` de [Releases](https://github.com/kami-dotcom/puente-local/releases/latest), extrae toda la carpeta y abre `Puente.exe`. El ZIP contiene los modelos; descargar solo el código fuente de GitHub no incluye el ejecutable ni los modelos.

Haz doble clic en `dist/Puente-Local-0.4.0/Puente.exe` y conserva las carpetas `models` y `_internal` junto al ejecutable. No necesitas instalar Python ni CUDA. La carpeta incluye los motores de voz de ambos idiomas y los modelos de traducción; no hay descargas al iniciar.

Espera a «Local listo», selecciona Ruso o Inglés y la fuente y pulsa **Empezar a escuchar** una sola vez. Para el audio del PC, usa Chrome o Edge y activa **Compartir audio** al seleccionar la pantalla o pestaña. La escucha continúa hasta **Detener escucha**, sin límite de 20 segundos. Detener procesa la última frase. Exporta antes de cerrar: la conversación y el audio no se guardan automáticamente.

La ventana pequeña mantiene el motor activo. El programa reutiliza únicamente instancias de la misma versión y busca un puerto libre entre 8765 y 8774; en Windows reclama el puerto de forma exclusiva para evitar colisiones con la edición anterior.

## Comportamiento y límites

- El navegador envía bloques de 400 ms únicamente al servidor de este equipo. El reconocimiento conserva el estado entre bloques y detecta pausas. La traducción provisional se actualiza como máximo cada 800 ms de audio cuando cambia el texto.
- Las pausas finalizan una frase; el motor también limita cada segmento a 12 segundos. La sesión sigue abierta y no tiene cuota de horas.
- Una sola solicitud de audio está en proceso. Si se acumula audio, agrupa hasta 2 segundos conservando el orden. Al superar 20 segundos pendientes, detiene la captura y termina la cola. Un reintento utiliza el mismo número de secuencia y cuerpo para evitar duplicados.
- Las frases provisionales pueden cambiar. Estos modelos pequeños pueden perder precisión con términos técnicos, lenguaje coloquial, ruido o voces simultáneas. El paso por inglés puede introducir errores de significado. Se mantiene visible el texto original y cada entrada conserva su idioma, también al exportar. El selector se bloquea mientras hay captura o audio pendiente.
- No se ha probado todavía una clase real completa de dos horas. La ausencia de cuotas no es una garantía de estabilidad ni de precisión durante una clase.

## Sugerencias opcionales

En **Sugerencias y uso**, conecta tu propia clave de Groq; después activa la casilla **Activar sugerencias con Groq**. Solo esta opción envía transcripciones, contexto y un historial limitado a Groq. No se envía audio. La traducción local funciona aunque la API falle o agote su cuota. Las propuestas usan el idioma de la entrada, junto con su traducción al español. No se dicen ni se envían automáticamente.

La clave permanece únicamente en memoria. `Puente-datos/usage.json` guarda contadores de uso, no contenido. No hay cambio automático de proveedor ni activación de facturación. La gratuidad y disponibilidad de Groq dependen de la cuenta y de las condiciones vigentes del proveedor.

## Validación

El 06/12/2026 se añadió inglés y se comprobaron ambos idiomas con audio real de muestra, traducción local sin llamadas a nube, cambio de idioma, reintentos y exportaciones mixtas. Pasaron 30 pruebas Python y 22 JavaScript. El modelo inglés añade unos 73 MB instalados. En la muestra inglesa de 6,625 segundos, el primer texto apareció después de recibir 1,2 segundos de audio; el procesamiento total fue aproximadamente 1,2 segundos en este equipo. Estas cifras no incluyen el navegador ni predicen la latencia o precisión de una clase completa.

El 25/11/2026 se comprobaron el motor real, los límites del servidor, el aislamiento de las sugerencias, el orden y reintento de bloques, las pausas, el cierre y el arranque portátil. Los informes están en `test-results/` (no se distribuyen con la aplicación).

En la muestra pública incluida con el modelo, de 6,36 segundos, el primer texto apareció tras recibir 1,6 segundos de audio; la suma del procesamiento fue aproximadamente 0,56 segundos en este equipo. Esto mide el motor y no incluye el selector del navegador ni constituye una garantía de latencia. La traducción de una frase sobre una reunión conservó la negación y la hora; la muestra coloquial reveló errores de traducción, por lo que no se considera validada la precisión general.

El ejecutable se prueba desde una copia independiente, con el directorio de desarrollo fuera de PATH y sin una clave API. Su autocomprobación verifica reconocimiento de voz en ruso e inglés y ambos modelos de traducción. La muestra inglesa conserva las lámparas amarillas, pero confunde parte del contexto; la calidad general de estos modelos sigue siendo una limitación.

## Desarrollo

Para preparar un clon limpio en Windows, instala Python 3.12 o posterior de 64 bits. Las pruebas JavaScript requieren Node.js 24 o posterior; Node no es necesario para ejecutar el traductor. `setup_local.ps1` detecta Python mediante `py`, `python` o `python3`, crea `.venv-local` y descarga las dependencias y los modelos. Si el entorno ya existe, lo reutiliza. No necesitas el antiguo entorno `.venv` ni Codex.

```powershell
.\scripts\setup_local.ps1
.\.venv-local\Scripts\python.exe server.py --open
.\.venv-local\Scripts\python.exe -m unittest discover -s tests -v
node --test tests/audio.test.mjs tests/local-live.test.mjs
.\scripts\build_local.ps1
.\.venv-local\Scripts\python.exe scripts/test_portable_local.py
```

Si Python no está disponible en PATH, indica su ruta al preparar el proyecto: `.\scripts\setup_local.ps1 -PythonPath 'C:\Python312\python.exe'`. La descarga inicial necesita Internet; la aplicación preparada funciona sin conexión.

El servidor escucha solo en 127.0.0.1, valida host y origen y exige una cabecera propia en las solicitudes que modifican estado. Solo sirve recursos de una lista explícita. Los modelos no se descargan al abrir la aplicación; la descarga pertenece exclusivamente al script de preparación.

La documentación histórica de la versión API está en `README-API-0.2.0.md`; sus ejecutables anteriores no se distribuyen en este repositorio. Los scripts antiguos `setup.ps1`, `download_models.py` y `local_server.py` corresponden al prototipo Whisper/Ollama: no son el arranque de esta versión y pueden descargar varios GB. Usa `setup_local.ps1` para la edición actual.
