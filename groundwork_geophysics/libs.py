"""Optional libraries (such as segyio for SEG-Y): never bundled with the plugin, installed on
the user's request with pip into a folder of the QGIS profile, one folder per Python version,
and put on sys.path when the plugin starts."""
# How pip is run (tried on Windows with QGIS 4.2.3, Python 3.12, segyio 1.9.15, 0.3 MB wheel):
# - (a) a separate process `<exec_prefix>/python.exe -m pip install --target ...` with the
#   inherited environment works: installed in 2-3 s, and `import segyio` works afterwards in
#   the same process once the folder is on sys.path and importlib.invalidate_caches() ran.
#   Inside QGIS sys.executable is QGIS itself, not Python, hence exec_prefix on Windows.
#   The QGIS environment puts QGIS's bin folder (OpenSSL DLLs) and SSL_CERT_FILE in place,
#   which pip needs for https; a bare python.exe started from a plain shell without them
#   has been seen failing with "ssl module in Python is not available".
# - (b) in-process `pip._internal.cli.main.main(args)` also installs, but pip warns that
#   importing the package in the same process after the install is deprecated (and will
#   be enforced), and pip's internals are not an API. So (a) is used.
import importlib
import importlib.metadata
import importlib.util
import os
import subprocess  # nosec B404
import sys
from pathlib import Path

# arguments after `python -m pip`; {dir} and {name} are filled in by _pip_args ({name} with
# the tested range of versions, ``VERSIONS``).
# --no-deps: segyio needs NumPy, and QGIS's own NumPy must not get a second copy beside it
PIP_ARGS = ["install", "--target", "{dir}", "--only-binary=:all:", "--no-deps", "--upgrade", "{name}"]
#: the versions of each library the plugin was tested with (pip's requirement syntax)
VERSIONS = {"segyio": ">=1.9,<2"}
#: said when there is no Python to run pip with (QGIS's own was not found)
NO_PYTHON_TEXT = ("{name} cannot be installed from here: QGIS's own Python was not found. "
                  "Install {name} for the Python that QGIS uses (for example with your "
                  "system's package manager), then restart QGIS.")

#: where a library's files can be downloaded by hand, for a computer without internet
FILES_URL = "https://pypi.org/project/{name}/#files"
#: stands for the downloaded file's path in ``offline_command``
DOWNLOADED = "<path to the downloaded file>"

#: seconds pip may take before the install counts as failed
PIP_TIMEOUT = 300

# what each library is for, in the text the user sees when it is missing
_PURPOSE = {"segyio": "Reading SEG-Y"}


class MissingLibrary(ValueError):
    """An optional library a reader needs is not installed; the text says which one."""

    def __init__(self, name: str):
        self.name = name
        purpose = _PURPOSE.get(name, "This")
        super().__init__(f"{purpose} needs the free library {name}, which is not installed.")


def _profile_dir() -> Path:
    from qgis.core import QgsApplication
    return Path(QgsApplication.qgisSettingsDirPath())


def libs_dir() -> Path:
    """The folder optional libraries are installed into, separate per Python version
    (compiled libraries only work with the Python they were built for)."""
    v = f"py{sys.version_info.major}{sys.version_info.minor}"
    return _profile_dir() / "python" / "groundwork_libs" / v


def ensure_on_path() -> None:
    """Put the libraries folder on sys.path (once), when it exists."""
    folder = libs_dir()
    if folder.is_dir() and str(folder) not in sys.path:
        sys.path.append(str(folder))
        importlib.invalidate_caches()


def available(name: str) -> bool:
    """True when the library can be imported."""
    ensure_on_path()
    try:
        return importlib.util.find_spec(name) is not None
    except (ImportError, ValueError):
        return False


def version(name: str) -> str:
    """The installed version of the library, "" when unknown."""
    ensure_on_path()
    try:
        return importlib.metadata.version(name)
    except importlib.metadata.PackageNotFoundError:
        return ""


def _on_windows() -> bool:
    return os.name == "nt"


def _is_python(path) -> bool:
    p = Path(path)
    return p.name.lower().startswith("python") and p.is_file()


