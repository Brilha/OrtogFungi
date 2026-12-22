"""Serviços v1.0: ingestão blindada em projetos.sqlite, lote à prova de homônimos, aliases UniProt/Candida e Excel auditado."""

from __future__ import annotations

import csv
import datetime as dt
import hashlib
import io
import json
import re
import sqlite3
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import openpyxl
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
import pandas as pd

from .. import __version__
from ..builder.schema import (
    default_projects_db_path,
    ensure_projects_db,
    open_dict_and_projects,
    open_dict_readonly,
)

IMPORT_DATA_GUIDE: List[Dict[str, Any]] = [
    {
        "id": "differential_table",
        "title": "Tabela de Análise Diferencial (Proteômica ou RNA-seq)",
        "description": (
            "Qualquer arquivo .tsv, .csv (vírgula ou ponto-e-vírgula brasileiro) ou .xlsx gerado após "
            "análise estatística (ex.: limma, limpa, Perseus T-test, DESeq2, edgeR, limma-voom). "
            "Prefira colunas de p-valor ajustado (adjP, padj, FDR, q-value); caso use -Log p-value "
            "nominal do Perseus, o aplicativo sinaliza explicitamente que não é ajustado."
        ),
        "required_columns": ["Identificador de proteína ou gene (UniProt, PADG_, SPBR_, CAALFM_, CaO19., orf19., Majority protein IDs)"],
        "optional_columns": [
            "Variação (log2 Fold Change / Difference)",
            "Significância ajustada (adjP / padj / FDR / q-value) ou -Log10 p-value (com alerta)",
            "Status / Direção (Increased, Decreased, +, Up, Down)",
            "Confiança quantitativa (n_prec / Peptides / Unique peptides)",
        ],
        "example_header": "proteina\tlogFC\tadjP\tstatus\tn_prec",
        "example_row": "C1GFU9\t-2.95\t0.0019\tDecreased\t9",
    },
    {
        "id": "quant_with_contaminants",
        "title": "Tabela com Múltiplos IDs ou Contaminantes (ex.: proteinGroups / pg_matrix)",
        "description": (
            "Tabelas que trazem grupos separados por ';' ou decoys/contaminantes "
            "(REV__, CON__, cRAP-, ou colunas 'Reverse' / 'Potential contaminant' marcadas com '+'). "
            "Se dois grupos mapearem na mesma proteína, o app deduplica de forma determinística "
            "(menor p-valor, depois maior |logFC|) e informa explicitamente no relatório."
        ),
        "required_columns": ["Coluna de IDs (ex.: Majority protein IDs, Protein.Group)"],
        "optional_columns": ["Colunas estatísticas opcionais (Difference, q-value, -Log p-value)"],
        "example_header": "Majority protein IDs\tStudent's T-test Difference\tStudent's T-test q-value\tReverse",
        "example_row": "C1GFU9;C1GFU8\t-2.40\t0.0042\t",
    },
    {
        "id": "simple_id_list",
        "title": "Lista Simples de Genes/Proteínas (sem estatística)",
        "description": (
            "Use a aba 'Anotar Lista & Excel' para colar ou subir apenas uma lista de IDs "
            "(acessos UniProt, locus tags, orf19./CaO19. de Candida ou genes de referência) e baixar "
            "o Excel auditado. Quando um nome de referência tiver homônimos (ex.: ATRR), todas as "
            "proteínas candidatas são retornadas com espécie e alerta."
        ),
        "required_columns": ["1 coluna com IDs ou nomes de genes"],
        "optional_columns": ["Qualquer coluna extra será preservada no Excel exportado"],
        "example_header": "gene_ou_acesso",
        "example_row": "ERG2",
    },
]

CONTAMINANT_PREFIXES = ("REV__", "CON__", "CRAP-", "CRAP_", "DECOY_")

ADJUSTED_P_PATTERNS = [
    r"t-test q-value",
    r"^adj\.?p",
    r"^padj$",
    r"adj_?p",
    r"^fdr$",
    r"^q\.?val",
    r"\bbh\b",
]

NOMINAL_P_PATTERNS = [
    r"-log.*p-?val",
    r"^p\.?val",
    r"^pvalue$",
    r"p_?value",
]


def _decode_text_bytes(file_bytes: bytes) -> str:
    try:
        return file_bytes.decode("utf-8-sig")
    except UnicodeDecodeError:
        return file_bytes.decode("latin-1", errors="replace")


def _detect_delimiter(text: str) -> str:
    lines = [ln for ln in text.splitlines() if ln.strip()][:5]
    if not lines:
        return ","
    header = lines[0]
    if "\t" in header:
        return "\t"
    try:
        dialect = csv.Sniffer().sniff("\n".join(lines), delimiters=";\t,")
        if dialect.delimiter in (";", "\t", ","):
            return dialect.delimiter
    except csv.Error:
        pass
    semi = header.count(";")
    comma = header.count(",")
    if semi > 0 and semi >= comma:
        return ";"
    return ","


def _list_excel_sheets(file_bytes: bytes, filename: str) -> List[str]:
    name_low = filename.lower()
    if name_low.endswith(".xls") and not name_low.endswith(".xlsx"):
        raise ValueError(
            "Formato Excel antigo (.xls) não é suportado. Salve o arquivo como .xlsx, .tsv ou .csv e tente novamente."
        )
    if not name_low.endswith(".xlsx"):
        return []
    with pd.ExcelFile(io.BytesIO(file_bytes)) as xf:
        return [str(s) for s in xf.sheet_names]


def _read_table_bytes(
    file_bytes: bytes,
    filename: str,
    sheet_name: Optional[str] = None,
) -> pd.DataFrame:
    name_low = filename.lower()
    if name_low.endswith(".xls") and not name_low.endswith(".xlsx"):
        raise ValueError(
            "Formato Excel antigo (.xls) não é suportado. Salve o arquivo como .xlsx, .tsv ou .csv e tente novamente."
        )
    bio = io.BytesIO(file_bytes)
    if name_low.endswith(".xlsx"):
        with pd.ExcelFile(bio) as xf:
            sheets = [str(s) for s in xf.sheet_names]
            if not sheets:
                raise ValueError("O arquivo Excel não contém nenhuma aba legível.")
            if sheet_name is not None and sheet_name != "":
                wanted = str(sheet_name)
                if wanted not in sheets:
                    raise ValueError(
                        f"Aba '{wanted}' não encontrada no Excel. Abas disponíveis: {', '.join(sheets)}"
                    )
                return pd.read_excel(xf, sheet_name=wanted)
            return pd.read_excel(xf, sheet_name=sheets[0])
    text = _decode_text_bytes(file_bytes)
    sep = _detect_delimiter(text)
    return pd.read_csv(io.StringIO(text), sep=sep, dtype=str)


