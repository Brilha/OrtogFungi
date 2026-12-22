"""Serviço de consulta instantânea (dicionário RO + projetos.sqlite RW), Cartão de 4 Níveis e Comparação."""

from __future__ import annotations

import json
import math
import re
import sqlite3
from pathlib import Path
from typing import Any, Dict, List, Optional

from ..builder.schema import open_dict_and_projects

NO_EXPERIMENT_SENTINEL = "__none__"


def _default_species(conn: sqlite3.Connection, species_id: Optional[str]) -> str:
    if species_id:
        return species_id
    row = conn.execute("SELECT value FROM atlas_meta WHERE key = 'default_species_id'").fetchone()
    if row:
        return str(row["value"])
    sp = conn.execute("SELECT species_id FROM species_catalog LIMIT 1").fetchone()
    return str(sp["species_id"]) if sp else "Pb18"


def _has_table(conn: sqlite3.Connection, table_name: str) -> bool:
    return (
        conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name = ?",
            (table_name,),
        ).fetchone()
        is not None
    )


def _fts_sanitize(q: str) -> str:
    """Converte uma consulta livre do usuário em expressão segura para FTS5."""
    tokens = re.findall(r"[A-Za-z0-9_.\-:]+", q.strip())
    if not tokens:
        return ""
    return " AND ".join(f'"{t}"*' for t in tokens[:8])


def _pearson_r(xs: List[float], ys: List[float]) -> Optional[float]:
    n = len(xs)
    if n < 3:
        return None
    mx = sum(xs) / n
    my = sum(ys) / n
    vx = sum((x - mx) ** 2 for x in xs)
    vy = sum((y - my) ** 2 for y in ys)
    if vx <= 0 or vy <= 0:
        return None
    cov = sum((x - mx) * (y - my) for x, y in zip(xs, ys))
    return round(cov / math.sqrt(vx * vy), 4)


