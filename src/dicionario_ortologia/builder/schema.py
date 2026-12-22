"""Schemas SQLite separados: dicionário somente leitura (data/*.sqlite) e projetos do usuário (projetos/projetos.sqlite)."""

from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Optional

# 1. Schema do Dicionário (imutável / somente leitura após o build)
SCHEMA_SQL = """
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS atlas_meta (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS species_catalog (
    species_id TEXT PRIMARY KEY,
    scientific_name TEXT NOT NULL,
    strain TEXT,
    taxon_id INTEGER,
    excluded_genus_taxon_id INTEGER,
    proteome_id TEXT,
    uniprot_release TEXT,
    locus_tag_prefix TEXT
);

CREATE TABLE IF NOT EXISTS reference_species (
    species_id TEXT NOT NULL,
    ref_species TEXT NOT NULL,
    short_code TEXT NOT NULL,
    scientific_name TEXT NOT NULL,
    strain TEXT,
    proteome_id TEXT,
    display_order INTEGER NOT NULL,
    PRIMARY KEY (species_id, ref_species)
);

-- Nível 1: Anotação UniProt (status reviewed/Swiss-Prot vs. unreviewed/TrEMBL + Topologia + GO UniProt)
CREATE TABLE IF NOT EXISTS proteins (
    species_id TEXT NOT NULL,
    accession TEXT NOT NULL,
    review_status TEXT NOT NULL DEFAULT 'unreviewed',
    locus_tag TEXT,
    gene_name TEXT,
    gene_synonyms TEXT NOT NULL DEFAULT '',
    description TEXT,
    length INTEGER,
    is_uncharacterized INTEGER NOT NULL DEFAULT 0,
    tm_count INTEGER NOT NULL DEFAULT 0,
    tm_raw TEXT,
    has_signal_peptide INTEGER NOT NULL DEFAULT 0,
    signal_raw TEXT,
    disordered_count INTEGER NOT NULL DEFAULT 0,
    pfam_ids TEXT,
    interpro_ids TEXT,
    domain_ft TEXT,
    go_uniprot_count INTEGER NOT NULL DEFAULT 0,
    go_uniprot_json TEXT,
    PRIMARY KEY (species_id, accession)
);

-- Sinônimos e aliases oficiais (UniProt Gene Names, locus tags, CaO19.* <-> orf19.*)
CREATE TABLE IF NOT EXISTS protein_aliases (
    species_id TEXT NOT NULL,
    accession TEXT NOT NULL,
    alias TEXT NOT NULL,
    source TEXT NOT NULL DEFAULT 'uniprot',
    PRIMARY KEY (species_id, accession, alias)
);

-- Nível 2a: Ortologia centrada na espécie-alvo (alvo -> referências)
CREATE TABLE IF NOT EXISTS orthologs (
    species_id TEXT NOT NULL,
    accession TEXT NOT NULL,
    ref_species TEXT NOT NULL,
    ref_accession TEXT,
    ref_gene TEXT,
    ref_description TEXT,
    bitscore REAL,
    bitscore_2nd REAL,
    pident REAL,
    evalue REAL,
    coverage_min REAL,
    orthology_class TEXT NOT NULL,
    PRIMARY KEY (species_id, accession, ref_species)
);

-- Nível 2b: Ortologia centrada nas referências (referência -> alvo)
CREATE TABLE IF NOT EXISTS ref_hits (
    species_id TEXT NOT NULL,
    ref_species TEXT NOT NULL,
    ref_accession TEXT NOT NULL,
    ref_gene TEXT,
    ref_description TEXT,
    target_accession TEXT,
    bitscore REAL,
    bitscore_2nd_in_target REAL,
    pident REAL,
    orthology_class TEXT NOT NULL,
    PRIMARY KEY (species_id, ref_species, ref_accession)
);

-- Nível 3: Anotação putativa (eggNOG com gênero excluído; GO bloqueado por padrão)
CREATE TABLE IF NOT EXISTS eggnog_putative (
    species_id TEXT NOT NULL,
    accession TEXT NOT NULL,
    seed_ortholog TEXT,
    evalue REAL,
    score REAL,
    max_annot_lvl TEXT,
    cog_category TEXT,
    preferred_name TEXT,
    description TEXT,
    pfams TEXT,
    ec_number TEXT,
    kegg_ko_putative TEXT,
    go_imported INTEGER NOT NULL DEFAULT 0,
    go_terms_blocked_note TEXT,
    PRIMARY KEY (species_id, accession)
);

-- Nível 4 (congelado no build): hits pré-congelados InterPro/Pfam
CREATE TABLE IF NOT EXISTS deep_discovery (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    species_id TEXT NOT NULL,
    accession TEXT NOT NULL,
    source TEXT NOT NULL,
    hit_id TEXT NOT NULL,
    hit_name TEXT,
    entry_type TEXT,
    score_or_evalue TEXT,
    start_pos INTEGER,
    end_pos INTEGER,
    in_alphafold INTEGER,
    is_prediction INTEGER NOT NULL DEFAULT 1,
    evidence_note TEXT,
    fetched_at TEXT NOT NULL,
    UNIQUE(species_id, accession, source, hit_id, start_pos, end_pos)
);

-- Índices para consultas instantâneas
CREATE INDEX IF NOT EXISTS idx_proteins_locus ON proteins(species_id, locus_tag COLLATE NOCASE);
CREATE INDEX IF NOT EXISTS idx_proteins_gene ON proteins(species_id, gene_name COLLATE NOCASE);
CREATE INDEX IF NOT EXISTS idx_aliases_lookup ON protein_aliases(species_id, alias COLLATE NOCASE);
CREATE INDEX IF NOT EXISTS idx_aliases_acc ON protein_aliases(species_id, accession);
CREATE INDEX IF NOT EXISTS idx_orthologs_ref_gene ON orthologs(species_id, ref_gene COLLATE NOCASE);
CREATE INDEX IF NOT EXISTS idx_orthologs_class ON orthologs(species_id, ref_species, orthology_class);
CREATE INDEX IF NOT EXISTS idx_ref_hits_gene ON ref_hits(species_id, ref_gene COLLATE NOCASE);
CREATE INDEX IF NOT EXISTS idx_ref_hits_target ON ref_hits(species_id, target_accession);
CREATE INDEX IF NOT EXISTS idx_eggnog_name ON eggnog_putative(species_id, preferred_name COLLATE NOCASE);
CREATE INDEX IF NOT EXISTS idx_deep_acc ON deep_discovery(species_id, accession);

-- Tabela virtual FTS5 para busca textual instantânea
CREATE VIRTUAL TABLE IF NOT EXISTS search_fts USING fts5(
    species_id UNINDEXED,
    accession,
    locus_tag,
    gene_name,
    gene_synonyms,
    description,
    pfam_ids,
    interpro_ids,
    eggnog_name,
    eggnog_desc,
    eggnog_pfams,
    ref_genes,
    ref_descriptions,
    tokenize = 'unicode61 remove_diacritics 2'
);
"""

