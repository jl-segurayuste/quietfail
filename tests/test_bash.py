from pathlib import Path

import pytest

from quietfail.scanners.bash import scan_file

FIXTURES = Path(__file__).parent / "fixtures"


def test_flags_error_without_exit():
    findings = scan_file(FIXTURES / "bad_backup.sh", keywords=("ERROR",))
    assert len(findings) == 1
    assert findings[0].line == 7
    assert "ERROR" in findings[0].snippet


def test_does_not_flag_when_exit_follows():
    findings = scan_file(FIXTURES / "good_backup.sh", keywords=("ERROR",))
    assert findings == []


def test_flags_inside_function_body():
    findings = scan_file(FIXTURES / "nested_function.sh", keywords=("CRITICAL",))
    assert len(findings) == 1
    assert "CRITICAL" in findings[0].snippet


def test_does_not_flag_dynamic_exit_code():
    findings = scan_file(FIXTURES / "dynamic_exit.sh", keywords=("ERROR",))
    assert findings == []


def test_no_keyword_match_means_no_finding():
    findings = scan_file(FIXTURES / "bad_backup.sh", keywords=("SOMETHING_ELSE",))
    assert findings == []


def test_syntax_error_se_informa_en_vez_de_pasar_por_limpio(tmp_path):
    import pytest

    from quietfail.finding import Unparseable
    broken = tmp_path / "broken.sh"
    broken.write_text("if [ 1 -eq 1 then echo oops\n")
    with pytest.raises(Unparseable, match="parcial"):
        scan_file(broken)


def test_error_de_sintaxis_no_impide_analizar_el_resto(tmp_path):
    """tree-sitter se recupera: lo que se pudo leer se analiza y llega en la excepción."""
    import pytest

    from quietfail.finding import Unparseable
    script = tmp_path / "mixto.sh"
    script.write_text('#!/bin/bash\nif true; then\n  echo "ERROR: algo"\nfi\nfoo() { ( ; }\n')
    with pytest.raises(Unparseable) as e:
        scan_file(script, keywords=("ERROR",))
    assert [f.line for f in e.value.findings] == [3]


@pytest.mark.parametrize("script", [
    # construcciones que bashlex no sabía leer (2 de cada 3 scripts reales se descartaban)
    'if [[ -f /etc/x && $EUID -ne 0 ]]; then\n  echo "ERROR: falta x"\nfi\n',
    'n=$(( $# + 1 ))\nif [ "$n" -gt 2 ]; then\n  echo "ERROR: $(( n * 2 ))"\nfi\n',
    "cat <<'EOF' > /tmp/x\nhola\nEOF\nif true; then\n  echo \"ERROR: x\"\nfi\n",
    'time du -sh /var/log\nif true; then\n  echo "ERROR: y" >&2\nfi\n',
])
def test_construcciones_de_bash_reales(tmp_path, script):
    path = tmp_path / "real.sh"
    path.write_text("#!/bin/bash\n" + script)
    findings = scan_file(path, keywords=("ERROR",))
    assert len(findings) == 1 and "ERROR" in findings[0].snippet


def test_case_y_grupos_con_llaves(tmp_path):
    path = tmp_path / "opciones.sh"
    path.write_text(
        "#!/bin/bash\n"
        'case "$1" in\n'
        '  start) run ;;\n'
        '  *) echo "ERROR: opción desconocida" ;;\n'          # sin exit: fallo silencioso
        'esac\n'
        'cmd || { echo "ERROR: cmd falló"; exit 1; }\n'        # con exit: bien
        'cmd2 || { echo "FAIL: cmd2"; }\n'                     # sin exit
    )
    findings = scan_file(path)
    assert sorted(f.line for f in findings) == [4, 7]


def test_variables_y_opciones_no_son_el_mensaje(tmp_path):
    """Falsos positivos reales: `${failed}` contaba como FAILED y `--critical` como CRITICAL."""
    path = tmp_path / "informe.sh"
    path.write_text(
        "#!/bin/bash\n"
        'echo "  SSH fallidos (24h): ${failed:-?}"\n'
        'echo "Usage: $0 -w|--warning <warn> -c|--critical <crit>"\n'
        'echo "estado: $(systemctl is-failed x)"\n'
        'echo "ERROR de verdad: $failed"\n'
    )
    assert [f.line for f in scan_file(path)] == [5]


@pytest.mark.parametrize("line", [
    'echo "ERROR: falló la copia" | tee -a "$LOG"',
    'echo >&2 "ERROR: redirección delante"',
    'printf "ERROR: %s\\n" "$f" 2>&1 | logger -t backup',
])
def test_flags_pipeline_and_leading_redirect(tmp_path, line):
    script = tmp_path / "s.sh"
    script.write_text(f"#!/bin/bash\ncp a b\n{line}\n")
    assert len(scan_file(script)) == 1


def test_pipeline_followed_by_exit_is_fine(tmp_path):
    script = tmp_path / "s.sh"
    script.write_text('#!/bin/bash\necho "ERROR: x" | tee -a log\nexit 1\n')
    assert scan_file(script) == []


