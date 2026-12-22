"""Parsers auditáveis para insumos biológicos (UniProt, eggNOG, InterPro e experimentos)."""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Any, Dict, List, Tuple

import pandas as pd

from .orthology import extract_uniprot_accession


def sha256_file(path: str | Path) -> str:
    """Calcula SHA-256 em streaming para auditoria de reprodutibilidade."""
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _clean_semicolon_list(val: Any) -> List[str]:
    if val is None or (isinstance(val, float) and pd.isna(val)):
        return []
    return [item.strip() for item in str(val).split(";") if item.strip()]


def _clean_eggnog_val(val: Any) -> str:
    if val is None or (isinstance(val, float) and pd.isna(val)):
        return ""
    s = str(val).strip()
    return "" if s in ("", "-") else s


def parse_uniprot_topology(tsv_path: str | Path) -> Dict[str, Dict[str, Any]]:
    """Extrai topologia (hélices TM, peptídeo sinal, regiões desordenadas, Pfam, InterPro)."""
    df = pd.read_csv(tsv_path, sep="\t", dtype=str).fillna("")
    out: Dict[str, Dict[str, Any]] = {}

    for _, row in df.iterrows():
        acc = str(row.get("Entry", "")).strip()
        if not acc:
            continue
        tm_str = str(row.get("Transmembrane", ""))
        tm_count = len(re.findall(r"\bTRANSMEM\b", tm_str))
        sig_str = str(row.get("Signal peptide", ""))
        has_signal = 1 if "SIGNAL" in sig_str else 0
        region_str = str(row.get("Region", ""))
        disordered_count = len(re.findall(r'Disordered', region_str, flags=re.IGNORECASE))
        pfams = _clean_semicolon_list(row.get("Pfam", ""))
        interpros = _clean_semicolon_list(row.get("InterPro", ""))
        length_raw = str(row.get("Length", "")).strip()
        length = int(length_raw) if length_raw.isdigit() else None

        out[acc] = {
            "length": length,
            "tm_count": tm_count,
            "tm_raw": tm_str,
            "has_signal_peptide": has_signal,
            "signal_raw": sig_str,
            "disordered_count": disordered_count,
            "pfam_ids": ";".join(pfams),
            "interpro_ids": ";".join(interpros),
            "domain_ft": str(row.get("Domain [FT]", "")),
        }
    return out


def parse_uniprot_go(tsv_path: str | Path) -> Dict[str, List[str]]:
    """Extrai lista de termos GO UniProt por proteína (Nível 1)."""
    df = pd.read_csv(tsv_path, sep="\t", dtype=str).fillna("")
    out: Dict[str, List[str]] = {}
    for _, row in df.iterrows():
        acc = str(row.get("Entry", "")).strip()
        if not acc:
            continue
        go_col = row.get("Gene Ontology IDs", "")
        terms = [t.strip() for t in str(go_col).split(";") if t.strip().startswith("GO:")]
        out[acc] = sorted(set(terms))
    return out


def parse_uniprot_gene_aliases(tsv_paths: List[str | Path]) -> Dict[str, List[str]]:
    """Extrai todos os sinônimos e locus tags da coluna ``Gene Names`` do UniProt.

    Também gera automaticamente aliases equivalentes ``CaO19.* <-> orf19.*``
    usados na literatura de *Candida albicans* (CGD).
    """
    out: Dict[str, List[str]] = {}
    seen_per_acc: Dict[str, set[str]] = {}
    rx_cao = re.compile(r"^CaO19\.(.+)$", re.IGNORECASE)
    rx_orf = re.compile(r"^orf19\.(.+)$", re.IGNORECASE)

    def _add(acc: str, token: str) -> None:
        tok = token.strip()
        if not tok:
            return
        seen = seen_per_acc.setdefault(acc, set())
        low = tok.lower()
        if low not in seen:
            seen.add(low)
            out.setdefault(acc, []).append(tok)

    for path in tsv_paths:
        if not path:
            continue
        p = Path(path)
        if not p.exists():
            continue
        df = pd.read_csv(p, sep="\t", dtype=str).fillna("")
        if "Entry" not in df.columns or "Gene Names" not in df.columns:
            continue
        for _, row in df.iterrows():
            acc = str(row.get("Entry", "")).strip()
            raw_gn = str(row.get("Gene Names", "")).strip()
            if not acc or not raw_gn:
                continue
            for tok in re.split(r"[\s;]+", raw_gn):
                tok = tok.strip()
                if not tok:
                    continue
                _add(acc, tok)
                m_cao = rx_cao.match(tok)
                if m_cao:
                    _add(acc, f"orf19.{m_cao.group(1)}")
                m_orf = rx_orf.match(tok)
                if m_orf:
                    _add(acc, f"CaO19.{m_orf.group(1)}")
    return out


