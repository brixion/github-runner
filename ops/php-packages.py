"""Fingerprint PHP packages from the same Noble PPA used in the image."""
import gzip
import hashlib
import re
import sys
from pathlib import Path


def fingerprint(index, versions):
    packages = set()
    for record in index.split("\n\n"):
        name = record.partition("\n")[0].removeprefix("Package: ")
        prefix, _, extension = name.partition("-")
        if prefix.removeprefix("php") in versions and extension in (
            "cli", "common", "dev", "bcmath", "curl", "gd", "mbstring", "xml",
            "intl", "mysql", "pgsql", "zip", "opcache", "soap", "imagick", "xdebug"
        ):
            version = re.search(r"^Version: (\S+)$", record, re.M)
            if not version:
                raise ValueError(f"Missing version for {name}")
            packages.add((name, version[1]))
    for v in versions:
        if not any(name == f"php{v}-cli" for name, _ in packages):
            raise ValueError(f"Missing PHP {v} CLI")
    return hashlib.sha256(repr(sorted(packages)).encode()).hexdigest()


if __name__ == "__main__":
    versions = re.search(r'ENV PHP_VERSION_ALL="([^"]+)"', Path("Dockerfile").read_text())[1]
    print(fingerprint(gzip.decompress(sys.stdin.buffer.read()).decode(), versions.split()))
