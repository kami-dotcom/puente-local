# Puente — ruso → español

Primera versión para Windows: captura del PC, micrófono o ambos, transcripción en ruso, traducción al español y sugerencias bilingües cuando se detectan preguntas. Usa **Groq API**. No descarga modelos ni necesita instalar paquetes para el modo API.

## Abrir

1. Abre **dist/Puente-0.2.0.exe** con doble clic. No requiere instalar Python ni descargar modelos. Puedes mover ese archivo a otra carpeta. Cierra la versión anterior para evitar confundir sus ventanas.
2. Se abrirá la interfaz en Chrome o Edge y una pequeña ventana de control. Mantén la ventana de control abierta mientras usas Puente. Si cierras la interfaz, pulsa **Abrir Puente** para volver. El ejecutable utiliza un puerto libre entre 8765 y 8774.
3. En **Conexión y uso**, introduce una clave creada en <https://console.groq.com/keys> y pulsa **Comprobar conexión**. También se admite la variable de entorno `GROQ_API_KEY`.
4. Prueba primero **Probar con una frase en ruso**, que realiza una llamada real sin activar el micrófono.
5. Elige **Solo micrófono** para hablar o **Audio del PC** para escuchar la clase. Deja **Automático · por frases** y pulsa **Empezar a escuchar** una sola vez. Detecta pausas, traduce y sigue escuchando hasta que pulses **Detener escucha**. Para audio del PC, selecciona la pestaña/pantalla de la clase y activa **Compartir audio**. El audio compartido disponible depende del navegador y del origen elegido.
6. Con PC + micrófono, usa auriculares para evitar duplicar la voz. Detener termina la captura y procesa los últimos fragmentos. Si el permiso queda esperando, pulsa **Cancelar preparación**.
7. Exporta la sesión antes de cerrar la pestaña. No se guarda automáticamente la conversación.

La clave queda en la memoria del servidor y se elimina al cerrarlo o al pulsar **Olvidar clave**. No se escribe en archivos ni se devuelve a la interfaz. El modo API envía el audio, el tema y un contexto reciente limitado a Groq. La disponibilidad desde Rusia/VPN depende de la conexión, la cuenta y las condiciones del proveedor; no se modifican VPN, región ni ajustes de red.

## Consumo y latencia

- Predeterminado: **Automático · por frases**. Envía una frase tras unos 660 ms de silencio; si el habla continúa, divide el audio a los 6 segundos. Conserva 200 ms anteriores al inicio de voz. Sigue capturando mientras la API transcribe y traduce, sin volver a pulsar el botón.
- El resultado aparece por frases, no palabra por palabra. A la pausa o duración del tramo se suman la red, el procesamiento y la espera entre solicitudes. Se separan las llamadas de audio al menos 3,2 s y las de texto 6 s para limitar ráfagas; esto no garantiza evitar todas las cuotas de la cuenta.
- Si se acumulan frases pendientes, se agrupan en orden hasta 12 s de audio por solicitud. No se descartan sus muestras. Ante más de 45 s pendientes o 30 elementos, se detiene la captura y se termina la cola.
- **Ahorro · cada 30 s** conserva la escucha continua y reduce solicitudes. El modo automático consume la cuota más rápido; no garantiza dos horas gratuitas.
- La detección de pausas usa un umbral de volumen, descarta silencio y clics muy breves, y no identifica hablantes. Ruido constante, voz muy baja y voces simultáneas pueden empeorar el resultado.
- El historial enviado se limita a los últimos 700 caracteres y el tema a 400. Las propuestas pueden equivocarse y siempre requieren revisión.
- Los contadores persistentes contienen solo uso diario UTC: tokens, solicitudes y segundos enviados, no contenido ni claves. El ejecutable crea `Puente-datos/usage.json` junto a sí mismo; el arranque desde código usa `.runtime/usage.json`. No son las cuotas globales de tu cuenta.
- La aplicación se detiene preventivamente cerca de 180.000 tokens o 900 solicitudes de texto, y a 1800 solicitudes de audio por día UTC. Estos límites no garantizan gratuidad: mantén tu cuenta en el plan Free y revisa <https://console.groq.com/settings/limits>.
- No se cambia de proveedor ni se activa facturación. Si Groq devuelve un error 429 con una espera de hasta 60 s, se reintenta como máximo dos veces automáticamente. Los demás errores y las cuotas diarias detienen la captura y conservan la cola en memoria para reintentar.
- **Dos horas gratuitas por sesión aún necesitan una prueba completa de consumo.** Una clase con mucho contexto o preguntas puede consumir más tokens. Las cuotas pueden cambiar.