def parse_eggnog_annotations(
    emapper_path: str | Path,
    expected_excluded_taxa: str | None = None,
    import_go: bool = False,
) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    """Lê ``.emapper.annotations`` auditando o cabeçalho de exclusão de táxon.

    Por política de governança, ``import_go`` é ``False`` por padrão.
    """
    header_lines: List[str] = []
    data_lines: List[str] = []
    columns: List[str] = []

    with open(emapper_path, "r", encoding="utf-8") as fh:
        for line in fh:
            if line.startswith("##"):
                header_lines.append(line[2:].strip())
            elif line.startswith("#query"):
                columns = line[1:].strip().split("\t")
            elif line.strip():
                data_lines.append(line.rstrip("\n"))

    header_blob = "\n".join(header_lines)
    excluded_verified = False
    if expected_excluded_taxa:
        excluded_verified = f"--excluded_taxa {expected_excluded_taxa}" in header_blob

    emapper_version = next((h for h in header_lines if "emapper" in h.lower()), "desconhecida")

    records: List[Dict[str, Any]] = []
    for raw in data_lines:
        parts = raw.split("\t")
        if len(parts) < len(columns):
            parts.extend([""] * (len(columns) - len(parts)))
        row = dict(zip(columns, parts))
        acc = extract_uniprot_accession(row.get("query", ""))
        evalue_raw = _clean_eggnog_val(row.get("evalue"))
        score_raw = _clean_eggnog_val(row.get("score"))

        records.append(
            {
                "accession": acc,
                "seed_ortholog": _clean_eggnog_val(row.get("seed_ortholog")),
                "evalue": float(evalue_raw) if evalue_raw else None,
                "score": float(score_raw) if score_raw else None,
                "max_annot_lvl": _clean_eggnog_val(row.get("max_annot_lvl")),
                "cog_category": _clean_eggnog_val(row.get("COG_category")),
                "preferred_name": _clean_eggnog_val(row.get("Preferred_name")),
                "description": _clean_eggnog_val(row.get("Description")),
                "pfams": _clean_eggnog_val(row.get("PFAMs")),
                "ec_number": _clean_eggnog_val(row.get("EC")),
                "kegg_ko_putative": _clean_eggnog_val(row.get("KEGG_ko")),
                "go_imported": 1 if import_go else 0,
                "go_terms_blocked_note": (
                    "GO do eggNOG omitido por política de governança (não usar para GSEA primário)."
                    if not import_go
                    else ""
                ),
            }
        )

    audit = {
        "emapper_version": emapper_version,
        "expected_excluded_taxa": expected_excluded_taxa or "",
        "excluded_taxa_verified_in_header": excluded_verified,
        "import_go": import_go,
        "n_annotated": len(records),
    }
    return records, audit


def parse_frozen_interpro_dir(directory: str | Path) -> List[Dict[str, Any]]:
    """Lê arquivos JSONL pré-congelados de InterPro/Pfam para popular o cache Nível 4."""
    base = Path(directory)
    if not base.exists():
        return []

    hits: List[Dict[str, Any]] = []
    for jsonl_file in sorted(base.glob("*.jsonl")):
        fname = jsonl_file.name
        acc_guess = fname.split("_")[0].upper()
        with open(jsonl_file, "r", encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                obj = json.loads(line)
                if "status" in obj and "metadata" not in obj:
                    continue
                meta = obj.get("metadata", {})
                hit_id = str(meta.get("accession", "")).strip()
                hit_name = str(meta.get("name", "")).strip()
                src_db = str(meta.get("source_database", "interpro")).strip()
                entry_type = str(meta.get("type", "")).strip()
                if not hit_id:
                    continue

                proteins = obj.get("proteins") or []
                start_pos, end_pos, score, in_af = None, None, None, None
                acc = acc_guess
                if proteins:
                    p0 = proteins[0]
                    acc = str(p0.get("accession", acc_guess)).upper()
                    in_af = 1 if p0.get("in_alphafold") else 0
                    locs = p0.get("entry_protein_locations") or []
                    if locs:
                        score = locs[0].get("score")
                        frags = locs[0].get("fragments") or []
                        if frags:
                            start_pos = frags[0].get("start")
                            end_pos = frags[0].get("end")

                is_dl = 1 if "interpro-n" in src_db.lower() or "deep" in entry_type.lower() else 0
                hits.append(
                    {
                        "accession": acc,
                        "source": f"{src_db}_frozen",
                        "hit_id": hit_id,
                        "hit_name": hit_name,
                        "entry_type": entry_type,
                        "score_or_evalue": "" if score is None else str(score),
                        "start_pos": start_pos,
                        "end_pos": end_pos,
                        "in_alphafold": in_af,
                        "is_prediction": is_dl,
                        "evidence_note": (
                            "Predição congelada de domínio (EMBL-EBI InterPro/Pfam)."
                        ),
                    }
                )
    return hits
