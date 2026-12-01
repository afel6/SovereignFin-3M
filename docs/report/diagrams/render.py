"""Render every report diagram into out/ as PNG and SVG.

Run from the repository root:

    uv run --no-sync python docs/report/diagrams/render.py

PlantUML sources (src/*.puml) need Java 17+ and the PlantUML jar of the official v1.2026.10
release in ~/.cache/swe307-tools/ (its SHA-256 is checked). The architecture, fishbone and data
flow diagrams are matplotlib scripts (src/architecture.py, src/fishbone.py, src/dfd.py).
"""

import hashlib
import importlib
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
SRC = HERE / "src"
OUT = HERE / "out"
PLANTUML_VERSION = "1.2026.10"
JAR_NAME = f"plantuml-{PLANTUML_VERSION}.jar"
JAR = Path.home() / ".cache" / "swe307-tools" / JAR_NAME
JAR_SHA256 = "e9bc9e6b2eb715e8c0c929f3dcb5fc1923be13f37599b09c293c66d354e88686"
JAR_SHOWN = f"~/.cache/swe307-tools/{JAR_NAME}"
FORMATS = ("png", "svg")
# PlantUML cuts images wider or taller than this many pixels; the default is 4096.
IMAGE_LIMIT_PX = 16384
PLANTUML_TIMEOUT_S = 600
MATPLOTLIB_SCRIPTS = ("architecture", "fishbone", "dfd")
READ_CHUNK_BYTES = 1 << 20


class RenderError(Exception):
    """An expected failure, worded as the one line the command prints."""


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as file:
        for chunk in iter(lambda: file.read(READ_CHUNK_BYTES), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _java() -> str:
    java = shutil.which("java")
    if java is None:
        raise RenderError("render: Java not found: install Java 17 or newer and put it on PATH.")
    if not JAR.is_file():
        raise RenderError(
            f"render: PlantUML jar not found at {JAR_SHOWN}: download {JAR_NAME} from the "
            f"plantuml/plantuml v{PLANTUML_VERSION} GitHub release into that folder."
        )
    if _sha256(JAR) != JAR_SHA256:
        raise RenderError(
            f"render: {JAR_SHOWN} does not match the v{PLANTUML_VERSION} release: "
            "download it again."
        )
    return java


def _first_error(output: str) -> str:
    for line in output.splitlines():
        if line.strip().lower().startswith("error"):
            head, marker, path = line.strip().partition(" in file: ")
            return f"{head}{marker}{Path(path).name}" if marker else line.strip()
    return "see the PlantUML output by running the jar on the source alone"


def render_plantuml(sources: list[Path]) -> None:
    """Render the PlantUML sources in one Java run per output format."""
    java = _java()
    for fmt in FORMATS:
        command = [
            java,
            f"-DPLANTUML_LIMIT_SIZE={IMAGE_LIMIT_PX}",
            "-jar",
            str(JAR),
            f"-t{fmt}",
            "-charset",
            "UTF-8",
            "-o",
            str(OUT),
            *(str(source) for source in sources),
        ]
        try:
            done = subprocess.run(
                command, capture_output=True, text=True, timeout=PLANTUML_TIMEOUT_S, check=False
            )
        except subprocess.TimeoutExpired as exc:
            raise RenderError("render: PlantUML did not finish in time.") from exc
        if done.returncode != 0:
            detail = _first_error(done.stdout + "\n" + done.stderr)
            raise RenderError(f"render: PlantUML failed ({fmt}): {detail}")


def render_matplotlib(names: tuple[str, ...]) -> None:
    """Run each matplotlib script's draw(out_dir); the scripts import their helpers from src/."""
    sys.dont_write_bytecode = True  # no __pycache__ beside the diagram sources
    sys.path.insert(0, str(SRC))
    try:
        for name in names:
            importlib.import_module(name).draw(OUT)
    finally:
        sys.path.remove(str(SRC))


def main() -> int:
    sources = sorted(SRC.glob("*.puml"))
    try:
        OUT.mkdir(parents=True, exist_ok=True)
        render_plantuml(sources)
        render_matplotlib(MATPLOTLIB_SCRIPTS)
    except RenderError as exc:
        print(exc)
        return 1
    except OSError as exc:
        print(f"render: cannot write the diagrams ({type(exc).__name__}).")
        return 1
    written = sum(1 for fmt in FORMATS for _ in OUT.glob(f"*.{fmt}"))
    print(f"render: {written} files in docs/report/diagrams/out")
    return 0


if __name__ == "__main__":
    sys.exit(main())