def _python() -> str | None:
    """QGIS's own Python program, or None when none is found. Inside QGIS ``sys.executable``
    can be the QGIS program itself (always on Windows, and in some macOS and Linux builds),
    so it is used only when it is a Python; else the Python in ``sys.exec_prefix``."""
    prefix = Path(sys.exec_prefix)
    v = f"{sys.version_info.major}.{sys.version_info.minor}"
    if _on_windows():
        candidates = [prefix / "python.exe", sys.executable]
    else:
        candidates = [sys.executable, prefix / "bin" / f"python{v}", prefix / "bin" / "python3"]
    for c in candidates:
        if c and _is_python(c):
            return str(c)
    return None


def _python_args() -> list:
    """The Python program and the options before ``-m pip``: ``-P`` (Python 3.11 and newer)
    keeps the working directory off ``sys.path``, so a ``pip`` folder there never runs."""
    return [_python() or "python", *(["-P"] if sys.version_info >= (3, 11) else [])]


def _pip_args(name: str) -> list:
    return [a.format(dir=libs_dir(), name=name + VERSIONS.get(name, "")) for a in PIP_ARGS]


def _run(args: list, timeout: float | None = None) -> tuple:
    """Run `python -m pip <args>` in the libraries folder (never in QGIS's working
    directory), with QGIS's environment (pip needs it for https); returns (exit code, pip's
    output). A pip that has not finished after ``timeout`` seconds (default ``PIP_TIMEOUT``)
    is stopped and counts as failed."""
    flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0  # no console window popping up
    timeout = PIP_TIMEOUT if timeout is None else timeout
    try:
        done = subprocess.run([*_python_args(), "-m", "pip", *args], capture_output=True,  # nosec B603
                              text=True, creationflags=flags, timeout=timeout,
                              cwd=str(libs_dir()))
    except subprocess.TimeoutExpired:
        return 1, f"pip did not finish within {round(timeout)} seconds."
    except OSError as exc:
        return 1, str(exc)
    return done.returncode, (done.stdout or "") + (done.stderr or "")


def _quoted(a: str) -> str:
    return f'"{a}"' if any(c in a for c in ' <>|&') else a


def _command(args: list) -> str:
    return " ".join(_quoted(str(a)) for a in [*_python_args(), "-m", "pip", *args])


def manual_command(name: str) -> str:
    """The command line that installs the library by hand, shown when installing fails."""
    return _command(_pip_args(name))


def offline_command(name: str) -> str:
    """The command line that installs the library from a file downloaded on another computer
    (``DOWNLOADED`` stands for its path), shown when installing fails."""
    return _command([*_pip_args(name)[:-1], DOWNLOADED])


def failure_message(name: str, output: str) -> str:
    """What the user reads when installing failed: pip's ``output``, then how to install by
    hand with internet and without it."""
    return (f"Installing {name} failed:\n{output.strip()}\n\n"
            f"With internet, you can also install it by hand with:\n{manual_command(name)}\n\n"
            f"Without internet: download the {name} file for your system from "
            f"{FILES_URL.format(name=name)} on another computer, then run:\n"
            f"{offline_command(name)}\n\nThen restart QGIS.")


def _installed_version(folder: Path, name: str) -> str:
    """The version of ``name`` installed in ``folder`` (read from its files, without
    touching ``sys.path``), "" when unknown."""
    for dist in importlib.metadata.distributions(path=[str(folder)]):
        if (dist.metadata["Name"] or "").lower() == name.lower():
            return dist.version or ""
    return ""


def install(name: str, run=None, put_on_path: bool = True) -> tuple:
    """Install the library into libs_dir() and, with ``put_on_path``, make it importable
    right away (a worker thread passes False and calls ``ensure_on_path`` on the main
    thread afterwards: ``sys.path`` is changed on the main thread only).
    Returns (ok, message). `run` replaces the pip runner (tests)."""
    if run is None:
        if _python() is None:
            return False, NO_PYTHON_TEXT.format(name=name)
        run = _run
    folder = libs_dir()
    try:
        folder.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        return False, f"Could not create {folder}: {exc}"
    code, output = run(_pip_args(name))
    if code != 0:
        return False, failure_message(name, output)
    if put_on_path:
        ensure_on_path()
        importlib.invalidate_caches()
    found = _installed_version(folder, name)
    return True, f"{name} {found} is installed." if found else f"{name} is installed."
