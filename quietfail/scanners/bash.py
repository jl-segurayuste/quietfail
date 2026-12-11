"""Detecta el patrón: una rama registra un error pero no propaga el fallo.

Enfoque deliberadamente estrecho (igual que staleif): en vez de intentar
un análisis de flujo de control completo, solo mira el *bloque inmediato*
que contiene el mensaje de error (el cuerpo del if/elif/else, una rama de
case, el bucle, la función, un grupo `{ ...; }` o subshell, o el nivel
superior del script) y comprueba si ese mismo bloque contiene, después del
mensaje, un `exit`/`return` cuyo código no sea literalmente 0, o que el
fallo quede apuntado en una variable de estado (`FAILED=$((FAILED+1))`,
`STATUS=1`, `((errors++))`) para decidir el código de salida más tarde. No sigue el
fallo a bloques exteriores (salvo un exit posterior a un case) ni evalúa variables — eso da falsos negativos en
casos complejos, pero mantiene el check 100% mecánico y sin falsos
positivos por ambigüedad de flujo.

El análisis usa tree-sitter-bash. Antes era bashlex, que no entiende
construcciones normales de bash (`[[ ... ]]`, `$(( ))`, heredocs con
'EOF', muchos `case`) y solo podía leer un tercio de los scripts reales;
el resto se descartaba sin avisar. tree-sitter se recupera de los errores:
si el script tiene alguno, se analiza lo que se pudo leer y la CLI avisa
de que el análisis fue parcial.
"""

from __future__ import annotations

import re
from pathlib import Path

import tree_sitter_bash
from tree_sitter import Language, Node, Parser

from ..finding import Finding, Unparseable
from ..keywords import DEFAULT_KEYWORDS, LOG_COMMANDS, build_keyword_regex, message_looks_like_error

_PARSER = Parser(Language(tree_sitter_bash.language()))

# tree-sitter-bash (hasta 0.25.1, la última) no entiende una variable con `$` en el desplazamiento
# o la longitud de `${var:desplazamiento:longitud}` (`${s:$i:1}`, `${@:$n}`, `${s: -$i}`) y marca
# el resto del script como erróneo. Ahí bash evalúa aritmética, así que `$i` e `i` son lo mismo:
# se quita el `$` antes de analizar. Lo de `:-`, `:=`, `:+` y `:?` (valores por defecto) no se toca.
_SUBSTRING = re.compile(r"(\$\{(?:[A-Za-z_]\w*(?:\[[^\]{}]*\])?|[@*]):)([^-=+?{}][^{}]*|)\}")
_ARITH_VAR = re.compile(r"\$([A-Za-z_]\w*)")
_NEGATIVE_OFFSET = re.compile(r"^(\s+)(-[^:]*)")


def _normalize(source: str) -> str:
    """Reescribe las expansiones de subcadena que el parser no entiende; no cambia los saltos de línea."""

    def fix(match: re.Match[str]) -> str:
        inner = _ARITH_VAR.sub(r"\1", match.group(2))
        # `${s: -i}` tampoco lo entiende, pero sí `${s: (-i)}`, que en bash es equivalente
        inner = _NEGATIVE_OFFSET.sub(r"\1(\2)", inner)
        return match.group(1) + inner + "}"

    return _SUBSTRING.sub(fix, source)


# Hijos de un bloque que no son sentencias: palabras reservadas, separadores y comentarios
_NOT_STATEMENTS = {"comment"}


def _text(node: Node) -> str:
    return (node.text or b"").decode("utf-8", errors="replace")


def _unquote(text: str) -> str:
    if len(text) >= 2 and text[0] == text[-1] and text[0] in "\"'":
        return text[1:-1]
    return text


def _unwrap(node: Node) -> Node:
    """`echo "ERROR" >&2` es un redirected_statement con el comando dentro."""
    if node.type == "redirected_statement":
        body = node.child_by_field_name("body")
        if body is not None:
            return body
    return node


def _command_words(node: Node) -> list[str]:
    """[nombre, argumentos...] de un `command`; [] si no lo es."""
    if node.type == "pipeline":
        # `echo "ERROR" | tee -a log`: el mensaje es el del primer comando de la tubería
        first = next(iter(node.named_children), None)
        return _command_words(first) if first is not None else []
    extra: list[str] = []
    if node.type == "redirected_statement":
        # `echo >&2 "ERROR: …"`: tree-sitter toma el texto como un destino más de la redirección
        for redirect in node.children_by_field_name("redirect"):
            extra += [_unquote(_text(d)) for d in redirect.children_by_field_name("destination")[1:]]
    node = _unwrap(node)
    if node.type != "command":
        return []
    name = node.child_by_field_name("name")
    if name is None:
        return []
    return [_text(name), *(_unquote(_text(c)) for c in node.children_by_field_name("argument")), *extra]