## Requisitos y desarrollo

El ejecutable incluye Python y su ventana de control. Necesita Windows de 64 bits, conexión a Internet, una clave de Groq y Chrome o Edge para compartir el audio del PC. No contiene ninguna clave ni modelos descargados.

Para ejecutar desde código: Python 3.10 o posterior, sin paquetes externos para `server.py`. **Iniciar Puente.cmd** busca primero el entorno `.venv`, después el Python ya disponible con Codex y después `py -3`.

```powershell
.\.venv\Scripts\python.exe server.py
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
node --test tests/audio.test.mjs
```

Para generar el ejecutable desde este proyecto, instala `pyinstaller==6.22.3` en `.venv` y ejecuta `scripts/build_exe.ps1`. El resultado es `dist/Puente-0.2.0.exe`; `Puente.spec` incluye solo la aplicación API, sus recursos y el runtime. El modo `Puente-0.2.0.exe --self-test RUTA_INFORME_JSON` verifica recursos, ventana, servidor y contadores sin consumir la API.

`config.json` contiene los modelos y puertos, nunca credenciales. El servidor solo escucha en `127.0.0.1`, sirve una lista cerrada de archivos y valida host, origen, tamaño y formato de las solicitudes.

`scripts/check_connection.py` consulta Groq sin clave ni datos para comprobar conectividad. `scripts/smoke_audio.py` es una prueba opcional con red: descarga un fragmento público en ruso del [repositorio whisper-asr-server](https://github.com/wudale/whisper-asr-server/blob/main/samples/ru.wav) y lo envía al servidor local ya conectado. Consume una transcripción y un análisis reales. Guarda el resultado en `test-results/live-audio.json`.

## Estado de validación — 20/11/2026

- Conexión autenticada a Groq y disponibilidad de `whisper-large-v3-turbo` y `openai/gpt-oss-20b`: verificadas en este equipo.
- Texto ruso → español, detección de preguntas, sugerencias y conservación de negaciones/horarios: comprobados con llamadas reales.
- Audio público ruso de 4,41 s → texto → traducción y sugerencias: comprobado; unos 2,7 s de procesamiento en esa prueba. No es una garantía de rendimiento futuro.
- Interfaz y exportación Markdown: comprobadas en navegador.
- La captura del PC se inició y se detuvo correctamente después de 51 segundos. Quedan pendientes una prueba con audio real de una clase y una sesión continua de dos horas. El selector del navegador puede esperar a que el usuario elija qué compartir; la preparación se puede cancelar.
- Actualización del 25/11/2026: 25 pruebas automáticas aprobadas: 14 del servidor, proveedor y arranque; 11 de audio y separación de solicitudes. Incluyen frases sucesivas sin reiniciar, habla continua, silencios, respuestas cortas, cierre, agrupación de audio y compatibilidad entre versiones. Las pruebas nuevas usan audio sintético y no sustituyen una clase real.

## Base local opcional

`local_server.py`, `requirements.txt`, `scripts/setup.ps1` y `scripts/download_models.py` conservan la base inicial para procesamiento local. **No forman parte del arranque API y no están instalados ni validados como aplicación terminada.** No ejecutes `setup.ps1` para probar Groq: ese script descarga varios GB para el modo local.
