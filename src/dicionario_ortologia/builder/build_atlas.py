"""Orquestrador reprodutível de construção do banco SQLite (somente leitura) do Dicionário de Ortologia."""

from __future__ import annotations

import argparse
import datetime as dt
import json
import platform
import shutil
import sqlite3
import sys
from pathlib import Path
from typing import Any, Dict, List

import yaml

from .. import __version__
from ..core.orthology import classify_rbh_pair, find_reference_fasta, parse_uniprot_fasta
from ..core.parsers import (
    parse_eggnog_annotations,
    parse_frozen_interpro_dir,
    parse_uniprot_gene_aliases,
    parse_uniprot_go,
    parse_uniprot_topology,
    sha256_file,
)
from .schema import init_db


def _resolve_workspace_root(config_path: Path) -> Path:
    """Resolve a raiz de busca dos insumos de forma portátil."""
    pkg_root = config_path.resolve().parent.parent
    # Se estiver dentro de um workspace pai com dados_anotacao/, reconhece-o automaticamente
    for parent in config_path.resolve().parents:
        if (parent / "dados_anotacao").exists():
            return parent
    return pkg_root


def _resolve_input_path(raw_path: str | Path, ws_root: Path, pkg_root: Path) -> Path:
    p = Path(raw_path)
    if p.is_absolute():
        return p
    cand_ws = ws_root / p
    if cand_ws.exists():
        return cand_ws
    cand_pkg = pkg_root / p
    if cand_pkg.exists():
        return cand_pkg
    return cand_ws


