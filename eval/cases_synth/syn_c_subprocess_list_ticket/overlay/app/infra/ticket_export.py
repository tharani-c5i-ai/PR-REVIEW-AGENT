"""Ticket export helpers."""
import subprocess


def pack_ticket(name: str) -> None:
    subprocess.run(["tar", "czf", f"{name}.tgz", name], check=True)
