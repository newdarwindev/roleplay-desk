"""One disposable Python session, invoked only inside the example sandbox."""

import ast
import sys
import traceback
from pathlib import Path


def run(path):
    source = path.read_text(encoding="utf-8")
    name = str(path)
    tree = ast.parse(source, name)
    # Compile the whole module once. Preserve __future__ imports, source locations,
    # __main__ guards and print calls. Display the final expression exactly once.
    if tree.body and isinstance(tree.body[-1], ast.Expr):
        last = tree.body[-1]
        display = ast.Call(ast.Name("__desk_display", ast.Load()), [last.value], [])
        last.value = ast.copy_location(display, last.value)
        ast.fix_missing_locations(tree)
    scope = {
        "__name__": "__main__",
        "__file__": name,
        "__desk_display": sys.displayhook,
    }
    sys.argv = [name]
    exec(compile(tree, name, "exec"), scope)  # noqa: S102 - isolated snippet interpreter
    # Definitions and assignments need no invented arguments or test inputs.
    if tree.body:
        last = tree.body[-1]
        if isinstance(last, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            print(
                f"\nDefined {last.name}. Add a call with sample inputs to see a result."
            )
        elif isinstance(last, (ast.Assign, ast.AnnAssign, ast.AugAssign)):
            target = last.targets[-1] if isinstance(last, ast.Assign) else last.target
            if isinstance(target, ast.Name) and target.id in scope:
                print(target.id, "=", repr(scope[target.id]))


if __name__ == "__main__":
    try:
        run(Path(sys.argv[1]))
    except Exception as error:  # noqa: BLE001 - print user frames only, then exit with failure
        tb = error.__traceback__
        while tb and tb.tb_frame.f_code.co_filename == __file__:
            tb = tb.tb_next
        traceback.print_exception(type(error), error, tb)
        raise SystemExit(1) from None
