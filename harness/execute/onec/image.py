"""Локальная сборка учебной 1С. Тег назначается только после проверки сборки."""

import argparse
import os
import re
import shutil
import subprocess
import tarfile
from pathlib import Path
from tempfile import TemporaryDirectory

from harness import PRISM
from harness.bank.conditions import load_conditions
from harness.execute.onec import runner


def target(release=None, version=None):
    if version:
        if release or not re.fullmatch(r"8\.\d+\.\d+\.\d+", version):
            raise ValueError("Укажите либо RELEASE, либо VERSION с полным номером сборки 1С")
        return version, f"prism-onec:{version}"
    platform = load_conditions(release).environment.platform
    if not platform.build or not platform.image.endswith(":" + platform.build):
        raise ValueError("Профиль должен задавать полную сборку 1С и соответствующий тег образа")
    return platform.build, platform.image


def distribution(root, version, explicit=None):
    if explicit:
        path = Path(explicit).expanduser().resolve(strict=True)
        if not path.is_file() or not path.name.endswith((".run", ".tar.gz")):
            raise ValueError("DIST должен указывать на файл .run или .tar.gz")
        return path
    for directory in (root / "1ce-training" / version, root / "1ce-training", root):
        files = sorted(
            p for p in directory.glob("*") if p.is_file() and p.name.endswith((".run", ".tar.gz"))
        )
        if len(files) > 1:
            raise ValueError(
                f"В {directory} несколько установщиков. Укажите DIST или каталог версии"
            )
        if files:
            return files[0]
    return None


def prepare(source, dest):
    if source.suffix == ".run":
        shutil.copyfile(source, dest)
    else:
        # Из архива читаем только содержимое файла. Пути, ссылки и права игнорируем.
        found = False
        with tarfile.open(source, "r|gz") as archive:
            for member in archive:
                if not member.isfile() or not member.name.endswith(".run"):
                    continue
                if found:
                    raise ValueError("В архиве несколько .run. Укажите нужный файл через DIST")
                found = True
                with archive.extractfile(member) as src, dest.open("xb") as out:
                    shutil.copyfileobj(src, out)
        if not found:
            raise ValueError("В архиве нет установщика .run")
    if not dest.stat().st_size:
        raise ValueError("Пустой установщик 1С")


def existing(tag):
    # Ошибка демона не означает, что тег свободен.
    result = subprocess.run(
        ["docker", "image", "ls", "--no-trunc", "--format", "{{.ID}}", tag],
        check=True,
        capture_output=True,
        text=True,
        timeout=15,
    )
    return result.stdout.strip()


def verify(identity, version):
    if not re.fullmatch(r"sha256:[0-9a-f]{64}", identity):
        raise ValueError("Не удалось определить ID образа Docker")
    actual = runner._platform_build(identity)
    if actual != version:
        raise ValueError(f"Ожидалась 1С {version}, обнаружена {actual}. Тег не изменён")


def build(version, tag, dist=None, optional=False):
    import os

    root = PRISM / "tools"
    staging = root / "1ce-training"
    staging.mkdir(parents=True, exist_ok=True)
    with (staging / ".build.lock").open("a") as lock:
        if os.name == "posix":
            import fcntl

            fcntl.flock(lock, fcntl.LOCK_EX)
        identity = existing(tag)
        if identity:
            verify(identity, version)
            print(f"{tag} уже проверен, пересборка пропущена · {identity}")
            return
        source = distribution(root, version, dist)
        if not source:
            hint = f"Поместите .run или .tar.gz в {staging / version} или задайте DIST. См. make onec-guide"
            if optional:
                print(hint)
                return
            raise ValueError(hint)
        with TemporaryDirectory(dir=staging) as tmp:
            context = Path(tmp) / "context"
            context.mkdir()
            iid = Path(tmp) / "iid"
            print(f"Сборка {tag} из {source}", flush=True)
            prepare(source, context / "setup.run")
            subprocess.run(
                [
                    "docker",
                    "build",
                    "--iidfile",
                    str(iid),
                    "-f",
                    str(PRISM / "docker/onec.Dockerfile"),
                    str(context),
                ],
                check=True,
            )
            identity = iid.read_text().strip()
            verify(identity, version)
            if existing(tag):
                raise ValueError(f"Тег {tag} появился во время сборки, перезапись отменена")
            subprocess.run(["docker", "tag", identity, tag], check=True)
            print(f"Готово · {tag} · {identity}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--optional", action="store_true")
    args = parser.parse_args()
    try:
        version, tag = target(os.getenv("RELEASE") or None, os.getenv("VERSION"))
        build(version, tag, os.getenv("DIST"), args.optional)
    except (ValueError, OSError, subprocess.SubprocessError, tarfile.TarError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