def _exit_arg(node: Node) -> str | None:
    """Si `node` es un `exit`/`return`, devuelve su argumento (o '' si no tiene)."""
    words = _command_words(node)
    if not words or words[0] not in ("exit", "return"):
        return None
    return words[1] if len(words) > 1 else ""


def _is_protective_exit(arg: str | None) -> bool:
    """True si este exit/return SÍ propaga el fallo (o no podemos estar seguros de que no)."""
    if arg is None:
        return False
    if arg == "":
        # `exit` a secas hereda $? de lo anterior — asumimos que puede ser
        # no-cero (beneficio de la duda, evita falsos positivos).
        return True
    try:
        return int(arg) != 0
    except ValueError:
        # Argumento dinámico ($?, $RESULT...) — no evaluable estáticamente,
        # mismo criterio: asumir que puede propagar el fallo.
        return True


# Variables en las que un script apunta un fallo para salir con error más tarde
_FAILURE_VAR = re.compile(r"fail|error|^errs?(_|$)|status|^rc$|^ret(val|code)?$|exit_?code", re.IGNORECASE)
_ARITH_RECORD = re.compile(r"^\(\(\s*(?:\+\+\s*(\w+)|(\w+)\s*(?:\+\+|\+=|=\s*[1-9]))")
_LET_RECORD = re.compile(r"^(\w+)\s*(?:\+\+|\+=|=\s*[1-9])")
# Niveles de log que no son errores: `log WARNING "Error con X"` es un aviso a propósito
_NON_ERROR_LEVELS = {"DEBUG", "INFO", "NOTICE", "WARN", "WARNING"}
# Argumentos de una función reenviados al mensaje: la función solo da formato (`error() { echo "[ERROR] $*"; }`)
_FORWARDED_ARGS = re.compile(r"\$(?:\{?[*@1-9]\}?)")


def _records_failure(node: Node) -> bool:
    """True si la sentencia apunta un fallo en una variable de estado (`FAILED=$((FAILED+1))`, `STATUS=1`…)."""
    node = _unwrap(node)
    if node.type == "declaration_command":                      # local status=2, declare -i fails+=1
        return any(_records_failure(c) for c in node.named_children if c.type == "variable_assignment")
    if node.type == "variable_assignment":
        name = node.child_by_field_name("name")
        value = node.child_by_field_name("value")
        value_text = _unquote(_text(value)) if value is not None else ""
        return (name is not None and bool(_FAILURE_VAR.search(_text(name)))
                and value_text not in ("", "0", "false"))
    if node.type == "compound_statement" and _text(node).startswith("(("):
        match = _ARITH_RECORD.match(_text(node))
        return match is not None and bool(_FAILURE_VAR.search(match.group(1) or match.group(2)))
    words = _command_words(node)
    if len(words) > 1 and words[0] == "let":
        match = _LET_RECORD.match(words[1])
        return match is not None and bool(_FAILURE_VAR.search(match.group(1)))
    return False


def _trap_handlers(root: Node) -> set[str]:
    """Funciones que solo responden a un error ya ocurrido: `trap 'manejador $LINENO' ERR`.

    Las de EXIT no: suelen hacer trabajo real (reanudar, limpiar) que también puede fallar."""
    handlers: set[str] = set()
    stack = [root]
    while stack:
        node = stack.pop()
        stack.extend(node.named_children)
        words = _command_words(node)
        if len(words) >= 3 and words[0] == "trap" and words[2:] == ["ERR"]:
            handler = words[1].split()
            if handler:
                handlers.add(handler[0])
    return handlers


def _statements(children: list[Node]) -> list[Node]:
    """Sentencias de una secuencia de nodos; `a && b || c` (list) cuenta como varias."""
    out: list[Node] = []
    for child in children:
        if not child.is_named or child.type in _NOT_STATEMENTS:
            continue
        if child.type == "list":
            out.extend(_statements(child.children))
        else:
            out.append(child)
    return out


def _if_branches(node: Node) -> list[list[Node]]:
    """Cuerpos then/elif/else de un if_statement (o elif_clause) como bloques separados."""
    branches: list[list[Node]] = []
    body: list[Node] | None = None
    for child in node.children:
        if child.type == "then":
            body = []
        elif child.type in ("elif_clause", "else_clause", "fi"):
            if body is not None:
                branches.append(_statements(body))
                body = None
            if child.type == "elif_clause":
                branches.extend(_if_branches(child))
            elif child.type == "else_clause":
                branches.append(_statements(child.children[1:]))
        elif body is not None:
            body.append(child)
    if body is not None:                      # elif_clause: su cuerpo llega hasta el final
        branches.append(_statements(body))
    return branches


def _case_branches(node: Node) -> list[list[Node]]:
    """Cuerpo de cada rama de un case: lo que va después del `)` del patrón."""
    branches: list[list[Node]] = []
    for item in node.children:
        if item.type != "case_item":
            continue
        kids = item.children
        start = next((i for i, c in enumerate(kids) if c.type == ")"), None)
        if start is not None:
            branches.append(_statements(kids[start + 1:]))
    return branches


