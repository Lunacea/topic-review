"""共有する試験の準備と記録．"""

from __future__ import annotations

import csv
import io
import zipfile


def _zip_tables(path) -> tuple[zipfile.ZipFile, dict[str, list[dict]]]:
    zf = zipfile.ZipFile(path)
    tables = {}
    for name in zf.namelist():
        if name.startswith("tables/"):
            tables[name[7:-4]] = list(
                csv.DictReader(io.StringIO(zf.read(name).decode("utf-8")))
            )
    return zf, tables
