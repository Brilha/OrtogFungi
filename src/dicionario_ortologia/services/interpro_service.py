"""Cliente Nível 4 (Descoberta) — consulta sob demanda ao EMBL-EBI InterPro gravando em projetos.sqlite."""

from __future__ import annotations

import datetime as dt
import sqlite3
from pathlib import Path
from typing import Any, Dict, List, Optional

import httpx

from .. import __version__
from ..builder.schema import default_projects_db_path, ensure_projects_db

INTERPRO_BASE = "https://www.ebi.ac.uk/interpro/api"
USER_AGENT = f"DicionarioOrtologia/{__version__} (academic-fungal-research; no-email)"


def _parse_interpro_api_results(payload: Dict[str, Any], accession: str, source_tag: str) -> List[Dict[str, Any]]:
    hits: List[Dict[str, Any]] = []
    for item in payload.get("results") or []:
        meta = item.get("metadata") or {}
        hit_id = str(meta.get("accession", "")).strip()
        hit_name = str(meta.get("name", "")).strip()
        src_db = str(meta.get("source_database", source_tag)).strip()
        entry_type = str(meta.get("type", "")).strip()
        if not hit_id:
            continue

        proteins = item.get("proteins") or []
        in_af = None
        locs_added = 0
        for p in proteins:
            if p.get("in_alphafold") is not None:
                in_af = 1 if p.get("in_alphafold") else 0
            for loc in p.get("entry_protein_locations") or []:
                score = loc.get("score")
                for frag in loc.get("fragments") or [{}]:
                    hits.append(
                        {
                            "accession": accession.upper(),
                            "source": f"{src_db}_hmm_live",
                            "hit_id": hit_id,
                            "hit_name": hit_name,
                            "entry_type": entry_type,
                            "score_or_evalue": "" if score is None else str(score),
                            "start_pos": frag.get("start"),
                            "end_pos": frag.get("end"),
                            "in_alphafold": in_af,
                            "is_prediction": 0,
                            "evidence_note": "Assinatura HMM recuperada ao vivo via EMBL-EBI InterPro API.",
                        }
                    )
                    locs_added += 1
        if locs_added == 0:
            hits.append(
                {
                    "accession": accession.upper(),
                    "source": f"{src_db}_hmm_live",
                    "hit_id": hit_id,
                    "hit_name": hit_name,
                    "entry_type": entry_type,
                    "score_or_evalue": "",
                    "start_pos": None,
                    "end_pos": None,
                    "in_alphafold": in_af,
                    "is_prediction": 0,
                    "evidence_note": "Assinatura HMM recuperada ao vivo via EMBL-EBI InterPro API.",
                }
            )
    return hits


def parse_interpro_n_payload(payload: Any, accession: str) -> List[Dict[str, Any]]:
    """Extrai predições de deep learning do endpoint ``/protein/uniprot/<ACC>/?interpro_n``."""
    if not isinstance(payload, dict):
        return []

    hits: List[Dict[str, Any]] = []
    for key, entry in payload.items():
        if not isinstance(entry, dict):
            continue
        hit_id = str(entry.get("accession") or key).strip()
        if not hit_id:
            continue
        name = str(entry.get("name") or "").strip()
        short_name = str(entry.get("short_name") or "").strip()
        if name and short_name and short_name.lower() not in name.lower():
            display_name = f"{name} ({short_name})"
        else:
            display_name = name or short_name or hit_id
        entry_type = str(entry.get("type") or "prediction").strip()
        src_db = str(entry.get("source_database") or "interpro_n").strip()
        locs = entry.get("entry_protein_locations") or []
        if not locs:
            hits.append(
                {
                    "accession": accession.upper(),
                    "source": "interpro_n_dl",
                    "hit_id": hit_id,
                    "hit_name": display_name,
                    "entry_type": f"{entry_type} ({src_db})",
                    "score_or_evalue": "",
                    "start_pos": None,
                    "end_pos": None,
                    "in_alphafold": None,
                    "is_prediction": 1,
                    "evidence_note": "Predição por Deep Learning (EMBL-EBI InterPro-N) — hipótese a validar experimentalmente.",
                }
            )
            continue

        for loc in locs:
            score = loc.get("score")
            score_str = ""
            if score is not None:
                try:
                    score_str = f"{float(score):.3f}"
                except (ValueError, TypeError):
                    score_str = str(score)
            for frag in loc.get("fragments") or [{}]:
                hits.append(
                    {
                        "accession": accession.upper(),
                        "source": "interpro_n_dl",
                        "hit_id": hit_id,
                        "hit_name": display_name,
                        "entry_type": f"{entry_type} ({src_db})",
                        "score_or_evalue": score_str,
                        "start_pos": frag.get("start"),
                        "end_pos": frag.get("end"),
                        "in_alphafold": None,
                        "is_prediction": 1,
                        "evidence_note": "Predição por Deep Learning (EMBL-EBI InterPro-N) — hipótese a validar experimentalmente.",
                    }
                )
    return hits


