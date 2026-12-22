"""Set up this dashboard's private environment and start it in a browser."""

from pathlib import Path
import os
import subprocess
import sys
import venv


PROJECT = Path(__file__).resolve().parent


def main():
    if sys.version_info < (3, 11):
        raise OSError("Для дашборда нужен Python 3.11 или новее.")
    requirements = PROJECT / "requirements.txt"
    for path in (requirements, PROJECT / "app.py", PROJECT / "data" / "school_data.zip"):
        if not path.is_file():
            missing = path.relative_to(PROJECT)
            raise FileNotFoundError(
                f"Рядом со start.py не найден {missing}. "
                "Распакуйте весь архив и запустите start.py из полученной папки."
            )

    environment = PROJECT / ".venv"
    python = environment / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    if not python.is_file():
        print("Создаю локальное окружение Python…", flush=True)
        venv.EnvBuilder(with_pip=True).create(environment)

    installed = environment / ".dashboard-requirements.txt"
    required_text = requirements.read_bytes()
    if not installed.is_file() or installed.read_bytes() != required_text:
        print("Устанавливаю зависимости для дашборда…", flush=True)
        subprocess.run(
            [str(python), "-m", "pip", "install", "-r", str(requirements)],
            cwd=PROJECT,
            check=True,
        )
        installed.write_bytes(required_text)

    print("Запускаю дашборд. Для остановки нажмите Ctrl+C.", flush=True)
    subprocess.run(
        [str(python), "-m", "shiny", "run", "--launch-browser", str(PROJECT / "app.py")],
        cwd=PROJECT,
        check=True,
    )


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        pass
    except (OSError, subprocess.SubprocessError) as error:
        print(f"Не удалось запустить дашборд. {error}", file=sys.stderr, flush=True)
        if os.name == "nt" and sys.stdin.isatty():
            try:
                input("Нажмите Enter, чтобы закрыть окно.")
            except (EOFError, KeyboardInterrupt):
                pass
        sys.exit(1)