# 2. Schema separado para Projetos & Cache do Usuário (projetos/projetos.sqlite — persiste entre rebuilds!)
PROJECTS_SCHEMA_SQL = """
PRAGMA journal_mode = WAL;
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS projects_meta (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS experiments (
    exp_id TEXT PRIMARY KEY,
    species_id TEXT NOT NULL,
    project_name TEXT NOT NULL DEFAULT '',
    name TEXT NOT NULL,
    condition_test TEXT NOT NULL DEFAULT '',
    condition_control TEXT NOT NULL DEFAULT '',
    contrast_label TEXT NOT NULL DEFAULT '',
    assay_type TEXT NOT NULL,
    primary_layer TEXT,
    secondary_layer TEXT,
    p_value_type TEXT NOT NULL DEFAULT 'adjusted',
    confounds_note TEXT,
    source_name TEXT,
    source_sha256 TEXT,
    loaded_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS experiment_values (
    exp_id TEXT NOT NULL,
    accession TEXT NOT NULL,
    layer TEXT NOT NULL,
    logfc REAL,
    adj_p REAL,
    p_value_type TEXT NOT NULL DEFAULT 'adjusted',
    status TEXT,
    tested INTEGER NOT NULL DEFAULT 1,
    n_precursors INTEGER,
    detec_g1 INTEGER,
    detec_g2 INTEGER,
    extra_json TEXT,
    PRIMARY KEY (exp_id, accession, layer)
);

CREATE TABLE IF NOT EXISTS experiment_layer_sources (
    exp_id TEXT NOT NULL,
    layer TEXT NOT NULL,
    filename TEXT NOT NULL,
    sheet_name TEXT NOT NULL DEFAULT '',
    source_label TEXT NOT NULL,
    source_sha256 TEXT NOT NULL DEFAULT '',
    loaded_at TEXT NOT NULL,
    PRIMARY KEY (exp_id, layer)
);

CREATE TABLE IF NOT EXISTS user_deep_discovery (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    species_id TEXT NOT NULL,
    accession TEXT NOT NULL,
    source TEXT NOT NULL,
    hit_id TEXT NOT NULL,
    hit_name TEXT,
    entry_type TEXT,
    score_or_evalue TEXT,
    start_pos INTEGER,
    end_pos INTEGER,
    in_alphafold INTEGER,
    is_prediction INTEGER NOT NULL DEFAULT 1,
    evidence_note TEXT,
    fetched_at TEXT NOT NULL,
    UNIQUE(species_id, accession, source, hit_id, start_pos, end_pos)
);

CREATE INDEX IF NOT EXISTS idx_proj_exp_sp ON experiments(species_id, loaded_at DESC);
CREATE INDEX IF NOT EXISTS idx_proj_val_acc ON experiment_values(accession);
CREATE INDEX IF NOT EXISTS idx_proj_val_exp ON experiment_values(exp_id, layer, status);
CREATE INDEX IF NOT EXISTS idx_proj_deep_acc ON user_deep_discovery(species_id, accession);
"""


