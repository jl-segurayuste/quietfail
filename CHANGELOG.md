# Cambios

Formato basado en [Keep a Changelog](https://keepachangelog.com/es-ES/1.1.0/); versiones según
[SemVer](https://semver.org/lang/es/). Cada versión publicada tiene su etiqueta `vX.Y.Z` y su
release en GitHub; desde la 0.2.5, también su paquete en PyPI. Las versiones anteriores a la
0.2.3 no tienen etiqueta: se publicaron solo en la rama principal.

## [Sin publicar]

### Seguridad
- Una tubería (FIFO) dentro de la carpeta dejaba el análisis esperando para siempre, y un script con
  miles de niveles de anidamiento lo paraba entero. Ahora se saltan y se avisa.
- Los nombres y textos de ficheros ajenos se escapan al mostrarlos: podían llevar secuencias que
  borran líneas de la terminal y esconder un hallazgo.

### Añadido
- `--json`: hallazgos y ficheros que no se pudieron analizar, para otras herramientas.

## [0.2.7] — 2026-12-11

### Cambiado
- Bash: menos falsos positivos, sin dejar de ver los fallos reales. Ya no se marca un error
  que se apunta en una variable de estado para salir con error al final
  (`FAILED=$((FAILED+1))`, `STATUS=1`, `((errors++))`), un `case` seguido de un
  `exit`/`return` común a todas sus ramas, las ramas que solo traducen un valor
  (`2) echo "CRITICAL";;`), las funciones de log que reenvían sus argumentos
  (`error() { echo "[ERROR] $*"; }`), los mensajes con nivel `DEBUG`/`INFO`/`WARNING` ni el
  manejador de `trap … ERR`. En 866 scripts reales desaparecen 35 avisos, todos falsos.

## [0.2.6] — 2026-12-11

### Corregido
- Bash: los scripts con una variable en el desplazamiento o la longitud de una subcadena
  (`${s:$i:1}`, `${@:$n}`, `${s: -$i}`) ya se analizan enteros; antes se marcaban como «análisis
  parcial» y lo que venía detrás de esa línea no se revisaba. El fallo es de tree-sitter-bash
  (incluida su última versión, 0.25.1): quietfail reescribe esas expresiones a una forma
  equivalente antes de analizarlas.

### Interno
- CI: comprobación de tipos con mypy y cobertura mínima en todos los jobs de tests.

## [0.2.5] — 2026-12-02

### Añadido
- Publicado en PyPI como `quietfail-sh` (el nombre `quietfail` ya estaba ocupado); el comando
  sigue siendo `quietfail`: `pipx install quietfail-sh` o `pip install quietfail-sh`.
- Política de seguridad (`SECURITY.md`) con aviso privado de vulnerabilidades.

### Interno
- Licencia declarada en formato SPDX y CI con Python 3.15.
- El CI mide la cobertura de tests (ramas incluidas) y exige un mínimo; permisos mínimos del token.

## [0.2.4] — 2026-11-30

### Añadido
- Opción `--version`.

## [0.2.3] — 2026-11-30

### Añadido
- Captura de la salida en el README.

### Corregido
- GitHub Actions: los steps sin nombre se identifican por su número.

## 0.2.2 — 2026-11-04

### Corregido
- systemd: `ExecStart=-` (systemd ignora el código de salida), `|| true` dentro de `sh -c '...'`
  y `|| exit 0`.
- GitHub Actions: `|| :` y `|| exit 0`; se señala la línea que silencia el fallo, no la última del
  bloque.
- Un proyecto dentro de una carpeta `build/` o `venv/` se saltaba entero; los ficheros ilegibles
  se avisan en vez de callarse.

## 0.2.1 — 2026-11-04

### Corregido
- bash: los mensajes de error en tuberías (`echo "ERROR: ..." | tee -a log`) y con la redirección
  delante (`echo >&2 "ERROR: ..."`) no se detectaban.

## 0.2.0 — 2026-10-21

### Cambiado
- bash se analiza con tree-sitter en vez de bashlex: bashlex solo leía un tercio de los scripts
  reales (no entiende `[[ ... ]]`, `$(( ))`, muchos heredocs ni `case`) y esos ficheros se daban
  por limpios sin avisar.
- Los ficheros que no se pueden leer enteros se listan por stderr (también con `--quiet`) y se
  analiza lo que sí se pudo leer.

### Añadido
- Análisis de ramas de `case`, grupos `{ ...; }`, subshells (`cmd || { echo ERROR; }`) y
  `echo ... >&2`.

### Corregido
- Las variables, expansiones y opciones (`${failed}`, `--critical`) ya no cuentan como palabra de
  error; el mensaje mostrado no incluye las opciones de `echo`/`printf`.

## 0.1.0 — 2026-08-25

### Añadido
- Primera versión: encuentra scripts bash, unidades systemd, crontabs y workflows de GitHub
  Actions que registran un error pero terminan con éxito. Análisis estático, sin historial de
  ejecuciones ni servicios externos.

[Sin publicar]: https://github.com/jl-segurayuste/quietfail/compare/v0.2.7...HEAD
[0.2.7]: https://github.com/jl-segurayuste/quietfail/releases/tag/v0.2.7
[0.2.6]: https://github.com/jl-segurayuste/quietfail/releases/tag/v0.2.6
[0.2.5]: https://github.com/jl-segurayuste/quietfail/releases/tag/v0.2.5
[0.2.4]: https://github.com/jl-segurayuste/quietfail/releases/tag/v0.2.4
[0.2.3]: https://github.com/jl-segurayuste/quietfail/releases/tag/v0.2.3