def get_overview(
    db_path: str | Path,
    species_id: Optional[str] = None,
    projects_db_path: Optional[str | Path] = None,
) -> Dict[str, Any]:
    """Retorna metadados, estatísticas (incluindo reviewed/unreviewed), exemplos e experimentos em projetos.sqlite."""
    conn = open_dict_and_projects(db_path, projects_db_path)
    try:
        sp_id = _default_species(conn, species_id)
        meta_rows = conn.execute("SELECT key, value FROM atlas_meta").fetchall()
        meta: Dict[str, Any] = {}
        for r in meta_rows:
            k, v = r["key"], r["value"]
            if k in ("eggnog_audit", "orthology_summary", "input_sha256", "ui_examples"):
                try:
                    meta[k] = json.loads(v)
                except Exception:
                    meta[k] = v
            else:
                meta[k] = v

        species_list = [
            dict(r) for r in conn.execute("SELECT * FROM species_catalog ORDER BY species_id").fetchall()
        ]
        refs = [
            dict(r)
            for r in conn.execute(
                "SELECT * FROM reference_species WHERE species_id = ? ORDER BY display_order",
                (sp_id,),
            ).fetchall()
        ]
        stats_row = conn.execute(
            """
            SELECT
                COUNT(*) AS total_proteins,
                SUM(CASE WHEN review_status = 'reviewed' THEN 1 ELSE 0 END) AS reviewed_count,
                SUM(CASE WHEN review_status != 'reviewed' THEN 1 ELSE 0 END) AS unreviewed_count,
                SUM(is_uncharacterized) AS uncharacterized_count,
                SUM(CASE WHEN tm_count >= 1 THEN 1 ELSE 0 END) AS tm_count_proteins,
                SUM(CASE WHEN has_signal_peptide = 1 THEN 1 ELSE 0 END) AS signal_peptide_proteins,
                SUM(CASE WHEN go_uniprot_count > 0 THEN 1 ELSE 0 END) AS with_go_uniprot
            FROM proteins
            WHERE species_id = ?
            """,
            (sp_id,),
        ).fetchone()

        eggnog_rescue = conn.execute(
            """
            SELECT COUNT(*) AS rescued
            FROM proteins p
            JOIN eggnog_putative e ON e.species_id = p.species_id AND e.accession = p.accession
            WHERE p.species_id = ? AND p.is_uncharacterized = 1
              AND (e.preferred_name != '' OR e.description != '' OR e.pfams != '')
            """,
            (sp_id,),
        ).fetchone()

        deep_count = conn.execute(
            """
            SELECT COUNT(DISTINCT accession) AS n_prots, COUNT(*) AS n_hits
            FROM (
                SELECT accession, source, hit_id, start_pos, end_pos FROM deep_discovery WHERE species_id = ?
                UNION
                SELECT accession, source, hit_id, start_pos, end_pos FROM proj.user_deep_discovery WHERE species_id = ?
            )
            """,
            (sp_id, sp_id),
        ).fetchone()

        ortho_rows = conn.execute(
            """
            SELECT ref_species, orthology_class, COUNT(*) AS n
            FROM orthologs
            WHERE species_id = ?
            GROUP BY ref_species, orthology_class
            """,
            (sp_id,),
        ).fetchall()
        ortho_matrix: Dict[str, Dict[str, int]] = {}
        for r in ortho_rows:
            ortho_matrix.setdefault(r["ref_species"], {})[r["orthology_class"]] = int(r["n"])

        exps = []
        for r in conn.execute(
            """
            SELECT e.*,
                   (SELECT COUNT(DISTINCT accession) FROM proj.experiment_values v WHERE v.exp_id = e.exp_id) AS n_proteins
            FROM proj.experiments e
            WHERE e.species_id = ?
            ORDER BY e.loaded_at DESC
            """,
            (sp_id,),
        ).fetchall():
            ed = dict(r)
            layer_rows = conn.execute(
                "SELECT DISTINCT layer FROM proj.experiment_values WHERE exp_id = ? ORDER BY layer",
                (ed["exp_id"],),
            ).fetchall()
            layers = [str(lr["layer"]) for lr in layer_rows]
            primary = ed.get("primary_layer") or ""
            if primary in layers:
                layers = [primary] + [l for l in layers if l != primary]
            ed["layers"] = layers
            ls_rows = conn.execute(
                """
                SELECT layer, filename, sheet_name, source_label, source_sha256, loaded_at
                FROM proj.experiment_layer_sources
                WHERE exp_id = ?
                """,
                (ed["exp_id"],),
            ).fetchall()
            ed["layer_sources"] = {str(lr["layer"]): dict(lr) for lr in ls_rows}
            exps.append(ed)

        ui_examples = meta.get("ui_examples")
        if not isinstance(ui_examples, list):
            ui_examples = [
                {"label": "ERG2", "query": "ERG2"},
                {"label": "RIM101", "query": "RIM101"},
                {"label": "peroxiredoxin", "query": "peroxiredoxin"},
            ]

        return {
            "species_id": sp_id,
            "species_catalog": species_list,
            "references": refs,
            "ui_examples": ui_examples,
            "stats": {
                **dict(stats_row),
                "uncharacterized_rescued_eggnog": int(eggnog_rescue["rescued"]),
                "deep_discovery_proteins": int(deep_count["n_prots"]),
                "deep_discovery_hits": int(deep_count["n_hits"]),
            },
            "orthology_matrix": ortho_matrix,
            "experiments": exps,
            "meta": meta,
        }
    finally:
        conn.close()