def build_atlas(
    config_path: str | Path,
    out_db_path: str | Path,
    workspace_root: str | Path | None = None,
) -> Dict[str, Any]:
    """Constrói o banco SQLite versionado (dicionário puro, somente leitura) e o manifesto JSON."""
    cfg_path = Path(config_path).resolve()
    with open(cfg_path, "r", encoding="utf-8") as fh:
        cfg = yaml.safe_load(fh)

    pkg_root = cfg_path.parent.parent
    ws_root = Path(workspace_root).resolve() if workspace_root else _resolve_workspace_root(cfg_path)
    out_path = Path(out_db_path).resolve()
    out_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_db = out_path.with_suffix(".sqlite.tmp")
    if tmp_db.exists():
        tmp_db.unlink()

    now_iso = dt.datetime.now(dt.timezone.utc).isoformat()
    input_hashes: Dict[str, str] = {"config_yaml": sha256_file(cfg_path)}

    sp = cfg["species"]
    species_id = str(sp["id"])
    locus_prefix = str(sp.get("locus_tag_prefix", "") or "").upper()
    fasta_path = _resolve_input_path(sp["fasta_path"], ws_root, pkg_root)
    input_hashes[f"fasta_{species_id}"] = sha256_file(fasta_path)
    target_df = parse_uniprot_fasta(fasta_path)

    # Topologia, GO e sinônimos completos UniProt (Nível 1)
    ann = cfg.get("annotations", {})
    topo_map: Dict[str, Dict[str, Any]] = {}
    alias_sources: List[Path] = []
    if ann.get("uniprot_topology_tsv"):
        topo_path = _resolve_input_path(ann["uniprot_topology_tsv"], ws_root, pkg_root)
        input_hashes["uniprot_topology_tsv"] = sha256_file(topo_path)
        topo_map = parse_uniprot_topology(topo_path)
        alias_sources.append(topo_path)

    go_map: Dict[str, List[str]] = {}
    if ann.get("uniprot_go_tsv"):
        go_path = _resolve_input_path(ann["uniprot_go_tsv"], ws_root, pkg_root)
        input_hashes["uniprot_go_tsv"] = sha256_file(go_path)
        go_map = parse_uniprot_go(go_path)
        alias_sources.append(go_path)

    uniprot_aliases = parse_uniprot_gene_aliases(alias_sources)

    # eggNOG (Nível 3 — GO bloqueado por padrão)
    eggnog_records: List[Dict[str, Any]] = []
    eggnog_audit: Dict[str, Any] = {}
    eggnog_cfg = ann.get("eggnog") or {}
    if eggnog_cfg.get("annotations_path"):
        eggnog_path = _resolve_input_path(eggnog_cfg["annotations_path"], ws_root, pkg_root)
        input_hashes["eggnog_annotations"] = sha256_file(eggnog_path)
        eggnog_records, eggnog_audit = parse_eggnog_annotations(
            eggnog_path,
            expected_excluded_taxa=str(eggnog_cfg.get("expected_excluded_taxa", "")) or None,
            import_go=bool(eggnog_cfg.get("import_go", False)),
        )
        eggnog_audit["governance_note"] = eggnog_cfg.get("governance_note", "")

    # InterPro congelados (Nível 4)
    frozen_interpro_hits: List[Dict[str, Any]] = []
    if ann.get("frozen_interpro_dir"):
        ip_dir = _resolve_input_path(ann["frozen_interpro_dir"], ws_root, pkg_root)
        frozen_interpro_hits = parse_frozen_interpro_dir(ip_dir)

    # Ortologia RBH (Nível 2)
    ortho_cfg = cfg["orthology"]
    refs_dir = _resolve_input_path(ortho_cfg["references_dir"], ws_root, pkg_root)
    searches_dir = _resolve_input_path(ortho_cfg["searches_dir"], ws_root, pkg_root)
    prefix = ortho_cfg["target_search_prefix"]
    cov_min = float(ortho_cfg.get("coverage_min", 0.5))
    amb_ratio = float(ortho_cfg.get("ambiguity_ratio", 0.9))

    conn = sqlite3.connect(str(tmp_db))
    init_db(conn)

    try:
        with conn:
            conn.execute(
                """
                INSERT INTO species_catalog
                (species_id, scientific_name, strain, taxon_id, excluded_genus_taxon_id,
                 proteome_id, uniprot_release, locus_tag_prefix)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    species_id,
                    sp["scientific_name"],
                    sp.get("strain", ""),
                    sp.get("taxon_id"),
                    sp.get("excluded_genus_taxon_id"),
                    sp.get("proteome_id", ""),
                    sp.get("uniprot_release", ""),
                    sp.get("locus_tag_prefix", ""),
                ),
            )

            # Inserir proteínas e aliases (Nível 1)
            prot_rows = []
            alias_rows = []
            unchar_count = 0
            tm_prot_count = 0
            reviewed_count = 0
            unreviewed_count = 0

            for _, row in target_df.iterrows():
                acc = str(row["accession"])
                desc = str(row["description"])
                rev_status = str(row.get("review_status", "unreviewed"))
                if rev_status == "reviewed":
                    reviewed_count += 1
                else:
                    unreviewed_count += 1
                is_unchar = 1 if "uncharacterized protein" in desc.lower() else 0
                unchar_count += is_unchar
                tinfo = topo_map.get(acc, {})
                tm_count = int(tinfo.get("tm_count", 0))
                if tm_count > 0:
                    tm_prot_count += 1
                gos = go_map.get(acc, [])
                gene_raw = str(row["gene"]).strip()

                # Combinar GN= do FASTA + todos os sinônimos UniProt (inclui CaO19.* <-> orf19.*)
                all_aliases: List[str] = []
                seen_low: set[str] = set()

                def _push_alias(val: str, src: str) -> None:
                    v = val.strip()
                    if not v:
                        return
                    low = v.lower()
                    if low not in seen_low:
                        seen_low.add(low)
                        all_aliases.append(v)
                        alias_rows.append((species_id, acc, v, src))

                if gene_raw:
                    _push_alias(gene_raw, "fasta_gn")
                for al in uniprot_aliases.get(acc, []):
                    src = "cgd_equiv" if al.lower().startswith(("orf19.", "cao19.")) else "uniprot_gene_names"
                    _push_alias(al, src)

                # Selecionar locus_tag real pelo prefixo da espécie quando disponível
                locus_tag = gene_raw
                if locus_prefix:
                    matched_locus = next((a for a in all_aliases if a.upper().startswith(locus_prefix)), "")
                    if matched_locus:
                        locus_tag = matched_locus
                gene_name = gene_raw or (all_aliases[0] if all_aliases else "")
                gene_synonyms = " ".join(all_aliases)

                prot_rows.append(
                    (
                        species_id,
                        acc,
                        rev_status,
                        locus_tag,
                        gene_name,
                        gene_synonyms,
                        desc,
                        int(tinfo.get("length") or row["length"]),
                        is_unchar,
                        tm_count,
                        tinfo.get("tm_raw", ""),
                        int(tinfo.get("has_signal_peptide", 0)),
                        tinfo.get("signal_raw", ""),
                        int(tinfo.get("disordered_count", 0)),
                        tinfo.get("pfam_ids", ""),
                        tinfo.get("interpro_ids", ""),
                        tinfo.get("domain_ft", ""),
                        len(gos),
                        json.dumps(gos, ensure_ascii=False),
                    )
                )

            conn.executemany(
                """
                INSERT INTO proteins (
                    species_id, accession, review_status, locus_tag, gene_name, gene_synonyms,
                    description, length, is_uncharacterized, tm_count, tm_raw,
                    has_signal_peptide, signal_raw, disordered_count, pfam_ids, interpro_ids,
                    domain_ft, go_uniprot_count, go_uniprot_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                prot_rows,
            )

            if alias_rows:
                conn.executemany(
                    "INSERT OR IGNORE INTO protein_aliases (species_id, accession, alias, source) VALUES (?, ?, ?, ?)",
                    alias_rows,
                )

            # Ortologia para cada referência (Nível 2)
            orthology_summary: Dict[str, Dict[str, int]] = {}
            for order_idx, ref_meta in enumerate(ortho_cfg["references"]):
                ref_id = str(ref_meta["id"])
                conn.execute(
                    """
                    INSERT INTO reference_species
                    (species_id, ref_species, short_code, scientific_name, strain, proteome_id, display_order)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        species_id,
                        ref_id,
                        ref_meta["short"],
                        ref_meta["scientific_name"],
                        ref_meta.get("strain", ""),
                        ref_meta.get("proteome_id", ""),
                        order_idx,
                    ),
                )

                if ref_meta.get("fasta_path"):
                    ref_fasta = _resolve_input_path(ref_meta["fasta_path"], ws_root, pkg_root)
                else:
                    ref_fasta = find_reference_fasta(refs_dir, ref_id)
                fw_tsv = searches_dir / f"{prefix}_vs_{ref_id}.tsv"
                rv_tsv = searches_dir / f"{ref_id}_vs_{prefix}.tsv"
                input_hashes[f"ref_fasta_{ref_id}"] = sha256_file(ref_fasta)
                input_hashes[f"search_fw_{ref_id}"] = sha256_file(fw_tsv)
                input_hashes[f"search_rv_{ref_id}"] = sha256_file(rv_tsv)

                ref_df = parse_uniprot_fasta(ref_fasta)
                t_df, r_df = classify_rbh_pair(
                    target_df=target_df,
                    ref_df=ref_df,
                    ref_id=ref_id,
                    fw_tsv=fw_tsv,
                    rv_tsv=rv_tsv,
                    coverage_min=cov_min,
                    ambiguity_ratio=amb_ratio,
                )

                counts = t_df["orthology_class"].value_counts().to_dict()
                orthology_summary[ref_id] = {str(k): int(v) for k, v in counts.items()}

                conn.executemany(
                    """
                    INSERT INTO orthologs (
                        species_id, accession, ref_species, ref_accession, ref_gene,
                        ref_description, bitscore, bitscore_2nd, pident, evalue,
                        coverage_min, orthology_class
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    [
                        (
                            species_id,
                            row.accession,
                            row.ref_species,
                            row.ref_accession,
                            row.ref_gene,
                            row.ref_description,
                            None if row.bitscore != row.bitscore else row.bitscore,
                            None if row.bitscore_2nd != row.bitscore_2nd else row.bitscore_2nd,
                            None if row.pident != row.pident else row.pident,
                            None if row.evalue != row.evalue else row.evalue,
                            None if row.coverage_min != row.coverage_min else row.coverage_min,
                            row.orthology_class,
                        )
                        for row in t_df.itertuples(index=False)
                    ],
                )

                conn.executemany(
                    """
                    INSERT INTO ref_hits (
                        species_id, ref_species, ref_accession, ref_gene, ref_description,
                        target_accession, bitscore, bitscore_2nd_in_target, pident, orthology_class
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    [
                        (
                            species_id,
                            row.ref_species,
                            row.ref_accession,
                            row.ref_gene,
                            row.ref_description,
                            row.target_accession,
                            None if row.bitscore != row.bitscore else row.bitscore,
                            None if row.bitscore_2nd_in_target != row.bitscore_2nd_in_target else row.bitscore_2nd_in_target,
                            None if row.pident != row.pident else row.pident,
                            row.orthology_class,
                        )
                        for row in r_df.itertuples(index=False)
                    ],
                )

            # Inserir eggNOG (Nível 3)
            if eggnog_records:
                conn.executemany(
                    """
                    INSERT OR REPLACE INTO eggnog_putative (
                        species_id, accession, seed_ortholog, evalue, score, max_annot_lvl,
                        cog_category, preferred_name, description, pfams, ec_number,
                        kegg_ko_putative, go_imported, go_terms_blocked_note
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    [
                        (
                            species_id,
                            rec["accession"],
                            rec["seed_ortholog"],
                            rec["evalue"],
                            rec["score"],
                            rec["max_annot_lvl"],
                            rec["cog_category"],
                            rec["preferred_name"],
                            rec["description"],
                            rec["pfams"],
                            rec["ec_number"],
                            rec["kegg_ko_putative"],
                            rec["go_imported"],
                            rec["go_terms_blocked_note"],
                        )
                        for rec in eggnog_records
                    ],
                )

            # Inserir InterPro congelados (Nível 4)
            if frozen_interpro_hits:
                conn.executemany(
                    """
                    INSERT OR IGNORE INTO deep_discovery (
                        species_id, accession, source, hit_id, hit_name, entry_type,
                        score_or_evalue, start_pos, end_pos, in_alphafold, is_prediction,
                        evidence_note, fetched_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    [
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
                        )
                        for h in frozen_interpro_hits
                    ],
                )

            # Construir índice FTS5 incluindo sinônimos completos (CaO19, orf19, CAALFM, SPBR, PADG)
            conn.execute(
                """
                INSERT INTO search_fts (
                    species_id, accession, locus_tag, gene_name, gene_synonyms, description,
                    pfam_ids, interpro_ids, eggnog_name, eggnog_desc, eggnog_pfams,
                    ref_genes, ref_descriptions
                )
                SELECT
                    p.species_id,
                    p.accession,
                    COALESCE(p.locus_tag, ''),
                    COALESCE(p.gene_name, ''),
                    COALESCE(p.gene_synonyms, ''),
                    COALESCE(p.description, ''),
                    COALESCE(p.pfam_ids, ''),
                    COALESCE(p.interpro_ids, ''),
                    COALESCE(e.preferred_name, ''),
                    COALESCE(e.description, ''),
                    COALESCE(e.pfams, ''),
                    COALESCE((
                        SELECT GROUP_CONCAT(o.ref_gene || ' ' || o.ref_accession, ' ')
                        FROM orthologs o
                        WHERE o.species_id = p.species_id AND o.accession = p.accession
                          AND o.orthology_class != 'sem hit'
                    ), ''),
                    COALESCE((
                        SELECT GROUP_CONCAT(o.ref_description, ' ')
                        FROM orthologs o
                        WHERE o.species_id = p.species_id AND o.accession = p.accession
                          AND o.orthology_class != 'sem hit'
                    ), '')
                FROM proteins p
                LEFT JOIN eggnog_putative e
                  ON e.species_id = p.species_id AND e.accession = p.accession
                WHERE p.species_id = ?
                """,
                (species_id,),
            )

            ui_examples = cfg.get("ui_examples") or [
                {"label": "ERG2", "query": "ERG2"},
                {"label": "RIM101", "query": "RIM101"},
                {"label": "OLE1", "query": "OLE1"},
                {"label": "peroxiredoxin", "query": "peroxiredoxin"},
            ]

            meta_items = {
                "package_version": __version__,
                "schema_version": str(cfg.get("schema_version", "0.4.0")),
                "build_timestamp_utc": now_iso,
                "python_version": platform.python_version(),
                "default_species_id": species_id,
                "orthology_method": ortho_cfg.get("method", ""),
                "orthology_coverage_min": str(cov_min),
                "orthology_ambiguity_ratio": str(amb_ratio),
                "eggnog_audit": json.dumps(eggnog_audit, ensure_ascii=False),
                "orthology_summary": json.dumps(orthology_summary, ensure_ascii=False),
                "input_sha256": json.dumps(input_hashes, ensure_ascii=False),
                "ui_examples": json.dumps(ui_examples, ensure_ascii=False),
                "license_notice": (
                    "Código GPL-3.0-or-later. Dados UniProt/AlphaFold DB sob CC BY 4.0; "
                    "InterPro/Pfam/InterPro-N sob termos EMBL-EBI. Nenhum arquivo KEGG redistribuído neste banco."
                ),
            }
            conn.executemany(
                "INSERT OR REPLACE INTO atlas_meta (key, value) VALUES (?, ?)",
                list(meta_items.items()),
            )
        # Deixa o dicionário em journal_mode=DELETE (arquivo único autocontido, seguro para ?mode=ro)
        conn.execute("PRAGMA journal_mode = DELETE;")
    finally:
        conn.close()

    shutil.move(str(tmp_db), str(out_path))
    db_sha = sha256_file(out_path)

    manifest = {
        "package_version": __version__,
        "schema_version": str(cfg.get("schema_version", "0.4.0")),
        "build_timestamp_utc": now_iso,
        "species_id": species_id,
        "output_db": out_path.name,
        "output_db_bytes": out_path.stat().st_size,
        "output_db_sha256": db_sha,
        "counts": {
            "proteins": len(target_df),
            "reviewed_swissprot": reviewed_count,
            "unreviewed_trembl": unreviewed_count,
            "uncharacterized": unchar_count,
            "with_transmembrane_helices": tm_prot_count,
            "aliases_indexed": len(alias_rows),
            "eggnog_annotated": len(eggnog_records),
            "frozen_interpro_hits": len(frozen_interpro_hits),
        },
        "eggnog_audit": eggnog_audit,
        "orthology_summary": orthology_summary,
        "input_sha256": input_hashes,
    }
    per_db_manifest = out_path.parent / f"{out_path.stem}_manifesto.json"
    with open(per_db_manifest, "w", encoding="utf-8") as fh:
        json.dump(manifest, fh, indent=2, ensure_ascii=False)

    return manifest


def main(argv: List[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Constrói o banco SQLite (dicionário somente leitura) do Dicionário de Ortologia.")
    parser.add_argument("--config", required=True, help="Caminho para o manifesto YAML da espécie.")
    parser.add_argument("--out", required=True, help="Caminho de saída do arquivo .sqlite.")
    parser.add_argument("--workspace-root", default=None, help="Raiz opcional do workspace de insumos.")
    args = parser.parse_args(argv)

    manifest = build_atlas(args.config, args.out, args.workspace_root)
    c = manifest["counts"]
    print(f"[OK] Banco gerado: {args.out} ({manifest['output_db_bytes'] / 1e6:.2f} MB)")
    print(
        f"     Proteínas: {c['proteins']} (reviewed={c['reviewed_swissprot']}, unreviewed={c['unreviewed_trembl']}, "
        f"unchar={c['uncharacterized']}, TM>=1={c['with_transmembrane_helices']}, aliases={c['aliases_indexed']})"
    )
    print(f"     eggNOG putativo: {c['eggnog_annotated']} (excluded_taxa verificado: {manifest['eggnog_audit'].get('excluded_taxa_verified_in_header')})")
    print(f"     SHA-256 DB: {manifest['output_db_sha256'][:16]}...")
    return 0


if __name__ == "__main__":
    sys.exit(main())