@pytest.mark.parametrize("expansion", [
    '"${s:$i:1}"', '"${s:$i:$n}"', '"${a[@]:$i:2}"', '"${@:$i}"', '"${s: -$i}"', '"${s: -$i:2}"',
])
def test_subcadena_con_variable_no_rompe_el_analisis(tmp_path, expansion):
    """tree-sitter-bash no entiende `$var` en el desplazamiento de `${var:…}`; antes daba «análisis parcial»."""
    path = tmp_path / "spinner.sh"
    path.write_text(f'#!/bin/bash\necho {expansion}\nif true; then\n  echo "ERROR: z"\nfi\n')
    findings = scan_file(path, keywords=("ERROR",))
    assert [f.line for f in findings] == [4]


@pytest.mark.parametrize("expansion", ['"${x:-$y}"', '"${x:=$y}"', '"${x:+$y}"', '"${x:?$y}"'])
def test_valores_por_defecto_se_quedan_igual(expansion):
    from quietfail.scanners.bash import _normalize
    assert _normalize(f"echo {expansion}") == f"echo {expansion}"


@pytest.mark.parametrize(
    "record",
    ["FAILED=$((FAILED + 1))", "STATUS=1", "((errors++))", "let err+=1", "local rc=2", "failed=true",
     "error_count=$((error_count + 1))"],
)
def test_fallo_apuntado_en_una_variable_no_es_silencioso(tmp_path, record):
    """Apuntar el fallo para salir con error al final (`FAILED=$((FAILED+1))`) no lo silencia."""
    path = tmp_path / "copia.sh"
    path.write_text(f'#!/bin/bash\nf() {{\n  if ! cp a b; then\n    echo "ERROR copiando"\n    {record}\n  fi\n}}\n')
    assert scan_file(path) == []


@pytest.mark.parametrize("record", ["STATUS=0", "failed=false", "total=$((total + 1))", "((count++))"])
def test_variable_que_no_apunta_un_fallo_no_cuenta(tmp_path, record):
    path = tmp_path / "copia.sh"
    path.write_text(f'#!/bin/bash\nif ! cp a b; then\n  echo "ERROR copiando"\n  {record}\nfi\n')
    assert [f.line for f in scan_file(path)] == [3]


def test_niveles_de_log_que_no_son_error(tmp_path):
    path = tmp_path / "log.sh"
    path.write_text(
        "#!/bin/bash\n"
        'cmd || log WARNING "Error con el fichero"\n'          # aviso a propósito
        'cmd || log DEBUG "curl error: $(<err.log)"\n'
        'cmd || log ERROR "fallo de verdad"\n'                 # este sí
    )
    assert [f.line for f in scan_file(path)] == [4]


def test_funcion_de_log_que_reenvia_sus_argumentos(tmp_path):
    """`error() { echo "[ERROR] $*"; }` solo da formato: decide quien la llama."""
    path = tmp_path / "log.sh"
    path.write_text(
        "#!/bin/bash\n"
        'error() { echo -e "[ERROR] $*" >&2; }\n'
        'fatal() { echo "FATAL: no se encontró $1"; }\n'
        'comprobar() { echo "ERROR: falta la configuración"; }\n'   # mensaje propio: sí cuenta
        'echo "ERROR: $*"\n'                                         # fuera de una función: sí cuenta
    )
    assert [f.line for f in scan_file(path)] == [4, 5]


def test_manejador_de_trap_err_no_se_marca_pero_el_de_exit_si(tmp_path):
    path = tmp_path / "trap.sh"
    path.write_text(
        "#!/bin/bash\n"
        "trap 'en_error $LINENO' ERR\n"
        "trap reanudar EXIT\n"
        'en_error() { echo "ERROR en la línea $1 ($(date))" >> log; }\n'
        'reanudar() { virsh resume vm || echo "ERROR reanudando vm"; }\n'
    )
    assert [f.line for f in scan_file(path)] == [5]


def test_case_seguido_de_exit_y_tablas_de_valores(tmp_path):
    path = tmp_path / "nagios.sh"
    path.write_text(
        "#!/bin/bash\n"
        "formatear() {\n"
        '  case "$1" in\n'
        '    0) echo "OK: $2" ;;\n'
        '    2) echo "CRITICAL: $2" ;;\n'                      # el exit de después lo propaga
        "  esac\n"
        '  exit "$1"\n'
        "}\n"
        "a_texto() {\n"
        '  case "$1" in\n'
        '    0) echo "OK" ;;\n'
        '    2) echo "CRITICAL" ;;\n'                          # traduce un valor, no informa de un fallo
        "  esac\n"
        "}\n"
        'case "$x" in\n'
        '  *) echo "ERROR: opción desconocida" ;;\n'           # sin exit después: sí cuenta
        "esac\n"
    )
    assert [f.line for f in scan_file(path)] == [16]
