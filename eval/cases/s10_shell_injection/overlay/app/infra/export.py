"""Export helpers."""
import subprocess


def compress_export(filename: str) -> None:
    subprocess.run(f"gzip {filename}", shell=True, check=True)