def search_proteins(
    db_path: str | Path,
    q: str = "",
    species_id: Optional[str] = None,
    only_uncharacterized: bool = False,
    only_tm: bool = False,
    only_significant: bool = False,
    no_yeast_hit: bool = False,
    exp_id: Optional[str] = None,
    layer: Optional[str] = None,
    limit: int = 60,
    projects_db_path: Optional[str | Path] = None,
) -> Dict[str, Any]:
    """Busca universal (alvo + aliases UniProt/Candida + referências + FTS5) lendo projetos de projetos.sqlite."""
    conn = open_dict_and_projects(db_path, projects_db_path)
    try:
        sp_id = _default_species(conn, species_id)
        term = (q or "").strip()
        ref_matches: List[Dict[str, Any]] = []
        candidate_accs: Optional[List[str]] = None

        dictionary_only = exp_id == NO_EXPERIMENT_SENTINEL
        active_exp_id: Optional[str] = None
        active_layer: Optional[str] = None

        if not dictionary_only:
            if not exp_id:
                first_exp = conn.execute(
                    "SELECT exp_id, primary_layer FROM proj.experiments WHERE species_id = ? ORDER BY loaded_at DESC LIMIT 1",
                    (sp_id,),
                ).fetchone()
                if first_exp:
                    active_exp_id = str(first_exp["exp_id"])
                    active_layer = layer or str(first_exp["primary_layer"] or "")
            else:
                active_exp_id = exp_id
                active_layer = layer or ""

            if active_exp_id:
                avail_layers = [
                    str(r["layer"])
                    for r in conn.execute(
                        "SELECT DISTINCT layer FROM proj.experiment_values WHERE exp_id = ? ORDER BY layer",
                        (active_exp_id,),
                    ).fetchall()
                ]
                if avail_layers and active_layer not in avail_layers:
                    exp_row = conn.execute(
                        "SELECT primary_layer FROM proj.experiments WHERE exp_id = ?", (active_exp_id,)
                    ).fetchone()
                    pref = str(exp_row["primary_layer"]) if exp_row and exp_row["primary_layer"] else ""
                    active_layer = pref if pref in avail_layers else avail_layers[0]

        if term:
            seen: List[str] = []
            seen_set = set()

            def _add(acc: str) -> None:
                if acc and acc not in seen_set:
                    seen_set.add(acc)
                    seen.append(acc)

            for r in conn.execute(
                """
                SELECT accession FROM proteins
                WHERE species_id = ?
                  AND (accession = ? COLLATE NOCASE
                       OR locus_tag = ? COLLATE NOCASE
                       OR gene_name = ? COLLATE NOCASE)
                """,
                (sp_id, term, term, term),
            ).fetchall():
                _add(r["accession"])

            if _has_table(conn, "protein_aliases"):
                for r in conn.execute(
                    """
                    SELECT accession FROM protein_aliases
                    WHERE species_id = ? AND alias = ? COLLATE NOCASE
                    """,
                    (sp_id, term),
                ).fetchall():
                    _add(r["accession"])

            # Nível 2 (Ortologia RBH): prioridade estrita sobre palpites do Nível 3 (eggNOG)
            ref_rows = conn.execute(
                """
                SELECT rh.*, rs.short_code
                FROM ref_hits rh
                LEFT JOIN reference_species rs
                  ON rs.species_id = rh.species_id AND rs.ref_species = rh.ref_species
                WHERE rh.species_id = ?
                  AND (rh.ref_gene = ? COLLATE NOCASE OR rh.ref_accession = ? COLLATE NOCASE)
                ORDER BY
                  CASE rh.orthology_class
                    WHEN '1:1' THEN 1
                    WHEN '1:1 parcial' THEN 2
                    WHEN 'ambíguo' THEN 3
                    WHEN 'família' THEN 4
                    ELSE 5
                  END,
                  rh.bitscore DESC,
                  rs.display_order
                LIMIT 40
                """,
                (sp_id, term, term),
            ).fetchall()
            for r in ref_rows:
                ref_matches.append(dict(r))
                if r["target_accession"]:
                    _add(r["target_accession"])

            # Nível 3 (eggNOG putativo): somente APÓS Nível 1 e Nível 2
            for r in conn.execute(
                """
                SELECT accession FROM eggnog_putative
                WHERE species_id = ? AND preferred_name = ? COLLATE NOCASE
                ORDER BY score DESC
                """,
                (sp_id, term),
            ).fetchall():
                _add(r["accession"])

            fts_expr = _fts_sanitize(term)
            if fts_expr:
                try:
                    fts_rows = conn.execute(
                        """
                        SELECT accession FROM search_fts
                        WHERE species_id = ? AND search_fts MATCH ?
                        ORDER BY rank
                        LIMIT 250
                        """,
                        (sp_id, fts_expr),
                    ).fetchall()
                    for r in fts_rows:
                        _add(r["accession"])
                except sqlite3.OperationalError:
                    like = f"%{term}%"
                    for r in conn.execute(
                        """
                        SELECT accession FROM proteins
                        WHERE species_id = ?
                          AND (accession LIKE ? OR locus_tag LIKE ? OR description LIKE ? OR pfam_ids LIKE ?)
                        LIMIT 250
                        """,
                        (sp_id, like, like, like, like),
                    ).fetchall():
                        _add(r["accession"])

            candidate_accs = seen

        where = ["p.species_id = ?"]
        params: List[Any] = [sp_id]

        if candidate_accs is not None:
            if not candidate_accs:
                return {
                    "species_id": sp_id,
                    "query": term,
                    "exp_id": active_exp_id,
                    "layer": active_layer,
                    "total": 0,
                    "ref_matches": ref_matches,
                    "results": [],
                }
            placeholders = ",".join("?" for _ in candidate_accs)
            where.append(f"p.accession IN ({placeholders})")
            params.extend(candidate_accs)

        if only_uncharacterized:
            where.append("p.is_uncharacterized = 1")
        if only_tm:
            where.append("p.tm_count >= 1")
        if no_yeast_hit:
            where.append(
                """
                NOT EXISTS (
                    SELECT 1 FROM orthologs oy
                    WHERE oy.species_id = p.species_id AND oy.accession = p.accession
                      AND oy.ref_species IN ('Scerevisiae', 'Calbicans')
                      AND oy.orthology_class != 'sem hit'
                )
                """
            )

        join_exp = ""
        params_join: List[Any] = []
        exp_select = """
            NULL AS exp_logfc, NULL AS exp_adjp, NULL AS exp_status,
            NULL AS exp_n_prec, NULL AS exp_layer_used
        """
        if active_exp_id:
            if active_layer:
                join_exp = """
                    LEFT JOIN proj.experiment_values ev
                      ON ev.exp_id = ? AND ev.accession = p.accession AND ev.layer = ?
                """
                params_join = [active_exp_id, active_layer]
            else:
                join_exp = """
                    LEFT JOIN proj.experiment_values ev
                      ON ev.exp_id = ? AND ev.accession = p.accession
                """
                params_join = [active_exp_id]
            exp_select = """
                ev.logfc AS exp_logfc, ev.adj_p AS exp_adjp, ev.status AS exp_status,
                ev.n_precursors AS exp_n_prec, ev.layer AS exp_layer_used
            """
            if only_significant:
                where.append("ev.status IN ('Increased', 'Decreased', 'Up', 'Down', 'Significant')")

        sql = f"""
            SELECT
                p.accession, p.review_status, p.locus_tag, p.gene_name, p.description, p.length,
                p.is_uncharacterized, p.tm_count, p.has_signal_peptide, p.pfam_ids,
                p.go_uniprot_count,
                e.preferred_name AS eggnog_name, e.description AS eggnog_desc, e.cog_category,
                (SELECT COUNT(*) FROM orthologs o
                 WHERE o.species_id = p.species_id AND o.accession = p.accession
                   AND o.orthology_class = '1:1') AS n_ortho_1to1,
                (SELECT COUNT(*) FROM (
                    SELECT source, hit_id, start_pos, end_pos FROM deep_discovery d
                    WHERE d.species_id = p.species_id AND d.accession = p.accession
                    UNION
                    SELECT source, hit_id, start_pos, end_pos FROM proj.user_deep_discovery u
                    WHERE u.species_id = p.species_id AND u.accession = p.accession
                )) AS n_deep_hits,
                {exp_select}
            FROM proteins p
            LEFT JOIN eggnog_putative e
              ON e.species_id = p.species_id AND e.accession = p.accession
            {join_exp}
            WHERE {' AND '.join(where)}
        """

        rows = conn.execute(sql, params_join + params).fetchall()
        items = [dict(r) for r in rows]

        if candidate_accs is not None:
            order_map = {acc: i for i, acc in enumerate(candidate_accs)}
            items.sort(key=lambda x: order_map.get(x["accession"], 10**9))
        else:
            items.sort(
                key=lambda x: (
                    0 if x.get("exp_logfc") is not None else 1,
                    -(abs(x["exp_logfc"]) if x.get("exp_logfc") is not None else -1.0),
                    x["accession"],
                )
            )

        total = len(items)
        items = items[: max(1, min(limit, 500))]

        if items:
            accs = [it["accession"] for it in items]
            ph = ",".join("?" for _ in accs)
            o_rows = conn.execute(
                f"""
                SELECT o.accession, o.ref_species, rs.short_code, o.ref_gene, o.orthology_class
                FROM orthologs o
                JOIN reference_species rs
                  ON rs.species_id = o.species_id AND rs.ref_species = o.ref_species
                WHERE o.species_id = ? AND o.accession IN ({ph})
                ORDER BY rs.display_order
                """,
                [sp_id] + accs,
            ).fetchall()
            by_acc: Dict[str, List[Dict[str, Any]]] = {}
            for r in o_rows:
                by_acc.setdefault(r["accession"], []).append(dict(r))
            for it in items:
                it["ortholog_badges"] = by_acc.get(it["accession"], [])

        return {
            "species_id": sp_id,
            "query": term,
            "exp_id": active_exp_id,
            "layer": active_layer,
            "total": total,
            "ref_matches": ref_matches,
            "results": items,
        }
    finally:
        conn.close()


