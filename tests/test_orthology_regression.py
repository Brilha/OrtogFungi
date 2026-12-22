"""Regressão 100% Pb18 (quando pasta legada existe) + sanidade filogenética portátil das 3 espécies v1.0."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pandas as pd
import pytest

from dicionario_ortologia.builder.schema import open_dict_readonly

PILOT_ROOT = Path(__file__).resolve().parents[1]
WS_ROOT = PILOT_ROOT.parents[1] if len(PILOT_ROOT.parents) > 1 else PILOT_ROOT
DATA_DIR = PILOT_ROOT / "data"

PB18_DB = DATA_DIR / "pb18_dicionario_v1.0.sqlite"
SB5110_DB = DATA_DIR / "sb5110_dicionario_v1.0.sqlite"
CALB_DB = DATA_DIR / "calbicans_dicionario_v1.0.sqlite"

LEGACY_PBC = WS_ROOT / "analises_exploratorias" / "20261207_ortologia_referencias" / "saida" / "pb18_centrico.tsv"
LEGACY_RESUMO = WS_ROOT / "analises_exploratorias" / "20261207_ortologia_referencias" / "saida" / "resumo.tsv"

PB18_REFS = ["Hcapsulatum", "Anidulans", "Afumigatus", "Cneoformans", "Scerevisiae", "Calbicans"]


NO_DBS_REASON = "Bancos *.sqlite ausentes em data/ — baixe a Release (abrir_dicionario.py ou scripts/baixar_bancos.py)."


@pytest.mark.skipif(
    not LEGACY_PBC.exists() or not PB18_DB.exists(),
    reason="Arquivos legados ou banco Pb18 ausentes (teste portátil).",
)
def test_100pct_parity_with_legacy_pb18_centrico():
    """Garante 100,0% de igualdade de classe e acesso em todos os 8.398 x 6 pares."""
    legacy = pd.read_csv(LEGACY_PBC, sep="\t", dtype=str).fillna("")
    conn = open_dict_readonly(PB18_DB)
    try:
        db_df = pd.read_sql_query(
            "SELECT accession, ref_species, ref_accession, orthology_class FROM orthologs WHERE species_id = 'Pb18'",
            conn,
        ).fillna("")
    finally:
        conn.close()

    assert len(legacy) == 8398
    assert len(db_df) == 8398 * len(PB18_REFS)

    db_map = {
        (r.accession, r.ref_species): (r.ref_accession, r.orthology_class)
        for r in db_df.itertuples(index=False)
    }

    mismatches = []
    for _, row in legacy.iterrows():
        acc = row["pb_acesso"]
        for ref in PB18_REFS:
            expected_acc = row[f"{ref}_acesso"]
            expected_cls = row[f"{ref}_classe"]
            got_acc, got_cls = db_map[(acc, ref)]
            if (got_acc, got_cls) != (expected_acc, expected_cls):
                mismatches.append((acc, ref, (expected_acc, expected_cls), (got_acc, got_cls)))

    assert not mismatches, f"Encontradas {len(mismatches)} divergências vs legado: {mismatches[:5]}"


@pytest.mark.skipif(
    not LEGACY_RESUMO.exists() or not PB18_DB.exists(),
    reason="Arquivo legado resumo.tsv ou banco Pb18 ausentes (teste portátil).",
)
def test_100pct_parity_with_legacy_resumo():
    """Confere a tabela de contagens agregadas (resumo.tsv) classe a classe."""
    legacy_res = pd.read_csv(LEGACY_RESUMO, sep="\t").set_index("ref")
    conn = open_dict_readonly(PB18_DB)
    try:
        db_counts = pd.read_sql_query(
            """
            SELECT ref_species, orthology_class, COUNT(*) AS n
            FROM orthologs WHERE species_id = 'Pb18'
            GROUP BY ref_species, orthology_class
            """,
            conn,
        )
    finally:
        conn.close()

    piv = db_counts.pivot(index="ref_species", columns="orthology_class", values="n").fillna(0).astype(int)
    for ref in PB18_REFS:
        for cls in legacy_res.columns:
            assert int(piv.loc[ref, cls]) == int(legacy_res.loc[ref, cls]), f"Divergência em {ref} / {cls}"


@pytest.mark.skipif(not (PB18_DB.exists() and SB5110_DB.exists() and CALB_DB.exists()), reason=NO_DBS_REASON)
def test_pb18_dictionary_is_clean_and_has_no_unpublished_experiments():
    """Confirma que os 3 dicionários distribuíveis v1.0 são puros: sem experimentos e sem alvos congelados em deep_discovery."""
    for dbp in (PB18_DB, SB5110_DB, CALB_DB):
        assert dbp.exists()
        conn = open_dict_readonly(dbp)
        try:
            tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
            assert "experiments" not in tables
            assert "experiment_values" not in tables
            n_deep = int(conn.execute("SELECT COUNT(*) FROM deep_discovery").fetchone()[0])
            assert n_deep == 0, f"Banco distribuível {dbp.name} contém {n_deep} hits congelados em deep_discovery!"
        finally:
            conn.close()

    conn = open_dict_readonly(PB18_DB)
    try:
        n_prot, n_rev = conn.execute(
            "SELECT COUNT(*), SUM(CASE WHEN review_status='reviewed' THEN 1 ELSE 0 END) FROM proteins WHERE species_id='Pb18'"
        ).fetchone()
        assert n_prot == 8398
        assert n_rev == 53
    finally:
        conn.close()


@pytest.mark.skipif(not SB5110_DB.exists(), reason=NO_DBS_REASON)
def test_sb5110_phylogenetic_sanity_and_annotations():
    """Valida banco real de Sporothrix brasiliensis 5110 (UP000031575, 9 referências)."""
    assert SB5110_DB.exists(), f"Banco não encontrado: {SB5110_DB}"
    conn = open_dict_readonly(SB5110_DB)
    try:
        n_prot, n_rev, n_go, n_tm = conn.execute(
            "SELECT COUNT(*), SUM(CASE WHEN review_status='reviewed' THEN 1 ELSE 0 END), "
            "SUM(CASE WHEN go_uniprot_count > 0 THEN 1 ELSE 0 END), "
            "SUM(CASE WHEN tm_count > 0 THEN 1 ELSE 0 END) FROM proteins WHERE species_id = 'Sb5110'"
        ).fetchone()
        assert n_prot == 9091
        assert n_rev == 0
        assert n_go > 3000
        assert n_tm > 1000

        counts_1to1 = dict(
            conn.execute(
                """
                SELECT ref_species, COUNT(*)
                FROM orthologs
                WHERE species_id = 'Sb5110' AND orthology_class = '1:1'
                GROUP BY ref_species
                """
            ).fetchall()
        )
        assert len(counts_1to1) == 9
        assert counts_1to1["Sschenckii"] > counts_1to1["Ncrassa"]
        assert counts_1to1["Ncrassa"] > max(
            counts_1to1["Afumigatus"],
            counts_1to1["Anidulans"],
            counts_1to1["Hcapsulatum"],
            counts_1to1["Pb18"],
        )
        assert min(
            counts_1to1["Afumigatus"],
            counts_1to1["Anidulans"],
            counts_1to1["Hcapsulatum"],
            counts_1to1["Pb18"],
        ) > counts_1to1["Cneoformans"]

        for gene in ("ERG2", "RIM101", "HOG1", "SPBR_00181"):
            n_hit = conn.execute(
                "SELECT COUNT(*) FROM search_fts WHERE search_fts MATCH ?",
                (f'"{gene}"*',),
            ).fetchone()[0]
            assert n_hit > 0, f"Gene sentinela {gene} não encontrado em Sb5110"
    finally:
        conn.close()


@pytest.mark.skipif(not CALB_DB.exists(), reason=NO_DBS_REASON)
def test_calbicans_phylogenetic_sanity_and_annotations():
    """Valida banco real de Candida albicans SC5314 (UP000000559, 7 referências + aliases)."""
    assert CALB_DB.exists(), f"Banco não encontrado: {CALB_DB}"
    conn = open_dict_readonly(CALB_DB)
    try:
        n_prot, n_rev, n_go, n_tm = conn.execute(
            "SELECT COUNT(*), SUM(CASE WHEN review_status='reviewed' THEN 1 ELSE 0 END), "
            "SUM(CASE WHEN go_uniprot_count > 0 THEN 1 ELSE 0 END), "
            "SUM(CASE WHEN tm_count > 0 THEN 1 ELSE 0 END) FROM proteins WHERE species_id = 'Calbicans'"
        ).fetchone()
        assert n_prot == 6028
        assert n_rev == 1198
        assert n_go > 3000
        assert n_tm > 800

        counts_1to1 = dict(
            conn.execute(
                """
                SELECT ref_species, COUNT(*)
                FROM orthologs
                WHERE species_id = 'Calbicans' AND orthology_class = '1:1'
                GROUP BY ref_species
                """
            ).fetchall()
        )
        assert len(counts_1to1) == 7
        others = [v for k, v in counts_1to1.items() if k != "Scerevisiae"]
        assert counts_1to1["Scerevisiae"] > max(others)

        for gene in ("ERG11", "ERG2", "CDR1", "orf19.922", "CaO19.922", "CAALFM_C500660CA"):
            n_hit = conn.execute(
                "SELECT COUNT(*) FROM search_fts WHERE search_fts MATCH ?",
                (f'"{gene}"*',),
            ).fetchone()[0]
            assert n_hit > 0, f"Gene/alias {gene} não encontrado em Calbicans"
    finally:
        conn.close()