def _parse_float_locale(val: Any) -> Optional[float]:
    if val is None or (isinstance(val, float) and pd.isna(val)):
        return None
    s = str(val).strip()
    if not s or s.lower() in ("nan", "na", "null", "none", "-", "inf", "-inf"):
        return None
    if "," in s and "." in s:
        if s.rfind(",") > s.rfind("."):
            s = s.replace(".", "").replace(",", ".")
        else:
            s = s.replace(",", "")
    elif "," in s:
        s = s.replace(",", ".")
    try:
        num = float(s)
        return None if pd.isna(num) else num
    except (ValueError, TypeError):
        return None


def _is_col_adjusted_p(col_name: Optional[str]) -> bool:
    if not col_name:
        return True
    return any(re.search(p, col_name, re.IGNORECASE) for p in ADJUSTED_P_PATTERNS)


def _is_col_nominal_p(col_name: Optional[str]) -> bool:
    if not col_name or _is_col_adjusted_p(col_name):
        return False
    return any(re.search(p, col_name, re.IGNORECASE) for p in NOMINAL_P_PATTERNS)


def _guess_columns(columns: List[str]) -> Dict[str, Any]:
    def _find(patterns: List[str]) -> Optional[str]:
        for pat in patterns:
            rx = re.compile(pat, re.IGNORECASE)
            for c in columns:
                if rx.search(str(c)):
                    return c
        return None

    id_col = _find([
        r"^proteina$",
        r"^protein$",
        r"^majority protein ids?$",
        r"^protein\.?group$",
        r"^accession$",
        r"^entry$",
        r"^gene_?id$",
        r"^locus_?tag$",
        r"^padg",
        r"^spbr",
        r"^caalfm",
        r"^orf19",
        r"^protein ids?$",
        r"^gene$",
        r"^id$",
    ])
    logfc_col = _find([
        r"log2?foldchange",
        r"log2?_?fc",
        r"t-test difference",
        r"^difference$",
        r"fold_?change",
        r"^fc$",
    ])
    adjp_col = _find(ADJUSTED_P_PATTERNS)
    adjp_is_unadjusted_warning = False
    p_value_type = "adjusted"
    if not adjp_col:
        nom_col = _find(NOMINAL_P_PATTERNS)
        if nom_col:
            adjp_col = nom_col
            adjp_is_unadjusted_warning = True
            p_value_type = "nominal_unadjusted"

    status_col = _find([
        r"t-test significant",
        r"^status",
        r"regulation",
        r"direction",
        r"significant",
        r"^call$",
    ])
    nprec_col = _find([
        r"^n_?prec",
        r"precursor",
        r"unique peptides?",
        r"^peptides?$",
    ])
    adjp_is_neg_log10 = bool(adjp_col and re.search(r"-log", adjp_col, re.IGNORECASE))

    return {
        "id_col": id_col,
        "logfc_col": logfc_col,
        "adjp_col": adjp_col,
        "adjp_is_neg_log10": adjp_is_neg_log10,
        "adjp_is_unadjusted_warning": adjp_is_unadjusted_warning,
        "p_value_type": p_value_type,
        "status_col": status_col,
        "nprec_col": nprec_col,
    }


def inspect_uploaded_file(
    file_bytes: bytes,
    filename: str,
    sheet_name: Optional[str] = None,
) -> Dict[str, Any]:
    """Lê cabeçalho, lista abas (em Excel), prévia e sugere mapeamento automático com alerta de p-valor nominal."""
    sheets = _list_excel_sheets(file_bytes, filename)
    selected_sheet: Optional[str] = None
    auto_picked_sheet = False

    if sheets:
        if sheet_name is not None and sheet_name != "":
            selected_sheet = str(sheet_name)
            df = _read_table_bytes(file_bytes, filename, sheet_name=selected_sheet)
            cols = [str(c) for c in df.columns]
            sug = _guess_columns(cols)
        else:
            selected_sheet = sheets[0]
            df = _read_table_bytes(file_bytes, filename, sheet_name=selected_sheet)
            cols = [str(c) for c in df.columns]
            sug = _guess_columns(cols)
            # Se a 1ª aba parecer capa/resumo (sem coluna de ID nem logFC) e houver outra aba de dados, pré-seleciona
            if len(sheets) > 1 and not sug["id_col"] and not sug["logfc_col"]:
                for cand_sheet in sheets[1:]:
                    cand_df = _read_table_bytes(file_bytes, filename, sheet_name=cand_sheet)
                    cand_cols = [str(c) for c in cand_df.columns]
                    cand_sug = _guess_columns(cand_cols)
                    if cand_sug["id_col"] or cand_sug["logfc_col"]:
                        selected_sheet = cand_sheet
                        df = cand_df
                        cols = cand_cols
                        sug = cand_sug
                        auto_picked_sheet = True
                        break
    else:
        df = _read_table_bytes(file_bytes, filename)
        cols = [str(c) for c in df.columns]
        sug = _guess_columns(cols)

    preview = df.head(5).fillna("").astype(str).to_dict(orient="records")
    warnings: List[str] = []
    if len(sheets) > 1:
        if auto_picked_sheet:
            warnings.append(
                f"Este Excel possui {len(sheets)} abas ({', '.join(sheets)}). "
                f"A aba '{selected_sheet}' foi pré-selecionada por conter colunas de dados — você pode trocar no seletor acima."
            )
    if sug["adjp_is_unadjusted_warning"]:
        warnings.append(
            f"A coluna sugerida '{sug['adjp_col']}' parece ser p-valor nominal (não ajustado para múltiplos testes, "
            "comum em exportações do Perseus). Prefira q-value / FDR / padj se existir na tabela."
        )
    return {
        "filename": filename,
        "sheets": sheets,
        "selected_sheet": selected_sheet,
        "n_rows": int(len(df)),
        "columns": cols,
        "suggested_mapping": sug,
        "warnings": warnings,
        "preview": preview,
    }


