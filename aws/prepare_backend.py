"""Build a backend-only Python 3.12 x86_64 Lambda source package."""

from __future__ import annotations

import shutil
import subprocess
import sys
import argparse
import zipfile
from pathlib import Path
from pathlib import PurePosixPath


ROOT = Path(__file__).resolve().parents[1]
BUILD_ROOT = ROOT / ".aws-sam"
DESTINATION = BUILD_ROOT / "backend-source"
APP_SOURCE = ROOT / "app"
AWS_SOURCE = ROOT / "aws"
LAMBDA_HANDLERS = (
    "__init__.py",
    "api_handler.py",
    "bootstrap_db_handler.py",
    "reorder_handler.py",
    "s3_import_handler.py",
)


def main() -> None:
    """Copy backend code and resolve Linux wheels for the Lambda runtime."""

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--dependency-archive",
        type=Path,
        help="Reuse a previously prepared Linux Lambda ZIP when package-index access is unavailable.",
    )
    args = parser.parse_args()

    resolved_build_root = BUILD_ROOT.resolve()
    resolved_destination = DESTINATION.resolve()
    if resolved_destination.parent != resolved_build_root or resolved_destination == ROOT.resolve():
        raise RuntimeError("Refusing to write outside the generated .aws-sam directory")
    if DESTINATION.is_symlink():
        raise RuntimeError("Refusing to replace a symlink at the backend package path")
    if DESTINATION.exists():
        shutil.rmtree(DESTINATION)
    DESTINATION.mkdir(parents=True)

    shutil.copytree(
        APP_SOURCE,
        DESTINATION / "app",
        ignore=shutil.ignore_patterns("__pycache__", "*.pyc", ".env", ".env.*"),
    )
    aws_package = DESTINATION / "aws"
    aws_package.mkdir()
    for filename in LAMBDA_HANDLERS:
        shutil.copy2(AWS_SOURCE / filename, aws_package / filename)
    shutil.copy2(AWS_SOURCE / "requirements-lambda.txt", DESTINATION / "requirements.txt")

    if args.dependency_archive:
        _copy_linux_dependencies(args.dependency_archive)
    else:
        subprocess.run(
            [
                sys.executable,
                "-m",
                "pip",
                "install",
                "--target",
                str(DESTINATION),
                "--platform",
                "manylinux2014_x86_64",
                "--implementation",
                "cp",
                "--python-version",
                "3.12",
                "--abi",
                "cp312",
                "--only-binary=:all:",
                "--requirement",
                str(AWS_SOURCE / "requirements-lambda.txt"),
            ],
            check=True,
            cwd=ROOT,
        )
    print(f"Prepared backend-only Lambda package at {DESTINATION}")


def _copy_linux_dependencies(archive_path: Path) -> None:
    """Reuse dependency wheels from a prior backend-only Linux package."""

    if not archive_path.is_file():
        raise FileNotFoundError(f"Dependency archive does not exist: {archive_path}")
    with zipfile.ZipFile(archive_path) as archive:
        for member in archive.infolist():
            parts = PurePosixPath(member.filename).parts
            if not parts or parts[0] in {"app", "aws", "bin", "tests", "ui"}:
                continue
            if ".." in parts or member.is_dir() or "__pycache__" in parts or member.filename.endswith(".pyc"):
                continue
            target = DESTINATION.joinpath(*parts)
            if target.resolve().parent != DESTINATION.resolve() and DESTINATION.resolve() not in target.resolve().parents:
                raise RuntimeError(f"Unsafe dependency archive member: {member.filename}")
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(archive.read(member))

    import certifi

    certifi_source = Path(certifi.__file__).parent
    shutil.copytree(certifi_source, DESTINATION / "certifi", dirs_exist_ok=True)
    for metadata in certifi_source.parent.glob("certifi-*.dist-info"):
        shutil.copytree(metadata, DESTINATION / metadata.name, dirs_exist_ok=True)


if __name__ == "__main__":
    main()