def get_protein_detail(
    db_path: str | Path,
    accession: str,
    species_id: Optional[str] = None,
    projects_db_path: Optional[str | Path] = None,
) -> Optional[Dict[str, Any]]:
    """Monta o Cartão Completo da Proteína nos 4 Níveis (aceitando acesso, locus tag ou alias UniProt/Candida)."""
    conn = open_dict_and_projects(db_path, projects_db_path)
    try:
        sp_id = _default_species(conn, species_id)
        key = accession.strip()
        p_row = conn.execute(
            """
            SELECT * FROM proteins
            WHERE species_id = ?
              AND (accession = ? COLLATE NOCASE OR locus_tag = ? COLLATE NOCASE OR gene_name = ? COLLATE NOCASE)
            LIMIT 1
            """,
            (sp_id, key, key, key),
        ).fetchone()
        if not p_row and _has_table(conn, "protein_aliases"):
            al_row = conn.execute(
                "SELECT accession FROM protein_aliases WHERE species_id = ? AND alias = ? COLLATE NOCASE LIMIT 1",
                (sp_id, key),
            ).fetchone()
            if al_row:
                p_row = conn.execute(
                    "SELECT * FROM proteins WHERE species_id = ? AND accession = ?",
                    (sp_id, al_row["accession"]),
                ).fetchone()
        if not p_row:
            return None

        prot = dict(p_row)
        acc = prot["accession"]
        review_status = prot.get("review_status") or "unreviewed"
        if review_status not in ("reviewed", "unreviewed"):
            review_status = "unreviewed"
        prot["review_status"] = review_status
        prot["go_uniprot"] = json.loads(prot.pop("go_uniprot_json") or "[]")
        prot["pfam_list"] = [x for x in (prot.get("pfam_ids") or "").split(";") if x]
        prot["interpro_list"] = [x for x in (prot.get("interpro_ids") or "").split(";") if x]
        prot["aliases"] = [x for x in (prot.get("gene_synonyms") or "").split() if x]

        orthos = [
            dict(r)
            for r in conn.execute(
                """
                SELECT o.*, rs.short_code, rs.scientific_name, rs.strain
                FROM orthologs o
                JOIN reference_species rs
                  ON rs.species_id = o.species_id AND rs.ref_species = o.ref_species
                WHERE o.species_id = ? AND o.accession = ?
                ORDER BY rs.display_order
                """,
                (sp_id, acc),
            ).fetchall()
        ]
        for o in orthos:
            b1, b2 = o.get("bitscore"), o.get("bitscore_2nd")
            o["second_hit_ratio"] = round(b2 / b1, 3) if (b1 and b2) else None

        egg_row = conn.execute(
            "SELECT * FROM eggnog_putative WHERE species_id = ? AND accession = ?",
            (sp_id, acc),
        ).fetchone()
        eggnog = dict(egg_row) if egg_row else None

        deep_hits = [
            dict(r)
            for r in conn.execute(
                """
                SELECT species_id, accession, source, hit_id, hit_name, entry_type,
                       score_or_evalue, start_pos, end_pos, in_alphafold, is_prediction,
                       evidence_note, fetched_at
                FROM deep_discovery
                WHERE species_id = ? AND accession = ?
                UNION
                SELECT species_id, accession, source, hit_id, hit_name, entry_type,
                       score_or_evalue, start_pos, end_pos, in_alphafold, is_prediction,
                       evidence_note, fetched_at
                FROM proj.user_deep_discovery
                WHERE species_id = ? AND accession = ?
                ORDER BY is_prediction DESC, source, start_pos
                """,
                (sp_id, acc, sp_id, acc),
            ).fetchall()
        ]

        exp_rows = [
            dict(r)
            for r in conn.execute(
                """
                SELECT ev.*, e.project_name, e.name AS exp_name,
                       e.condition_test, e.condition_control, e.contrast_label,
                       e.assay_type, e.primary_layer, e.secondary_layer, e.confounds_note,
                       COALESCE(ls.source_label, e.source_name, '') AS layer_source_label,
                       COALESCE(ls.filename, '') AS layer_filename,
                       COALESCE(ls.sheet_name, '') AS layer_sheet_name
                FROM proj.experiment_values ev
                JOIN proj.experiments e ON e.exp_id = ev.exp_id
                LEFT JOIN proj.experiment_layer_sources ls
                  ON ls.exp_id = ev.exp_id AND ls.layer = ev.layer
                WHERE ev.accession = ? AND e.species_id = ?
                ORDER BY e.loaded_at DESC, ev.layer
                """,
                (acc, sp_id),
            ).fetchall()
        ]

        alerts: List[Dict[str, str]] = []
        if prot["tm_count"] >= 1:
            alerts.append(
                {
                    "level": "warning",
                    "code": "TM_MEMBRANE_PENALTY",
                    "title": f"Proteína integral de membrana ({prot['tm_count']} hélice(s) TM)",
                    "message": (
                        "Em proteômica de extração total, proteínas com hélices transmembrana podem apresentar "
                        "recuperação diferencial entre condições (especialmente quando a parede ou a composição "
                        "lipídica mudam). Avalie quedas moderadas com cautela e contraste com subunidades solúveis."
                    ),
                }
            )

        ambiguous_refs = [o["short_code"] for o in orthos if o["orthology_class"] in ("ambíguo", "família")]
        if ambiguous_refs:
            alerts.append(
                {
                    "level": "info",
                    "code": "PARALOG_OR_FAMILY",
                    "title": f"Relação não-1:1 / parálogo próximo em: {', '.join(ambiguous_refs)}",
                    "message": (
                        "Verifique a razão 2º/1º bitscore antes de transferir nome de gene ou função "
                        "a partir dessas espécies (risco de confundir parálogos ou homônimos)."
                    ),
                }
            )

        for ev in exp_rows:
            if ev.get("p_value_type") == "nominal_unadjusted":
                alerts.append(
                    {
                        "level": "warning",
                        "code": "UNADJUSTED_PVALUE",
                        "title": f"p-valor nominal (não ajustado) em {ev['exp_name']} ({ev['layer']})",
                        "message": (
                            "Esta camada foi importada com p-valor nominal (ex.: -Log p-value do Perseus) "
                            "e não com p-valor ajustado para múltiplos testes (FDR/q-value/padj). Interprete com cautela."
                        ),
                    }
                )
            n_prec = ev.get("n_precursors")
            if n_prec is not None and n_prec <= 2:
                alerts.append(
                    {
                        "level": "warning",
                        "code": "LOW_PRECURSORS",
                        "title": f"Baixa confiança quantitativa em {ev['exp_name']} ({ev['layer']}): {n_prec} precursor(es)/peptídeo(s)",
                        "message": (
                            "Quantificações baseadas em <= 2 precursores/peptídeos possuem maior incerteza; "
                            "interprete com prioridade presença/detecção e não a magnitude isolada do fold change."
                        ),
                    }
                )
            d1, d2 = ev.get("detec_g1"), ev.get("detec_g2")
            if (d1 is not None and d2 is not None) and ((d1 == 0 and d2 >= 3) or (d2 == 0 and d1 >= 3)):
                alerts.append(
                    {
                        "level": "info",
                        "code": "ON_OFF_DETECTION",
                        "title": f"Padrão on/off em {ev['exp_name']} ({ev['layer']}): {d1} vs {d2} réplicas",
                        "message": "Interprete como diferença de detecção entre grupos, sem exagerar a magnitude numérica.",
                    }
                )

        if prot["is_uncharacterized"] and all(o["orthology_class"] == "sem hit" for o in orthos):
            alerts.append(
                {
                    "level": "info",
                    "code": "ORPHAN_CANDIDATE",
                    "title": "Sem hit por sequência nas referências (candidata ao Nível 4)",
                    "message": (
                        "Ausência de hit no alinhamento por sequência não prova ausência do gene em outros fungos "
                        "(proteínas desordenadas ou divergentes escapam do BLAST). Use InterPro-N ou Foldseek 3D no Nível 4."
                    ),
                }
            )

        return {
            "species_id": sp_id,
            "accession": acc,
            "level1_reference": prot,
            "level2_orthologs": orthos,
            "level3_eggnog": eggnog,
            "level4_discovery": {
                "hits": deep_hits,
                "external_links": {
                    "uniprot": f"https://www.uniprot.org/uniprotkb/{acc}/entry",
                    "interpro": f"https://www.ebi.ac.uk/interpro/protein/{review_status}/{acc}/",
                    "alphafold": f"https://alphafold.ebi.ac.uk/entry/{acc}",
                    "foldseek": "https://search.foldseek.com/search",
                },
            },
            "experiments": exp_rows,
            "alerts": alerts,
        }
    finally:
        conn.close()