def _build_id_resolver(
    conn: sqlite3.Connection, species_id: str
) -> Tuple[Dict[str, List[str]], Dict[str, List[Dict[str, Any]]]]:
    """Cria mapas de resolução com aliases UniProt/Candida e metadados completos de referência."""
    direct: Dict[str, List[str]] = {}

    def _add_direct(key: str, acc: str) -> None:
        k = key.strip().upper()
        if not k:
            return
        lst = direct.setdefault(k, [])
        if acc not in lst:
            lst.append(acc)

    for r in conn.execute(
        "SELECT accession, locus_tag, gene_name FROM proteins WHERE species_id = ?",
        (species_id,),
    ).fetchall():
        acc = str(r["accession"])
        _add_direct(acc, acc)
        if r["locus_tag"]:
            _add_direct(str(r["locus_tag"]), acc)
        if r["gene_name"]:
            _add_direct(str(r["gene_name"]), acc)

    has_aliases = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='protein_aliases'"
    ).fetchone()
    if has_aliases:
        for r in conn.execute(
            "SELECT accession, alias FROM protein_aliases WHERE species_id = ?",
            (species_id,),
        ).fetchall():
            _add_direct(str(r["alias"]), str(r["accession"]))

    by_ref: Dict[str, List[Dict[str, Any]]] = {}
    for r in conn.execute(
        """
        SELECT rh.ref_species, COALESCE(rs.short_code, rh.ref_species) AS short_code,
               rh.ref_gene, rh.ref_accession, rh.ref_description,
               rh.target_accession, rh.orthology_class, rh.bitscore
        FROM ref_hits rh
        LEFT JOIN reference_species rs
          ON rs.species_id = rh.species_id AND rs.ref_species = rh.ref_species
        WHERE rh.species_id = ? AND rh.target_accession != ''
        ORDER BY CASE rh.orthology_class
            WHEN '1:1' THEN 1
            WHEN '1:1 parcial' THEN 2
            WHEN 'ambíguo' THEN 3
            ELSE 4 END, rh.bitscore DESC
        """,
        (species_id,),
    ).fetchall():
        rec = {
            "target_accession": str(r["target_accession"]),
            "ref_species": str(r["ref_species"]),
            "short_code": str(r["short_code"]),
            "ref_gene": str(r["ref_gene"] or ""),
            "ref_accession": str(r["ref_accession"] or ""),
            "ref_description": str(r["ref_description"] or ""),
            "orthology_class": str(r["orthology_class"]),
            "bitscore": r["bitscore"],
        }
        for key in (r["ref_gene"], r["ref_accession"]):
            if key:
                by_ref.setdefault(str(key).upper(), []).append(rec)

    return direct, by_ref


def _is_contaminant_row(row: pd.Series, raw_id: str) -> bool:
    for col_name in ("Reverse", "Potential contaminant", "Only identified by site"):
        if col_name in row.index:
            val = str(row.get(col_name, "")).strip()
            if val == "+":
                return True
    toks = [t.strip().upper() for t in raw_id.split(";") if t.strip()]
    if toks and all(t.startswith(CONTAMINANT_PREFIXES) for t in toks):
        return True
    return False


def _resolve_direct_accessions(raw_id: str, direct: Dict[str, List[str]]) -> List[str]:
    """Resolve acessos únicos, protein groups ';', formato sp|ACC|NAME e aliases (orf19/CaO19/CAALFM)."""
    for token in raw_id.split(";"):
        t = token.strip()
        if not t:
            continue
        tu = t.upper()
        if tu.startswith(CONTAMINANT_PREFIXES):
            continue
        if "|" in t:
            parts = t.split("|")
            if len(parts) >= 2:
                acc_tok = parts[1].strip().upper()
                if acc_tok in direct:
                    return list(direct[acc_tok])
        if tu in direct:
            return list(direct[tu])
    return []


def _choose_better_duplicate(existing: Dict[str, Any], candidate: Dict[str, Any]) -> Dict[str, Any]:
    """Regra determinística para duplicatas na mesma proteína: menor adj_p; depois maior |logFC|."""
    p_old = existing["adj_p"]
    p_new = candidate["adj_p"]
    if p_new is not None and (p_old is None or p_new < p_old):
        return candidate
    if p_old is not None and (p_new is None or p_old < p_new):
        return existing
    fc_old = abs(existing["logfc"]) if existing["logfc"] is not None else -1.0
    fc_new = abs(candidate["logfc"]) if candidate["logfc"] is not None else -1.0
    return candidate if fc_new > fc_old else existing