def _nested_blocks(node: Node) -> list[list[Node]]:
    """Bloques anidados dentro de esta sentencia, a inspeccionar recursivamente."""
    node = _unwrap(node)
    if node.type == "if_statement":
        return _if_branches(node)
    if node.type == "case_statement":
        return _case_branches(node)
    if node.type in ("function_definition", "for_statement", "c_style_for_statement", "while_statement"):
        body = node.child_by_field_name("body")
        return _nested_blocks(body) if body is not None else []
    if node.type in ("compound_statement", "subshell", "do_group"):
        return [_statements(node.children)]
    return []


def _function_name(node: Node) -> str | None:
    node = _unwrap(node)
    if node.type != "function_definition":
        return None
    name = node.child_by_field_name("name")
    return _text(name) if name is not None else None


def _handles_failure(statements: list[Node]) -> bool:
    """True si alguna de estas sentencias sale con error o apunta el fallo para hacerlo luego."""
    return any(_is_protective_exit(_exit_arg(s)) or _records_failure(s) for s in statements)


def _is_value_mapping(branch: list[Node]) -> bool:
    """Rama de case que solo imprime una palabra suelta: traduce un valor (`"$CRITICAL") echo "CRITICAL";;`)."""
    if len(branch) != 1:
        return False
    words = _command_words(branch[0])
    return len(words) == 2 and words[0] in ("echo", "printf") and re.fullmatch(r"\w+", words[1]) is not None


def _scan_block(statements: list[Node], source: str, path: str, pattern: re.Pattern[str],
                in_function: bool = False, covered: bool = False,
                skip_functions: frozenset[str] = frozenset()) -> list[Finding]:
    """`in_function`: el bloque es el cuerpo de una función. `covered`: un exit (o un fallo apuntado)
    después del case que contiene este bloque ya propaga el fallo de todas sus ramas."""
    findings: list[Finding] = []
    lines = source.splitlines()

    for idx, stmt in enumerate(statements):
        words = _command_words(stmt)
        if words and words[0] in LOG_COMMANDS:
            args = words[1:]
            while args and args[0].startswith("-"):        # echo -e, printf --, logger -t …
                args = args[1:]
            if args and args[0].upper() in _NON_ERROR_LEVELS:
                args = []
            message = " ".join(args)
            forwards = in_function and _FORWARDED_ARGS.search(_text(stmt)) is not None
            if message_looks_like_error(message, pattern) and not forwards:
                protected = covered or _handles_failure(statements[idx + 1:])
                if not protected:
                    line = stmt.start_point[0] + 1
                    findings.append(
                        Finding(
                            scanner="bash",
                            path=path,
                            line=line,
                            message=(
                                f"registra un mensaje de error ('{message.strip()[:60]}') "
                                "pero este bloque no termina en exit/return con código != 0"
                            ),
                            snippet=lines[line - 1].strip() if line <= len(lines) else "",
                        )
                    )

        # recursión: cualquier bloque anidado dentro de esta sentencia
        name = _function_name(stmt)
        if name is not None and name in skip_functions:
            continue
        is_case = _unwrap(stmt).type == "case_statement"
        case_covered = covered or (is_case and _handles_failure(statements[idx + 1:]))
        for nested in _nested_blocks(stmt):
            if is_case and _is_value_mapping(nested):
                continue
            findings.extend(_scan_block(nested, source, path, pattern, in_function=name is not None,
                                        covered=case_covered if is_case else covered and name is None,
                                        skip_functions=skip_functions))

    return findings


def _first_error(node: Node) -> Node | None:
    if node.type == "ERROR" or node.is_missing:
        return node
    for child in node.children:
        if child.has_error:
            found = _first_error(child)
            if found is not None:
                return found
    return None


def scan_file(path: Path, keywords: tuple[str, ...] = DEFAULT_KEYWORDS) -> list[Finding]:
    source = path.read_text(errors="replace")
    pattern = build_keyword_regex(keywords)
    tree = _PARSER.parse(_normalize(source).encode("utf-8"))
    findings = _scan_block(_statements(tree.root_node.children), source, str(path), pattern,
                           skip_functions=frozenset(_trap_handlers(tree.root_node)))
    if tree.root_node.has_error:
        error = _first_error(tree.root_node)
        line = error.start_point[0] + 1 if error is not None else 0
        raise Unparseable(f"análisis parcial: sintaxis de bash no válida cerca de la línea {line}",
                          findings=findings)
    return findings


def looks_like_shell_script(path: Path) -> bool:
    if path.suffix in (".sh", ".bash"):
        return True
    if path.suffix:
        return False
    try:
        with path.open("rb") as f:
            first_line = f.readline(200)
    except OSError:
        return False
    return first_line.startswith(b"#!") and (b"sh" in first_line)