def compare_experiments(
    db_path: str | Path,
    exp_a: str,
    layer_a: str,
    exp_b: str,
    layer_b: str,
    species_id: Optional[str] = None,
    q: str = "",
    only_uncharacterized: bool = False,
    only_tm: bool = False,
    only_shared: bool = False,
    only_inversions: bool = False,
    only_discordant_or_sig: bool = False,
    min_abs_logfc: float = 0.0,
    limit: int = 250,
    projects_db_path: Optional[str | Path] = None,
) -> Dict[str, Any]:
    """Compara dois experimentos/camadas em projetos.sqlite lado a lado com filtros completos, Pearson r e scatter."""
    conn = open_dict_and_projects(db_path, projects_db_path)
    try:
        sp_id = _default_species(conn, species_id)
        term = (q or "").strip().lower()

        where = ["p.species_id = ?", "(a.accession IS NOT NULL OR b.accession IS NOT NULL)"]
        params: List[Any] = [exp_a, layer_a, exp_b, layer_b, sp_id]

        if only_uncharacterized:
            where.append("p.is_uncharacterized = 1")
        if only_tm:
            where.append("p.tm_count >= 1")
        if only_shared:
            where.append("a.logfc IS NOT NULL AND b.logfc IS NOT NULL")
        if term:
            like = f"%{term}%"
            where.append(
                "(LOWER(p.accession) LIKE ? OR LOWER(COALESCE(p.locus_tag,'')) LIKE ? "
                "OR LOWER(COALESCE(p.gene_synonyms,'')) LIKE ? "
                "OR LOWER(COALESCE(p.description,'')) LIKE ? OR LOWER(COALESCE(e.preferred_name,'')) LIKE ?)"
            )
            params.extend([like, like, like, like, like])

        rows = conn.execute(
            f"""
            SELECT
                p.accession, p.locus_tag, p.gene_name, p.description, p.is_uncharacterized, p.tm_count,
                e.preferred_name AS eggnog_name,
                a.logfc AS logfc_a, a.adj_p AS adjp_a, a.status AS status_a, a.n_precursors AS nprec_a,
                b.logfc AS logfc_b, b.adj_p AS adjp_b, b.status AS status_b, b.n_precursors AS nprec_b
            FROM proteins p
            LEFT JOIN eggnog_putative e
              ON e.species_id = p.species_id AND e.accession = p.accession
            LEFT JOIN proj.experiment_values a
              ON a.exp_id = ? AND a.layer = ? AND a.accession = p.accession
            LEFT JOIN proj.experiment_values b
              ON b.exp_id = ? AND b.layer = ? AND b.accession = p.accession
            WHERE {' AND '.join(where)}
            """,
            params,
        ).fetchall()

        sig_set = {"Increased", "Decreased", "Up", "Down", "Significant"}
        items: List[Dict[str, Any]] = []
        scatter_points: List[Dict[str, Any]] = []
        shared_xs: List[float] = []
        shared_ys: List[float] = []
        same_sign = 0
        inversions = 0

        for r in rows:
            d = dict(r)
            la, lb = d["logfc_a"], d["logfc_b"]
            sa = (d["status_a"] or "") in sig_set
            sb = (d["status_b"] or "") in sig_set
            is_inv = False
            if la is not None and lb is not None:
                shared_xs.append(float(la))
                shared_ys.append(float(lb))
                if (la >= 0 and lb >= 0) or (la < 0 and lb < 0):
                    same_sign += 1
                elif sa and sb:
                    inversions += 1
                    is_inv = True
                scatter_points.append(
                    {
                        "accession": d["accession"],
                        "label": d["eggnog_name"] or d["locus_tag"] or d["accession"],
                        "x": round(float(la), 3),
                        "y": round(float(lb), 3),
                        "sig_a": sa,
                        "sig_b": sb,
                        "is_inversion": is_inv,
                        "tm": int(d["tm_count"] or 0),
                    }
                )
            d["is_inversion"] = is_inv
            d["delta_logfc"] = round(float(la) - float(lb), 3) if (la is not None and lb is not None) else None

            if min_abs_logfc > 0:
                max_fc = max(abs(la) if la is not None else 0.0, abs(lb) if lb is not None else 0.0)
                if max_fc < min_abs_logfc:
                    continue
            if only_inversions and not is_inv:
                continue
            if only_discordant_or_sig and not (sa or sb or is_inv):
                continue
            items.append(d)

        items.sort(
            key=lambda x: (
                0 if x["is_inversion"] else 1,
                -(max(abs(x["logfc_a"] or 0.0), abs(x["logfc_b"] or 0.0))),
            )
        )
        shared_n = len(shared_xs)
        meta_a_row = conn.execute(
            "SELECT exp_id, project_name, name, condition_test, condition_control, contrast_label FROM proj.experiments WHERE exp_id = ?",
            (exp_a,),
        ).fetchone()
        meta_b_row = conn.execute(
            "SELECT exp_id, project_name, name, condition_test, condition_control, contrast_label FROM proj.experiments WHERE exp_id = ?",
            (exp_b,),
        ).fetchone()
        return {
            "species_id": sp_id,
            "pair": {
                "exp_a": exp_a,
                "layer_a": layer_a,
                "meta_a": dict(meta_a_row) if meta_a_row else {"exp_id": exp_a, "name": exp_a, "contrast_label": exp_a},
                "exp_b": exp_b,
                "layer_b": layer_b,
                "meta_b": dict(meta_b_row) if meta_b_row else {"exp_id": exp_b, "name": exp_b, "contrast_label": exp_b},
            },
            "summary": {
                "total_filtered": len(items),
                "total_union": len(rows),
                "shared_quantified": shared_n,
                "same_direction_pct": round(100.0 * same_sign / shared_n, 2) if shared_n else 0.0,
                "pearson_r": _pearson_r(shared_xs, shared_ys),
                "significant_inversions": inversions,
            },
            "scatter_points": scatter_points,
            "rows": items[: max(1, min(limit, 500))],
        }
    finally:
        conn.close()


