"""Serviço de consulta de metadados e verificação de atualizações de proteomas no UniProtKB."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List

import httpx

from .. import __version__
from ..builder.schema import open_dict_readonly

UNIPROT_PROTEOME_URL = "https://rest.uniprot.org/proteomes/{upid}?format=json"
UNIPROTKB_SEARCH_URL = "https://rest.uniprot.org/uniprotkb/search?query=proteome:{upid}&size=1&format=tsv&fields=accession"
USER_AGENT = f"DicionarioOrtologia/{__version__} (academic-fungal-research; no-email)"


def parse_proteome_json(payload: Dict[str, Any]) -> Dict[str, Any]:
    """Extrai metadados essenciais do JSON oficial de ``/proteomes/<UPID>``."""
    tax = payload.get("taxonomy") or {}
    components = payload.get("components") or []
    total_prots = 0
    for comp in components:
        try:
            total_prots += int(comp.get("proteinCount") or 0)
        except (ValueError, TypeError):
            pass
    ptype = str(payload.get("proteomeType") or "")
    return {
        "proteome_id": str(payload.get("id") or ""),
        "scientific_name": str(tax.get("scientificName") or ""),
        "taxon_id": tax.get("taxonId"),
        "strain": str(payload.get("strain") or ""),
        "proteome_type": ptype,
        "is_reference_proteome": ptype.lower() == "reference proteome",
        "modified": str(payload.get("modified") or ""),
        "protein_count": total_prots,
    }


def parse_uniprotkb_headers(headers: Dict[str, str], proteome_id: str) -> Dict[str, Any]:
    """Lê a contagem real entregue pelo UniProtKB (``X-Total-Results``) e a release oficial."""
    lower = {k.lower(): v for k, v in headers.items()}
    raw_total = lower.get("x-total-results", "0").strip()
    total = int(raw_total) if raw_total.isdigit() else 0
    release = lower.get("x-uniprot-release", "").strip()
    release_date = lower.get("x-uniprot-release-date", "").strip()
    return {
        "proteome_id": proteome_id.strip().upper(),
        "protein_count": total,
        "uniprot_release": release,
        "modified": release_date or release,
    }


def fetch_proteome_info(proteome_id: str, timeout_s: float = 12.0) -> Dict[str, Any]:
    """Consulta a API UniProt Proteomes para um Proteome ID (valida ``Reference proteome``)."""
    upid = proteome_id.strip().upper()
    url = UNIPROT_PROTEOME_URL.format(upid=upid)
    headers = {"Accept": "application/json", "User-Agent": USER_AGENT, "Connection": "close"}
    limits = httpx.Limits(max_keepalive_connections=0, max_connections=4)
    with httpx.Client(timeout=timeout_s, headers=headers, limits=limits, follow_redirects=True) as client:
        resp = client.get(url)
        resp.raise_for_status()
        return parse_proteome_json(resp.json())


def fetch_uniprotkb_proteome_count(proteome_id: str, timeout_s: float = 12.0) -> Dict[str, Any]:
    """Consulta a contagem real entregue pelo UniProtKB (``X-Total-Results``) para um Proteome ID."""
    upid = proteome_id.strip().upper()
    url = UNIPROTKB_SEARCH_URL.format(upid=upid)
    headers = {"User-Agent": USER_AGENT, "Connection": "close"}
    limits = httpx.Limits(max_keepalive_connections=0, max_connections=4)
    with httpx.Client(timeout=timeout_s, headers=headers, limits=limits, follow_redirects=True) as client:
        resp = client.get(url)
        resp.raise_for_status()
        return parse_uniprotkb_headers(dict(resp.headers), upid)


def inspect_local_db_version(db_path: Path) -> Dict[str, Any]:
    """Lê metadados locais de espécie e build de um banco de dicionário somente leitura."""
    conn = open_dict_readonly(db_path)
    try:
        sp = conn.execute("SELECT * FROM species_catalog LIMIT 1").fetchone()
        meta = {r["key"]: r["value"] for r in conn.execute("SELECT key, value FROM atlas_meta").fetchall()}
        n_prot = int(conn.execute("SELECT COUNT(*) FROM proteins").fetchone()[0])
    finally:
        conn.close()
    sp_d = dict(sp) if sp else {}
    return {
        "db_id": db_path.stem,
        "filename": db_path.name,
        "species_id": sp_d.get("species_id", db_path.stem),
        "scientific_name": sp_d.get("scientific_name", ""),
        "strain": sp_d.get("strain", ""),
        "proteome_id": sp_d.get("proteome_id", ""),
        "local_uniprot_release": sp_d.get("uniprot_release", ""),
        "local_build_utc": meta.get("build_timestamp_utc", ""),
        "local_protein_count": n_prot,
    }


def check_databases_updates(db_paths: List[Path], timeout_s: float = 12.0) -> Dict[str, Any]:
    """Compara os bancos locais em ``data/`` com a contagem real entregue hoje pelo UniProtKB."""
    items: List[Dict[str, Any]] = []
    for p in db_paths:
        local = inspect_local_db_version(p)
        upid = local.get("proteome_id", "")
        if not upid:
            items.append(
                {
                    **local,
                    "status": "sem_proteome_id",
                    "message": "Proteome ID não informado no catálogo local (FASTA customizado).",
                    "remote": None,
                }
            )
            continue

        try:
            remote = fetch_uniprotkb_proteome_count(upid, timeout_s=timeout_s)
            remote_rel = remote.get("uniprot_release") or remote.get("modified") or "—"
            count_diff = remote["protein_count"] != local["local_protein_count"]
            if count_diff:
                status = "atualizacao_disponivel"
                msg = (
                    f"UniProtKB {remote_rel} entrega {remote['protein_count']} proteínas "
                    f"vs. {local['local_protein_count']} no banco local."
                )
            else:
                status = "atualizado"
                msg = f"Mesma contagem entregue hoje pelo UniProtKB ({remote['protein_count']} proteínas, release {remote_rel})."
            items.append({**local, "status": status, "message": msg, "remote": remote})
        except Exception as exc:
            items.append(
                {
                    **local,
                    "status": "offline_ou_erro",
                    "message": f"Não foi possível consultar o UniProt agora ({exc.__class__.__name__}).",
                    "remote": None,
                }
            )

    return {
        "n_checked": len(items),
        "n_updates_available": sum(1 for x in items if x["status"] == "atualizacao_disponivel"),
        "items": items,
    }