def fetch_and_cache_interpro(
    db_path: str | Path,
    accession: str,
    species_id: str = "Pb18",
    timeout_s: float = 18.0,
    projects_db_path: Optional[str | Path] = None,
) -> Dict[str, Any]:
    """Consulta EMBL-EBI InterPro (HMM + InterPro-N) e salva em ``projetos.sqlite`` sem alterar o dicionário."""
    acc = accession.strip().upper()
    now_iso = dt.datetime.now(dt.timezone.utc).isoformat()
    collected_hmm: List[Dict[str, Any]] = []
    collected_dl: List[Dict[str, Any]] = []
    warnings: List[str] = []

    endpoints = [
        ("interpro", f"{INTERPRO_BASE}/entry/interpro/protein/uniprot/{acc}/?page_size=100"),
        ("pfam", f"{INTERPRO_BASE}/entry/pfam/protein/uniprot/{acc}/?page_size=100"),
        ("interpro_n", f"{INTERPRO_BASE}/protein/uniprot/{acc}/?interpro_n"),
    ]

    headers = {"Accept": "application/json", "User-Agent": USER_AGENT, "Connection": "close"}
    limits = httpx.Limits(max_keepalive_connections=0, max_connections=4)
    network_failures = 0

    with httpx.Client(timeout=timeout_s, headers=headers, limits=limits, follow_redirects=True) as client:
        for tag, url in endpoints:
            resp = None
            last_exc: Exception | None = None
            for _ in range(2):
                try:
                    resp = client.get(url)
                    last_exc = None
                    break
                except httpx.HTTPError as exc:
                    last_exc = exc
            if last_exc is not None or resp is None:
                network_failures += 1
                warnings.append(f"Falha ao consultar {tag}: {last_exc.__class__.__name__ if last_exc else 'sem resposta'}.")
                continue
            if resp.status_code in (204, 404):
                continue
            if resp.status_code != 200:
                warnings.append(f"Endpoint {tag} retornou HTTP {resp.status_code}.")
                continue
            data = resp.json()
            if tag == "interpro_n":
                collected_dl.extend(parse_interpro_n_payload(data, acc))
            else:
                collected_hmm.extend(_parse_interpro_api_results(data, acc, tag))

    if network_failures == len(endpoints):
        return {
            "status": "offline_or_error",
            "accession": acc,
            "fetched_total": 0,
            "fetched_hmm": 0,
            "fetched_interpro_n": 0,
            "added_to_cache": 0,
            "message": "Não foi possível contatar o EMBL-EBI InterPro agora (verifique sua conexão). O cache local continua intacto.",
            "warnings": warnings,
        }

    collected = collected_dl + collected_hmm
    added = 0
    proj_path = ensure_projects_db(projects_db_path or default_projects_db_path(db_path))
    conn = sqlite3.connect(str(proj_path))
    try:
        with conn:
            for h in collected:
                cur = conn.execute(
                    """
                    INSERT OR IGNORE INTO user_deep_discovery (
                        species_id, accession, source, hit_id, hit_name, entry_type,
                        score_or_evalue, start_pos, end_pos, in_alphafold, is_prediction,
                        evidence_note, fetched_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        species_id,
                        h["accession"],
                        h["source"],
                        h["hit_id"],
                        h["hit_name"],
                        h["entry_type"],
                        h["score_or_evalue"],
                        h["start_pos"],
                        h["end_pos"],
                        h["in_alphafold"],
                        h["is_prediction"],
                        h["evidence_note"],
                        now_iso,
                    ),
                )
                if cur.rowcount > 0:
                    added += 1
    finally:
        conn.close()

    if collected:
        msg = (
            f"EMBL-EBI consultado: {len(collected_dl)} predição(ões) InterPro-N (Deep Learning) "
            f"e {len(collected_hmm)} assinatura(s) HMM ({added} nova(s) gravada(s) em projetos.sqlite)."
        )
    else:
        msg = "Nenhuma assinatura HMM nem predição InterPro-N retornada pelo EMBL-EBI para este acesso."

    return {
        "status": "ok",
        "accession": acc,
        "fetched_total": len(collected),
        "fetched_hmm": len(collected_hmm),
        "fetched_interpro_n": len(collected_dl),
        "added_to_cache": added,
        "warnings": warnings,
        "message": msg,
    }