def ingest_experiment_file(
    db_path: str | Path,
    file_bytes: bytes,
    filename: str,
    exp_name: str,
    assay_type: str,
    layer_name: str,
    id_col: str,
    projects_db_path: Optional[str | Path] = None,
    project_name: str = "",
    condition_test: str = "",
    condition_control: str = "",
    target_exp_id: Optional[str] = None,
    logfc_col: Optional[str] = None,
    adjp_col: Optional[str] = None,
    adjp_is_neg_log10: bool = False,
    p_value_type: Optional[str] = None,
    status_col: Optional[str] = None,
    nprec_col: Optional[str] = None,
    filter_contaminants: bool = True,
    confounds_note: str = "",
    species_id: str = "Pb18",
    sheet_name: Optional[str] = None,
) -> Dict[str, Any]:
    """Ingere contraste ou camada exclusivamente em ``projetos.sqlite`` sem tocar no dicionário RO."""
    clean_sheet = str(sheet_name) if (sheet_name is not None and sheet_name != "") else None
    df = _read_table_bytes(file_bytes, filename, sheet_name=clean_sheet)
    if id_col not in df.columns:
        raise ValueError(f"Coluna de ID '{id_col}' não encontrada no arquivo.")

    sha = hashlib.sha256(file_bytes).hexdigest()
    source_label = f"{filename} [aba: {clean_sheet}]" if clean_sheet else filename
    c_test = condition_test.strip()
    c_ctrl = condition_control.strip()
    contrast_label = f"{c_test} vs {c_ctrl}" if (c_test and c_ctrl) else (exp_name.strip() or filename)
    proj_clean = project_name.strip() or exp_name.strip() or filename
    layer_clean = layer_name.strip() or "padrao"
    now_iso = dt.datetime.now(dt.timezone.utc).isoformat()

    if p_value_type in ("adjusted", "nominal_unadjusted"):
        resolved_p_type = p_value_type
    elif _is_col_nominal_p(adjp_col):
        resolved_p_type = "nominal_unadjusted"
    else:
        resolved_p_type = "adjusted"

    # 1) Resolver IDs contra o dicionário em modo estritamente somente leitura
    dict_conn = open_dict_readonly(db_path)
    try:
        direct, _ = _build_id_resolver(dict_conn, species_id)
    finally:
        dict_conn.close()

    rows_mapped_total = 0
    unmapped = 0
    filtered_contaminants = 0
    unmapped_examples: List[str] = []
    by_acc: Dict[str, Dict[str, Any]] = {}
    duplicate_acc_counts: Dict[str, int] = {}

    logfc_non_empty = 0
    logfc_valid = 0
    logfc_bad_examples: List[str] = []
    adjp_non_empty = 0
    adjp_valid = 0
    adjp_bad_examples: List[str] = []

    def _is_non_empty_cell(val: Any) -> bool:
        if val is None or (isinstance(val, float) and pd.isna(val)):
            return False
        s = str(val).strip()
        return bool(s) and s.lower() not in ("nan", "na", "null", "none", "-")

    for _, row in df.iterrows():
        raw_id = str(row.get(id_col, "")).strip()
        if not raw_id or raw_id.lower() == "nan":
            continue
        if filter_contaminants and _is_contaminant_row(row, raw_id):
            filtered_contaminants += 1
            continue
        accs = _resolve_direct_accessions(raw_id, direct)
        if not accs:
            unmapped += 1
            if len(unmapped_examples) < 5:
                unmapped_examples.append(raw_id[:60])
            continue
        acc = accs[0]
        rows_mapped_total += 1

        logfc = None
        if logfc_col and logfc_col in df.columns:
            raw_lfc = row.get(logfc_col)
            if _is_non_empty_cell(raw_lfc):
                logfc_non_empty += 1
                logfc = _parse_float_locale(raw_lfc)
                if logfc is not None:
                    logfc_valid += 1
                elif len(logfc_bad_examples) < 3:
                    logfc_bad_examples.append(str(raw_lfc).strip()[:30])

        adjp = None
        if adjp_col and adjp_col in df.columns:
            raw_p_cell = row.get(adjp_col)
            if _is_non_empty_cell(raw_p_cell):
                adjp_non_empty += 1
                raw_p = _parse_float_locale(raw_p_cell)
                if raw_p is not None:
                    adjp_valid += 1
                    adjp = (10.0 ** (-raw_p)) if adjp_is_neg_log10 else raw_p
                elif len(adjp_bad_examples) < 3:
                    adjp_bad_examples.append(str(raw_p_cell).strip()[:30])

        status = ""
        if status_col and status_col in df.columns and pd.notna(row.get(status_col)):
            raw_st = str(row[status_col]).strip()
            if raw_st == "+":
                if logfc is not None:
                    status = "Increased" if logfc > 0 else "Decreased"
                else:
                    status = "Significant"
            elif raw_st in ("", "NaN", "nan"):
                status = "Not significant"
            else:
                status = raw_st
        elif logfc is not None and adjp is not None:
            if adjp <= 0.05 and abs(logfc) > 0.58:
                status = "Increased" if logfc > 0 else "Decreased"
            else:
                status = "Not significant"

        n_prec = None
        if nprec_col and nprec_col in df.columns:
            val_np = _parse_float_locale(row.get(nprec_col))
            if val_np is not None:
                n_prec = int(round(val_np))

        cand = {
            "accession": acc,
            "logfc": logfc,
            "adj_p": adjp,
            "status": status,
            "n_precursors": n_prec,
            "raw_ids": [raw_id],
        }
        if acc in by_acc:
            prev = by_acc[acc]
            merged_ids = prev["raw_ids"] + [raw_id]
            winner = _choose_better_duplicate(prev, cand)
            winner = dict(winner)
            winner["raw_ids"] = merged_ids
            by_acc[acc] = winner
            duplicate_acc_counts[acc] = duplicate_acc_counts.get(acc, 1) + 1
        else:
            by_acc[acc] = cand

    # Bloqueio contra espécie/coluna errada: NUNCA cria experimento vazio!
    if not by_acc:
        sample_txt = ", ".join(unmapped_examples[:3]) if unmapped_examples else "sem IDs legíveis"
        raise ValueError(
            f"Nenhuma proteína pôde ser mapeada em '{species_id}' (0 de {len(df)} linhas; "
            f"exemplos não mapeados: {sample_txt}). Verifique se selecionou a espécie/banco correto "
            "na Barra Global e a coluna de ID correta."
        )

    # Bloqueio contra colunas numéricas mapeadas com texto (ex.: status/descrição escolhida como logFC ou adjP)
    if logfc_col and logfc_col in df.columns and logfc_non_empty > 0 and logfc_valid == 0:
        ex_txt = ", ".join(repr(x) for x in logfc_bad_examples)
        raise ValueError(
            f"A coluna '{logfc_col}' selecionada como logFC não contém valores numéricos válidos "
            f"(0 de {logfc_non_empty} células; exemplos encontrados: {ex_txt}). Verifique o mapeamento de colunas."
        )
    if adjp_col and adjp_col in df.columns and adjp_non_empty > 0 and adjp_valid == 0:
        ex_txt = ", ".join(repr(x) for x in adjp_bad_examples)
        raise ValueError(
            f"A coluna '{adjp_col}' selecionada como significância/p-valor não contém valores numéricos válidos "
            f"(0 de {adjp_non_empty} células; exemplos encontrados: {ex_txt}). Verifique o mapeamento de colunas."
        )

    # 2) Persistir exclusivamente em projetos/projetos.sqlite
    proj_path = ensure_projects_db(projects_db_path or default_projects_db_path(db_path))
    conn = sqlite3.connect(str(proj_path))
    conn.row_factory = sqlite3.Row
    try:
        appending_layer = False
        avoided_collision = False
        base_slug = re.sub(r"[^a-zA-Z0-9_]+", "_", contrast_label.lower()).strip("_")[:40] or "contraste"
        default_exp_id = f"{base_slug}_{sha[:8]}"

        if target_exp_id:
            existing = conn.execute(
                "SELECT * FROM experiments WHERE exp_id = ? AND species_id = ?",
                (target_exp_id, species_id),
            ).fetchone()
            if existing:
                exp_id = str(existing["exp_id"])
                appending_layer = True
                proj_clean = str(existing["project_name"] or proj_clean)
                contrast_label = str(existing["contrast_label"] or existing["name"])
                c_test = str(existing["condition_test"] or c_test)
                c_ctrl = str(existing["condition_control"] or c_ctrl)
            else:
                exp_id = default_exp_id
        else:
            exp_id = default_exp_id

        # Se NÃO estamos anexando a um contraste existente, nunca sobrescrever um exp_id já salvo!
        if not appending_layer:
            existing_same = conn.execute("SELECT 1 FROM experiments WHERE exp_id = ?", (exp_id,)).fetchone()
            if existing_same:
                avoided_collision = True
                suffix = 2
                while conn.execute("SELECT 1 FROM experiments WHERE exp_id = ?", (f"{exp_id}_{suffix}",)).fetchone():
                    suffix += 1
                exp_id = f"{exp_id}_{suffix}"

        rows_to_insert = []
        for acc, item in by_acc.items():
            extra = {"raw_id": item["raw_ids"][0]}
            if len(item["raw_ids"]) > 1:
                extra["duplicate_rows_merged"] = len(item["raw_ids"])
                extra["all_raw_ids"] = item["raw_ids"][:10]
            rows_to_insert.append(
                (
                    exp_id,
                    acc,
                    layer_clean,
                    item["logfc"],
                    item["adj_p"],
                    resolved_p_type,
                    item["status"],
                    1,
                    item["n_precursors"],
                    None,
                    None,
                    json.dumps(extra, ensure_ascii=False),
                )
            )

        replaced_previous_layer_rows = 0
        with conn:
            if appending_layer:
                conn.execute(
                    """
                    UPDATE experiments
                    SET secondary_layer = CASE
                        WHEN (secondary_layer IS NULL OR secondary_layer = '') AND primary_layer != ? THEN ?
                        ELSE secondary_layer
                    END
                    WHERE exp_id = ?
                    """,
                    (layer_clean, layer_clean, exp_id),
                )
            else:
                conn.execute(
                    """
                    INSERT OR REPLACE INTO experiments (
                        exp_id, species_id, project_name, name, condition_test, condition_control,
                        contrast_label, assay_type, primary_layer, secondary_layer, p_value_type,
                        confounds_note, source_name, source_sha256, loaded_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        exp_id,
                        species_id,
                        proj_clean,
                        exp_name.strip() or contrast_label,
                        c_test,
                        c_ctrl,
                        contrast_label,
                        assay_type or "custom",
                        layer_clean,
                        "",
                        resolved_p_type,
                        confounds_note,
                        source_label,
                        sha,
                        now_iso,
                    ),
                )

            # Registra a origem exata (arquivo + aba + SHA-256) específica desta camada
            conn.execute(
                """
                INSERT OR REPLACE INTO experiment_layer_sources (
                    exp_id, layer, filename, sheet_name, source_label, source_sha256, loaded_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (exp_id, layer_clean, filename, clean_sheet or "", source_label, sha, now_iso),
            )

            # Ao reenviar a mesma camada no mesmo contraste, limpa completamente a anterior (zero mistura!)
            cur_del = conn.execute(
                "DELETE FROM experiment_values WHERE exp_id = ? AND layer = ?",
                (exp_id, layer_clean),
            )
            replaced_previous_layer_rows = int(cur_del.rowcount or 0)

            conn.executemany(
                """
                INSERT INTO experiment_values (
                    exp_id, accession, layer, logfc, adj_p, p_value_type, status,
                    tested, n_precursors, detec_g1, detec_g2, extra_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                rows_to_insert,
            )
    finally:
        conn.close()

    warnings: List[str] = []
    if avoided_collision:
        warnings.append(
            f"Já existia um contraste criado a partir deste mesmo arquivo/nome; salvo como novo contraste "
            f"separado ('{exp_id}') para não sobrescrever o anterior. Para adicionar uma camada ao contraste "
            "anterior, selecione-o em 'Destino da importação'."
        )
    if logfc_col and logfc_non_empty > logfc_valid > 0:
        warnings.append(
            f"{logfc_non_empty - logfc_valid} linha(s) tinham texto não numérico em '{logfc_col}' e ficaram sem logFC."
        )
    if adjp_col and adjp_non_empty > adjp_valid > 0:
        warnings.append(
            f"{adjp_non_empty - adjp_valid} linha(s) tinham texto não numérico em '{adjp_col}' e ficaram sem p-valor."
        )
    if duplicate_acc_counts:
        warnings.append(
            f"{len(duplicate_acc_counts)} proteína(s) apareceram em múltiplos grupos/linhas neste arquivo "
            f"({rows_mapped_total} linhas -> {len(by_acc)} proteínas únicas; mantida a linha de menor p-valor / maior |logFC|)."
        )
    if replaced_previous_layer_rows > 0:
        warnings.append(
            f"A camada '{layer_clean}' já existia neste contraste: {replaced_previous_layer_rows} linha(s) "
            "antiga(s) foram substituídas integralmente (sem mistura)."
        )
    if resolved_p_type == "nominal_unadjusted":
        warnings.append(
            f"A coluna '{adjp_col}' foi registrada como p-valor nominal (NÃO ajustado para múltiplos testes). "
            "Prefira q-value / FDR / padj quando disponível."
        )

    return {
        "exp_id": exp_id,
        "project_name": proj_clean,
        "name": exp_name.strip() or contrast_label,
        "contrast_label": contrast_label,
        "condition_test": c_test,
        "condition_control": c_ctrl,
        "layer": layer_clean,
        "p_value_type": resolved_p_type,
        "appended_to_existing": appending_layer,
        "avoided_exp_id_collision": avoided_collision,
        "replaced_previous_layer_rows": replaced_previous_layer_rows,
        "source_sha256": sha,
        "sheet_name": clean_sheet or "",
        "n_input_rows": int(len(df)),
        "n_filtered_contaminants": filtered_contaminants,
        "n_rows_mapped": rows_mapped_total,
        "n_mapped": len(by_acc),
        "n_unique_proteins": len(by_acc),
        "n_duplicate_accessions": len(duplicate_acc_counts),
        "duplicate_examples": sorted(duplicate_acc_counts.keys())[:5],
        "n_unmapped": unmapped,
        "unmapped_examples": unmapped_examples,
        "converted_neg_log10_p": bool(adjp_is_neg_log10),
        "warnings": warnings,
        "projects_db": str(proj_path),
    }


def save_output_file(
    saidas_root: str | Path,
    subfolder: str,
    filename: str,
    content_bytes: bytes,
) -> Dict[str, Any]:
    """Salva figura ou tabela de forma segura dentro de ``saidas/figuras/`` ou ``saidas/tabelas/``."""
    if subfolder not in ("figuras", "tabelas"):
        raise ValueError("Subpasta inválida: use apenas 'figuras' ou 'tabelas'.")
    clean_name = Path(filename).name
    clean_name = re.sub(r"[^A-Za-z0-9._-]+", "_", clean_name).strip("._")
    if not clean_name:
        clean_name = "saida_dicionario.dat"
    allowed_ext = {".svg", ".png"} if subfolder == "figuras" else {".xlsx", ".tsv", ".csv"}
    ext = Path(clean_name).suffix.lower()
    if ext not in allowed_ext:
        raise ValueError(f"Extensão '{ext}' não permitida para '{subfolder}'. Permitidas: {sorted(allowed_ext)}")

    dest_dir = Path(saidas_root).resolve() / subfolder
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest_path = (dest_dir / clean_name).resolve()
    if dest_dir not in dest_path.parents:
        raise ValueError("Caminho de destino inválido.")

    dest_path.write_bytes(content_bytes)
    sha = hashlib.sha256(content_bytes).hexdigest()
    return {
        "saved_path": str(dest_path),
        "relative_path": f"saidas/{subfolder}/{clean_name}",
        "filename": clean_name,
        "bytes": len(content_bytes),
        "sha256": sha,
    }


def delete_experiment(
    db_path: str | Path,
    exp_id: str,
    projects_db_path: Optional[str | Path] = None,
) -> Dict[str, Any]:
    """Remove um experimento e seus valores exclusivamente de ``projetos.sqlite``."""
    proj_path = ensure_projects_db(projects_db_path or default_projects_db_path(db_path))
    conn = sqlite3.connect(str(proj_path))
    try:
        with conn:
            cur_v = conn.execute("DELETE FROM experiment_values WHERE exp_id = ?", (exp_id,))
            conn.execute("DELETE FROM experiment_layer_sources WHERE exp_id = ?", (exp_id,))
            cur_e = conn.execute("DELETE FROM experiments WHERE exp_id = ?", (exp_id,))
        return {
            "deleted": cur_e.rowcount > 0,
            "exp_id": exp_id,
            "deleted_values": int(cur_v.rowcount),
        }
    finally:
        conn.close()


def delete_all_experiments(
    db_path: str | Path,
    species_id: Optional[str] = None,
    projects_db_path: Optional[str | Path] = None,
) -> Dict[str, Any]:
    """Remove todos os experimentos (de uma espécie ou de todas) exclusivamente de ``projetos.sqlite``."""
    proj_path = ensure_projects_db(projects_db_path or default_projects_db_path(db_path))
    conn = sqlite3.connect(str(proj_path))
    try:
        with conn:
            if species_id:
                exp_ids = [
                    r[0]
                    for r in conn.execute(
                        "SELECT exp_id FROM experiments WHERE species_id = ?", (species_id,)
                    ).fetchall()
                ]
                if not exp_ids:
                    return {"deleted_experiments": 0, "deleted_values": 0, "species_id": species_id}
                ph = ",".join("?" for _ in exp_ids)
                cur_v = conn.execute(f"DELETE FROM experiment_values WHERE exp_id IN ({ph})", exp_ids)
                conn.execute(f"DELETE FROM experiment_layer_sources WHERE exp_id IN ({ph})", exp_ids)
                cur_e = conn.execute("DELETE FROM experiments WHERE species_id = ?", (species_id,))
            else:
                cur_v = conn.execute("DELETE FROM experiment_values")
                conn.execute("DELETE FROM experiment_layer_sources")
                cur_e = conn.execute("DELETE FROM experiments")
        return {
            "deleted_experiments": int(cur_e.rowcount),
            "deleted_values": int(cur_v.rowcount),
            "species_id": species_id or "ALL",
        }
    finally:
        conn.close()


def annotate_batch_ids(
    db_path: str | Path,
    raw_items: List[Dict[str, Any]],
    id_field: str = "input_id",
    species_id: str = "Pb18",
    include_experiment_id: Optional[str] = None,
    projects_db_path: Optional[str | Path] = None,
) -> Dict[str, Any]:
    """Anota uma lista de IDs em lote com proteção explícita contra homônimos e aliases completos."""
    conn = open_dict_and_projects(db_path, projects_db_path)
    try:
        direct, by_ref = _build_id_resolver(conn, species_id)
        refs = [
            dict(r)
            for r in conn.execute(
                "SELECT ref_species, short_code FROM reference_species WHERE species_id = ? ORDER BY display_order",
                (species_id,),
            ).fetchall()
        ]

        # Cada entrada: (item, acc, match_mode, match_species_ref, match_gene_ref, match_class, match_alert)
        resolved_entries: List[Tuple[Dict[str, Any], Optional[str], str, str, str, str, str]] = []
        accs_needed = set()
        homonym_warnings: List[Dict[str, Any]] = []
        n_inputs = 0
        n_inputs_resolved = 0
        n_inputs_not_found = 0

        for item in raw_items:
            raw_id = str(item.get(id_field, "")).strip()
            if not raw_id:
                continue
            n_inputs += 1
            direct_accs = _resolve_direct_accessions(raw_id, direct)
            if direct_accs:
                n_inputs_resolved += 1
                is_multi = len(direct_accs) > 1
                mode = "alvo_direto_multiplo" if is_multi else "alvo_direto"
                alert = (
                    f"AMBIGUIDADE DIRETA: '{raw_id}' corresponde a {len(direct_accs)} proteínas em {species_id}."
                    if is_multi
                    else ""
                )
                for acc in direct_accs:
                    resolved_entries.append((item, acc, mode, species_id, raw_id, "direto", alert))
                    accs_needed.add(acc)
                continue

            key = raw_id.split(";")[0].strip().upper()
            ref_hits = by_ref.get(key) or []
            if ref_hits:
                n_inputs_resolved += 1
                # Agrupar por target_accession distinto preservando ordem de prioridade (1:1 -> bitscore)
                grouped_targets: Dict[str, List[Dict[str, Any]]] = {}
                target_order: List[str] = []
                for rh in ref_hits:
                    tacc = rh["target_accession"]
                    if tacc not in grouped_targets:
                        grouped_targets[tacc] = []
                        target_order.append(tacc)
                    grouped_targets[tacc].append(rh)

                is_homonym = len(target_order) > 1
                if is_homonym:
                    homonym_warnings.append(
                        {
                            "input_id": raw_id,
                            "n_candidates": len(target_order),
                            "candidates": [
                                {
                                    "accession": tacc,
                                    "refs": [
                                        f"{h['short_code']}:{h['ref_gene'] or h['ref_accession']} ({h['orthology_class']})"
                                        for h in grouped_targets[tacc]
                                    ],
                                }
                                for tacc in target_order
                            ],
                        }
                    )

                for tacc in target_order:
                    hits_t = grouped_targets[tacc]
                    best = hits_t[0]
                    species_summary = "; ".join(
                        f"{h['short_code']}:{h['ref_gene'] or h['ref_accession']} ({h['orthology_class']})"
                        for h in hits_t
                    )
                    mode = "via_referencia_homonimo" if is_homonym else "via_referencia"
                    alert = (
                        f"HOMÔNIMO: '{raw_id}' corresponde a {len(target_order)} proteínas distintas entre "
                        f"espécies de referência ({species_summary}) — confirme a descrição antes de usar."
                        if is_homonym
                        else ""
                    )
                    resolved_entries.append(
                        (
                            item,
                            tacc,
                            mode,
                            species_summary,
                            best["ref_gene"] or best["ref_accession"],
                            best["orthology_class"],
                            alert,
                        )
                    )
                    accs_needed.add(tacc)
            else:
                n_inputs_not_found += 1
                # Verifica busca textual FTS5 para sugerir candidatos (ex.: CYP51 no Pb18) sem atribuir falso match
                fts_tokens = re.findall(r"[A-Za-z0-9_.\-:]+", raw_id)
                sugg_accs: List[str] = []
                sugg_alert = ""
                if fts_tokens:
                    fts_expr = " AND ".join(f'"{t}"*' for t in fts_tokens[:6])
                    try:
                        fts_hits = conn.execute(
                            """
                            SELECT accession FROM search_fts
                            WHERE species_id = ? AND search_fts MATCH ?
                            ORDER BY rank LIMIT 5
                            """,
                            (species_id, fts_expr),
                        ).fetchall()
                        sugg_accs = [str(r["accession"]) for r in fts_hits]
                    except sqlite3.OperationalError:
                        sugg_accs = []
                if sugg_accs:
                    ex_str = ", ".join(sugg_accs[:3])
                    sugg_alert = (
                        f"Não encontrado por ID/gene exato — a busca textual encontra {len(sugg_accs)}+ "
                        f"candidato(s) (ex.: {ex_str}). Confira na aba Explorar & Buscar."
                    )
                resolved_entries.append((item, None, "nao_encontrado", "", "", "", sugg_alert))

        prot_map: Dict[str, Dict[str, Any]] = {}
        egg_map: Dict[str, Dict[str, Any]] = {}
        ortho_map: Dict[str, Dict[str, Dict[str, Any]]] = {}
        deep_map: Dict[str, List[str]] = {}
        exp_map: Dict[str, Dict[str, Dict[str, Any]]] = {}
        exp_layers: List[str] = []

        if accs_needed:
            acc_list = sorted(accs_needed)
            ph = ",".join("?" for _ in acc_list)
            for r in conn.execute(
                f"SELECT * FROM proteins WHERE species_id = ? AND accession IN ({ph})",
                [species_id] + acc_list,
            ).fetchall():
                prot_map[r["accession"]] = dict(r)

            for r in conn.execute(
                f"SELECT * FROM eggnog_putative WHERE species_id = ? AND accession IN ({ph})",
                [species_id] + acc_list,
            ).fetchall():
                egg_map[r["accession"]] = dict(r)

            for r in conn.execute(
                f"SELECT * FROM orthologs WHERE species_id = ? AND accession IN ({ph})",
                [species_id] + acc_list,
            ).fetchall():
                ortho_map.setdefault(r["accession"], {})[r["ref_species"]] = dict(r)

            for r in conn.execute(
                f"""
                SELECT accession, hit_id, hit_name, source FROM deep_discovery
                WHERE species_id = ? AND accession IN ({ph})
                UNION
                SELECT accession, hit_id, hit_name, source FROM proj.user_deep_discovery
                WHERE species_id = ? AND accession IN ({ph})
                """,
                [species_id] + acc_list + [species_id] + acc_list,
            ).fetchall():
                deep_map.setdefault(r["accession"], []).append(f"{r['hit_id']} [{r['source']}] ({r['hit_name']})")

            if include_experiment_id and include_experiment_id != "__none__":
                for r in conn.execute(
                    f"SELECT * FROM proj.experiment_values WHERE exp_id = ? AND accession IN ({ph})",
                    [include_experiment_id] + acc_list,
                ).fetchall():
                    exp_map.setdefault(r["accession"], {})[r["layer"]] = dict(r)
                    if r["layer"] not in exp_layers:
                        exp_layers.append(r["layer"])

        annotated_rows: List[Dict[str, Any]] = []
        for item, acc, match_mode, match_sp_ref, match_gene_ref, match_cls, match_alert in resolved_entries:
            out: Dict[str, Any] = {
                "input_id": item.get(id_field, ""),
                "modo_match": match_mode,
                "match_especie_ref": match_sp_ref,
                "match_gene_ref": match_gene_ref,
                "match_classe_ortologia": match_cls,
                "match_alerta": match_alert,
                "accession": acc or "",
            }
            for k, v in item.items():
                if k != id_field:
                    out[f"input_{k}"] = v

            if acc and acc in prot_map:
                p = prot_map[acc]
                e = egg_map.get(acc, {})
                om = ortho_map.get(acc, {})
                out.update(
                    {
                        "N1_review_status": p.get("review_status", "unreviewed"),
                        "N1_locus_tag": p["locus_tag"],
                        "N1_gene_name": p["gene_name"],
                        "N1_sinonimos": p.get("gene_synonyms", ""),
                        "N1_descricao_uniprot": p["description"],
                        "N1_uncharacterized": bool(p["is_uncharacterized"]),
                        "N1_comprimento_aa": p["length"],
                        "N1_helices_TM": p["tm_count"],
                        "N1_alerta_TM": "SIM (>=1 TM)" if p["tm_count"] >= 1 else "Não",
                        "N1_peptideo_sinal": bool(p["has_signal_peptide"]),
                        "N1_pfam_uniprot": p["pfam_ids"],
                        "N1_interpro_uniprot": p["interpro_ids"],
                        "N1_go_uniprot_n": p["go_uniprot_count"],
                    }
                )
                for ref in refs:
                    rid, sc = ref["ref_species"], ref["short_code"]
                    oh = om.get(rid, {})
                    gene_or_acc = oh.get("ref_gene") or oh.get("ref_accession") or ""
                    out[f"N2_{sc}_ortologo"] = gene_or_acc
                    out[f"N2_{sc}_classe"] = oh.get("orthology_class", "sem hit")
                    out[f"N2_{sc}_bits"] = oh.get("bitscore")
                out.update(
                    {
                        "N3_eggnog_nome_putativo": e.get("preferred_name", ""),
                        "N3_eggnog_descricao_putativa": e.get("description", ""),
                        "N3_eggnog_COG": e.get("cog_category", ""),
                        "N3_eggnog_PFAMs": e.get("pfams", ""),
                        "N4_interpro_cache": "; ".join(sorted(set(deep_map.get(acc, [])))),
                    }
                )
                if exp_layers:
                    em = exp_map.get(acc, {})
                    for lyr in exp_layers:
                        ev = em.get(lyr)
                        out[f"EXP_{lyr}_logFC"] = ev["logfc"] if ev else None
                        out[f"EXP_{lyr}_adjP"] = ev["adj_p"] if ev else None
                        out[f"EXP_{lyr}_status"] = ev["status"] if ev else ""
                        out[f"EXP_{lyr}_n_prec"] = ev["n_precursors"] if ev else None
            annotated_rows.append(out)

        return {
            "species_id": species_id,
            "n_inputs": n_inputs,
            "n_total": len(annotated_rows),
            "n_resolved": n_inputs_resolved,
            "n_not_found": n_inputs_not_found,
            "n_homonym_inputs": len(homonym_warnings),
            "homonym_warnings": homonym_warnings,
            "rows": annotated_rows,
        }
    finally:
        conn.close()


def build_audited_excel_bytes(
    db_path: str | Path,
    annotated_rows: List[Dict[str, Any]],
    context_note: str = "",
) -> bytes:
    """Gera planilha Excel (.xlsx) auditada com 3 abas: LEIA_PROVENIENCIA, Tabela_Completa, Uncharacterized_Prioritarias."""
    wb = openpyxl.Workbook()
    conn = open_dict_readonly(db_path)
    try:
        meta = {r["key"]: r["value"] for r in conn.execute("SELECT key, value FROM atlas_meta").fetchall()}
    finally:
        conn.close()

    ws_meta = wb.active
    ws_meta.title = "LEIA_PROVENIENCIA"
    title_font = Font(bold=True, size=13, color="FFFFFF")
    header_fill = PatternFill("solid", fgColor="1E3A5F")
    section_fill = PatternFill("solid", fgColor="E8EEF5")
    bold_font = Font(bold=True)

    ws_meta["A1"] = "Dicionário de Ortologia Fúngica — Relatório Auditado"
    ws_meta["A1"].font = title_font
    ws_meta["A1"].fill = header_fill
    ws_meta.merge_cells("A1:B1")

    n_hom = sum(1 for r in annotated_rows if r.get("modo_match") == "via_referencia_homonimo")
    provenance_rows = [
        ("Data de exportação (UTC)", dt.datetime.now(dt.timezone.utc).isoformat()),
        ("Versão do aplicativo", __version__),
        ("Versão do schema do banco", meta.get("schema_version", "")),
        ("Build do banco (UTC)", meta.get("build_timestamp_utc", "")),
        ("Espécie-alvo", meta.get("default_species_id", "")),
        ("Método de ortologia (Nível 2)", meta.get("orthology_method", "")),
        ("Total de linhas exportadas", str(len(annotated_rows))),
        ("Linhas sinalizadas como homônimo", str(n_hom)),
        ("Contexto da consulta", context_note or "Exportação em lote via Dicionário de Ortologia"),
        ("", ""),
        ("ESCALA DE CONFIANÇA (COMO LER AS COLUNAS)", ""),
        ("Nível 1 (N1_*)", "Anotação UniProt oficial (verifique N1_review_status: reviewed/Swiss-Prot vs. unreviewed/TrEMBL), topologia (hélices TM, peptídeo sinal) e GO UniProt."),
        ("Nível 2 (N2_*)", "Ortologia DIAMOND RBH bidirecional (1:1, 1:1 parcial, ambíguo, família, sem hit). Confira match_especie_ref e match_alerta para homônimos."),
        ("Nível 3 (N3_*)", "eggNOG putativo (gênero alvo excluído). SOMENTE para leitura exploratória — GO omitido por governança."),
        ("Nível 4 (N4_*)", "Descoberta de domínios (InterPro HMM / InterPro-N Deep Learning / Foldseek). Predição computacional — hipótese a validar."),
        ("Alerta de membrana (N1_helices_TM)", "Proteínas integrais de membrana (>=1 TM) podem apresentar recuperação diferencial em proteômica de extração total."),
        ("Licenças e atribuição", meta.get("license_notice", "")),
    ]
    for idx, (k, v) in enumerate(provenance_rows, start=3):
        ws_meta.cell(row=idx, column=1, value=k).font = bold_font
        ws_meta.cell(row=idx, column=2, value=v)
        if k.startswith("ESCALA"):
            ws_meta.cell(row=idx, column=1).fill = section_fill
            ws_meta.cell(row=idx, column=2).fill = section_fill
        ws_meta.cell(row=idx, column=2).alignment = Alignment(wrap_text=True)

    ws_meta.column_dimensions["A"].width = 34
    ws_meta.column_dimensions["B"].width = 96

    def _fill_table_sheet(ws, rows: List[Dict[str, Any]]) -> None:
        if not rows:
            ws["A1"] = "Nenhum registro nesta seleção."
            return
        cols = list(rows[0].keys())
        fills = {
            "N1_": PatternFill("solid", fgColor="1E4E79"),
            "N2_": PatternFill("solid", fgColor="2E75B6"),
            "N3_": PatternFill("solid", fgColor="833C0C"),
            "N4_": PatternFill("solid", fgColor="5B2C6F"),
            "EXP_": PatternFill("solid", fgColor="1D6F42"),
        }
        default_fill = PatternFill("solid", fgColor="334155")

        for c_idx, col_name in enumerate(cols, start=1):
            cell = ws.cell(row=1, column=c_idx, value=col_name)
            cell.font = Font(bold=True, color="FFFFFF")
            fill = default_fill
            for pref, fl in fills.items():
                if col_name.startswith(pref):
                    fill = fl
                    break
            cell.fill = fill

        for r_idx, row in enumerate(rows, start=2):
            for c_idx, col_name in enumerate(cols, start=1):
                val = row.get(col_name)
                if isinstance(val, float) and pd.isna(val):
                    val = None
                ws.cell(row=r_idx, column=c_idx, value=val)

        ws.freeze_panes = "A2"
        ws.auto_filter.ref = f"A1:{get_column_letter(len(cols))}{len(rows) + 1}"
        for c_idx, col_name in enumerate(cols, start=1):
            width = min(max(len(col_name) + 3, 14), 44)
            ws.column_dimensions[get_column_letter(c_idx)].width = width

    ws_all = wb.create_sheet("Tabela_Completa")
    _fill_table_sheet(ws_all, annotated_rows)

    ws_unchar = wb.create_sheet("Uncharacterized_Prioritarias")
    unchar_rows = [r for r in annotated_rows if r.get("N1_uncharacterized") is True]
    _fill_table_sheet(ws_unchar, unchar_rows)

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
