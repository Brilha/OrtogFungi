"""Registro plug-and-play de múltiplos bancos de dicionário (somente leitura) + contagem de projetos separados."""

from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any, Dict, List, Optional

from ..builder.schema import default_projects_db_path, ensure_projects_db, open_dict_readonly


def _count_experiments_by_species(projects_db_path: Optional[Path]) -> Dict[str, int]:
    if projects_db_path is None or not projects_db_path.exists():
        return {}
    try:
        conn = sqlite3.connect(str(projects_db_path))
        try:
            rows = conn.execute("SELECT species_id, COUNT(*) FROM experiments GROUP BY species_id").fetchall()
            return {str(r[0]): int(r[1]) for r in rows}
        finally:
            conn.close()
    except sqlite3.Error:
        return {}


def _inspect_sqlite(path: Path, exp_counts: Dict[str, int]) -> Optional[Dict[str, Any]]:
    if not path.is_file() or path.name.endswith(".tmp"):
        return None
    try:
        conn = open_dict_readonly(path)
        try:
            tbl = conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name='species_catalog'"
            ).fetchone()
            if not tbl:
                return None
            sp = conn.execute("SELECT * FROM species_catalog LIMIT 1").fetchone()
            meta = {
                r["key"]: r["value"]
                for r in conn.execute("SELECT key, value FROM atlas_meta").fetchall()
            }
            n_prot = int(conn.execute("SELECT COUNT(*) FROM proteins").fetchone()[0])
            n_rev = int(conn.execute("SELECT COUNT(*) FROM proteins WHERE review_status = 'reviewed'").fetchone()[0])
        finally:
            conn.close()
    except sqlite3.Error:
        return None

    sp_id = str(sp["species_id"]) if sp else path.stem
    sci = str(sp["scientific_name"]) if sp else sp_id
    strain = str(sp["strain"]) if sp and sp["strain"] else ""
    label = f"{sci} ({strain})" if strain else sci
    return {
        "db_id": path.stem,
        "filename": path.name,
        "path": path.resolve(),
        "species_id": sp_id,
        "scientific_name": sci,
        "strain": strain,
        "label": label,
        "schema_version": meta.get("schema_version", ""),
        "n_proteins": n_prot,
        "n_reviewed": n_rev,
        "n_experiments": exp_counts.get(sp_id, 0),
    }


class AtlasRegistry:
    """Descobre e resolve bancos SQLite de dicionário numa pasta ``data_dir`` ou arquivo único ``single_db``."""

    def __init__(
        self,
        data_dir: str | Path | None = None,
        single_db: str | Path | None = None,
        projects_db: str | Path | None = None,
    ) -> None:
        self.data_dir = Path(data_dir).resolve() if data_dir else None
        self.single_db = Path(single_db).resolve() if single_db else None
        self.projects_db = ensure_projects_db(projects_db or default_projects_db_path(self.single_db))

    def list_databases(self) -> List[Dict[str, Any]]:
        exp_counts = _count_experiments_by_species(self.projects_db)
        found: List[Dict[str, Any]] = []
        if self.single_db is not None:
            info = _inspect_sqlite(self.single_db, exp_counts)
            if info:
                found.append(info)
            return found

        if self.data_dir and self.data_dir.is_dir():
            for p in sorted(self.data_dir.glob("*.sqlite")):
                info = _inspect_sqlite(p, exp_counts)
                if info:
                    found.append(info)
        # Ordenação determinística: prioriza Pb18, depois Sb5110, depois Calbicans, depois ordem alfabética
        priority = {"pb18": 0, "sb5110": 1, "calbicans": 2}
        found.sort(key=lambda d: (priority.get(d["species_id"].lower(), 99), d["db_id"]))
        return found

    def resolve(self, db_id: Optional[str] = None) -> Path:
        dbs = self.list_databases()
        if not dbs:
            if self.single_db is not None:
                return self.single_db
            raise FileNotFoundError(f"Nenhum banco SQLite válido encontrado em {self.data_dir}.")
        if not db_id:
            return dbs[0]["path"]
        for d in dbs:
            if d["db_id"] == db_id or d["species_id"].lower() == db_id.lower():
                return d["path"]
        raise KeyError(f"Banco/espécie '{db_id}' não encontrado.")