def compare_matrix(
    db_path: str | Path,
    species_id: Optional[str] = None,
    max_tracks: int = 12,
    projects_db_path: Optional[str | Path] = None,
) -> Dict[str, Any]:
    """Calcula matriz de correlação de Pearson (r) entre todas as combinações (contraste, camada) em projetos.sqlite."""
    conn = open_dict_and_projects(db_path, projects_db_path)
    try:
        sp_id = _default_species(conn, species_id)
        track_rows = conn.execute(
            """
            SELECT DISTINCT e.exp_id, e.project_name, e.name, e.contrast_label,
                            e.condition_test, e.condition_control, ev.layer, e.loaded_at
            FROM proj.experiments e
            JOIN proj.experiment_values ev ON ev.exp_id = e.exp_id
            WHERE e.species_id = ? AND ev.logfc IS NOT NULL
            ORDER BY e.loaded_at DESC, ev.layer
            LIMIT ?
            """,
            (sp_id, max_tracks),
        ).fetchall()

        tracks = []
        values_by_track: List[Dict[str, tuple[float, bool]]] = []
        for r in track_rows:
            d = dict(r)
            label_base = d["contrast_label"] or d["name"]
            d["track_label"] = f"{label_base} [{d['layer']}]"
            tracks.append(d)

            vmap: Dict[str, tuple[float, bool]] = {}
            for vr in conn.execute(
                "SELECT accession, logfc, status FROM proj.experiment_values WHERE exp_id = ? AND layer = ? AND logfc IS NOT NULL",
                (d["exp_id"], d["layer"]),
            ).fetchall():
                st = vr["status"] or ""
                is_sig = st in ("Increased", "Decreased", "Up", "Down", "Significant")
                vmap[str(vr["accession"])] = (float(vr["logfc"]), is_sig)
            values_by_track.append(vmap)

        matrix: List[List[Dict[str, Any]]] = []
        for i in range(len(tracks)):
            row_cells = []
            vi = values_by_track[i]
            for j in range(len(tracks)):
                vj = values_by_track[j]
                if i == j:
                    row_cells.append(
                        {
                            "shared_n": len(vi),
                            "pearson_r": 1.0 if len(vi) >= 3 else None,
                            "same_direction_pct": 100.0 if vi else 0.0,
                            "significant_inversions": 0,
                        }
                    )
                    continue
                shared_keys = vi.keys() & vj.keys()
                xs, ys = [], []
                same, inv = 0, 0
                for k in shared_keys:
                    la, sa = vi[k]
                    lb, sb = vj[k]
                    xs.append(la)
                    ys.append(lb)
                    if (la >= 0 and lb >= 0) or (la < 0 and lb < 0):
                        same += 1
                    elif sa and sb:
                        inv += 1
                n = len(xs)
                row_cells.append(
                    {
                        "shared_n": n,
                        "pearson_r": _pearson_r(xs, ys),
                        "same_direction_pct": round(100.0 * same / n, 1) if n else 0.0,
                        "significant_inversions": inv,
                    }
                )
            matrix.append(row_cells)

        return {"species_id": sp_id, "tracks": tracks, "matrix": matrix}
    finally:
        conn.close()