def init_db(conn: sqlite3.Connection) -> None:
    """Inicializa o schema do banco de dicionário (somente leitura após o build)."""
    conn.executescript(SCHEMA_SQL)


def init_projects_db(conn: sqlite3.Connection) -> None:
    """Inicializa o schema separado de projetos e cache ao vivo do usuário."""
    conn.executescript(PROJECTS_SCHEMA_SQL)
    conn.execute("INSERT OR IGNORE INTO projects_meta (key, value) VALUES ('schema_version', '0.4.0')")


def default_projects_db_path(dict_db_path: str | Path | None = None) -> Path:
    """Resolve o caminho padrão de ``projetos/projetos.sqlite`` relativo ao app ou à pasta ``data/``."""
    if dict_db_path is not None:
        p = Path(dict_db_path).resolve()
        if p.parent.name == "data":
            return p.parent.parent / "projetos" / "projetos.sqlite"
        return p.parent / "projetos.sqlite"
    return Path(__file__).resolve().parents[3] / "projetos" / "projetos.sqlite"


def ensure_projects_db(projects_db_path: str | Path) -> Path:
    """Garante que o arquivo ``projetos.sqlite`` existe e tem o schema atualizado."""
    p = Path(projects_db_path).resolve()
    p.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(p))
    try:
        with conn:
            init_projects_db(conn)
    finally:
        conn.close()
    return p


def open_dict_readonly(dict_db_path: str | Path) -> sqlite3.Connection:
    """Abre um banco de dicionário em modo estritamente somente leitura (SQLite URI ``mode=ro``)."""
    p = Path(dict_db_path).resolve()
    conn = sqlite3.connect(f"file:{p.as_posix()}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    return conn


def open_dict_and_projects(
    dict_db_path: str | Path,
    projects_db_path: Optional[str | Path] = None,
) -> sqlite3.Connection:
    """Abre o dicionário em modo somente leitura e anexa ``projetos.sqlite`` como schema ``proj``."""
    proj_path = ensure_projects_db(projects_db_path or default_projects_db_path(dict_db_path))
    conn = open_dict_readonly(dict_db_path)
    conn.execute("ATTACH DATABASE ? AS proj", (str(proj_path),))
    return conn
