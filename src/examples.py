"""Only a deliberate button press in the local Strix display can invoke this runner."""

import subprocess
import sys
import sysconfig
import tempfile
import threading
import time
from pathlib import Path

if __package__:
    from . import workspace
elif __name__ != "__main__":
    import workspace

ALIASES = {
    "py": "python",
    "python3": "python",
    "javascript": "js",
    "shell": "bash",
    "sh": "bash",
    "c++": "cpp",
}
RUNNERS = {
    "python": ["python3", "-I", "-B", "-u", "/work/harness.py", "/work/snippet.py"],
    "js": ["node", "/work/main"],
    "bash": ["bash", "--noprofile", "--norc", "/work/main"],
    "sql": ["sqlite3", ":memory:", ".read /work/main"],
    "c": ["sh", "-c", "gcc -x c /work/main -o /tmp/demo -lm && /tmp/demo"],
    "cpp": ["sh", "-c", "g++ -std=c++20 -x c++ /work/main -o /tmp/demo && /tmp/demo"],
}


def sandbox(language, path):
    language = ALIASES.get(language, language)
    run = RUNNERS[language]
    extra = []
    entry = "/work/main"
    if language == "python":
        entry = "/work/snippet.py"
        library = Path("/usr/lib") / sysconfig.get_config_var("MULTIARCH")
        # Debian's /etc/alternatives symlinks are outside our read-only /usr.
        # Resolve the numerical runtime directories without mounting /etc.
        numerical = sorted(
            {
                str(path.resolve().parent)
                for path in (
                    library / "libblas.so.3",
                    library / "liblapack.so.3",
                    library / "libopenblas.so.0",
                )
                if path.exists() and Path("/usr") in path.resolve().parents
            }
        )
        if numerical:
            extra += ["--setenv", "LD_LIBRARY_PATH", ":".join(numerical)]
        for key in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
            extra += ["--setenv", key, "1"]
        extra += [
            "--ro-bind",
            str(Path(__file__).resolve().with_name("python_snippet.py")),
            "/work/harness.py",
        ]
    return [
        "/usr/bin/timeout",
        "--kill-after=2",
        "30",
        "/usr/bin/prlimit",
        "--cpu=20",
        "--fsize=8388608",
        "--nofile=128",
        "--core=0",
        "--as=4294967296",
        "--",
        "/usr/bin/bwrap",
        "--unshare-all",
        "--die-with-parent",
        "--new-session",
        "--clearenv",
        "--setenv",
        "PATH",
        "/usr/bin:/bin",
        "--setenv",
        "HOME",
        "/tmp",
        "--setenv",
        "LANG",
        "C.UTF-8",
        "--ro-bind",
        "/usr",
        "/usr",
        "--symlink",
        "usr/bin",
        "/bin",
        "--symlink",
        "usr/lib",
        "/lib",
        "--symlink",
        "usr/lib64",
        "/lib64",
        "--proc",
        "/proc",
        "--dev",
        "/dev",
        "--size",
        "33554432",
        "--tmpfs",
        "/tmp",
        "--dir",
        "/work",
        "--ro-bind",
        str(path),
        entry,
        *extra,
        "--chdir",
        "/work",
        "--",
        *run,
    ]


def clipboard(code):
    subprocess.run(
        ["xclip", "-selection", "clipboard", "-i"],
        input=code,
        text=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        timeout=3,
        check=True,
    )
    return "Copied"


def launch(language, code, desktop):
    language = ALIASES.get(language, language)
    if language not in RUNNERS or not code.strip() or len(code) > 8000:
        return "Unsupported"
    folder = tempfile.TemporaryDirectory(prefix="desk-example-")
    source = Path(folder.name) / "snippet"
    source.write_text(code)
    command = [
        "kitty",
        "--config",
        "NONE",
        "--class",
        "RoleplayExample",
        "--title",
        "Roleplay Desk · " + language,
        "-o",
        "font_size=13",
        "-o",
        "hide_window_decorations=yes",
        "-o",
        "window_padding_width=10",
        "-o",
        "allow_remote_control=no",
        "-o",
        "background=#08141e",
        "-o",
        "foreground=#dae9ed",
        sys.executable,
        "-I",
        str(Path(__file__).resolve()),
        language,
        str(source),
    ]
    proc = subprocess.Popen(
        command,
        start_new_session=True,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )

    def cleanup():
        proc.wait()
        folder.cleanup()

    threading.Thread(target=cleanup, daemon=True).start()
    for _ in range(40):
        if proc.poll() is not None:
            return "Launch failed"
        for row in workspace.read("wmctrl", "-lpx").splitlines():
            fields = row.split()
            if (
                len(fields) > 3
                and fields[2] == str(proc.pid)
                and "RoleplayExample" in fields[3]
            ):
                workspace.move(fields[0], desktop, focus=True, terminal=True)
                return "Opened"
        time.sleep(0.08)
    return "Check terminal"


def execute(language, path):
    print(f"Roleplay Desk   /   {language}   /   isolated · 30 s limit\n", flush=True)
    if language == "python":
        for n, line in enumerate(path.read_text().splitlines(), start=1):
            clean = "".join(c for c in line if c.isprintable() or c == "\t")
            print(f"\033[38;5;109m{n:>3} │\033[0m {clean}")
        print("\n\033[1;38;5;116mResult\033[0m", flush=True)
    total = 0
    started = time.monotonic()
    with subprocess.Popen(
        sandbox(language, path),
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
    ) as proc:
        for line in iter(lambda: proc.stdout.readline(4096), b""):
            total += len(line)
            if total > 64000:
                print("\nOutput limit reached")
                proc.terminate()
                break
            # Terminal control characters in snippets must not change the user's
            # clipboard, terminal settings, window title, or other UI.
            print(
                "".join(
                    c
                    for c in line.decode("utf-8", "replace")
                    if c.isprintable() or c in "\n\t"
                ),
                end="",
                flush=True,
            )
        status = proc.wait()
        label = {0: "Complete", 124: "Time limit reached"}.get(status, f"Exit {status}")
        color = 115 if not status else 216
        print(
            f"\n\033[38;5;{color}m{label}  ·  {time.monotonic() - started:.2f} s\033[0m"
        )
        return status


if __name__ == "__main__":
    status = execute(sys.argv[1], Path(sys.argv[2]))
    # Keep only the result visible. Kitty --hold would open a host shell here.
    if sys.stdin.isatty():
        print("\n\033[38;5;109mPress Return to close this example.\033[0m", flush=True)
        sys.stdin.readline()
    raise SystemExit(status)
