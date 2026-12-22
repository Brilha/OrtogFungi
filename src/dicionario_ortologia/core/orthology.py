"""Motor de classificação de ortologia por Melhor Hit Recíproco (RBH).

Generalizado a partir de ``legacy_reference/classificar.py`` para suportar
qualquer espécie-alvo e qualquer conjunto de espécies de referência,
preservando 100% de compatibilidade com a regra pré-registrada original.
"""

from __future__ import annotations

import glob
import os
from pathlib import Path
from typing import Tuple

import pandas as pd

DIAMOND_COLS = ["q", "s", "pident", "length", "qlen", "slen", "evalue", "bits"]


def extract_uniprot_accession(raw_id: str) -> str:
    """Extrai o acesso UniProt de cabeçalhos tipo ``sp|C1GB49|LIS1_PARBD``."""
    token = str(raw_id).strip().split()[0]
    parts = token.split("|")
    if len(parts) >= 2 and parts[1]:
        return parts[1]
    return token


def parse_uniprot_fasta(fasta_path: str | Path) -> pd.DataFrame:
    """Lê um FASTA no padrão UniProt e retorna metadados + comprimento em aa."""
    records = []
    cur = None
    seq_len = 0

    with open(fasta_path, "r", encoding="utf-8") as fh:
        for line in fh:
            if line.startswith(">"):
                if cur is not None:
                    cur["length"] = seq_len
                    records.append(cur)
                header = line[1:].strip()
                tok = header.split()[0]
                ac = extract_uniprot_accession(tok)
                review_status = "reviewed" if tok.startswith("sp|") else "unreviewed"
                gn = header.split(" GN=")[1].split()[0] if " GN=" in header else ""
                desc = header.split(" ", 1)[1].split(" OS=")[0] if " " in header else ""
                cur = {
                    "id": tok,
                    "accession": ac,
                    "review_status": review_status,
                    "gene": gn,
                    "description": desc,
                    "length": 0,
                }
                seq_len = 0
            elif cur is not None:
                seq_len += len(line.strip())

    if cur is not None:
        cur["length"] = seq_len
        records.append(cur)

    return pd.DataFrame(records)


def best_hits(df: pd.DataFrame) -> pd.DataFrame:
    """Retorna melhor hit e bitscore do segundo alvo distinto por consulta.

    Mantém a mesma regra de ``legacy_reference/classificar.py``:
    ordena por ``(q, bits)``, remove duplicatas ``(q, s)``, pega o 1º hit e o
    bitscore do 2º hit (``bits2``), sinalizando empates no topo.
    """
    if df.empty:
        return pd.DataFrame(
            columns=["s", "pident", "length", "qlen", "slen", "evalue", "bits", "bits2", "empate"]
        ).set_index(pd.Index([], name="q"))

    ordered = df.sort_values(["q", "bits"], ascending=[True, False]).drop_duplicates(["q", "s"])
    grouped = ordered.groupby("q", sort=False)
    top = grouped.head(1).set_index("q")
    second = grouped.nth(1).set_index("q")["bits"].rename("bits2")
    top = top.join(second)
    top["empate"] = top["bits2"] == top["bits"]
    return top


def find_reference_fasta(references_dir: str | Path, ref_id: str) -> Path:
    """Localiza o arquivo ``.fasta`` dentro de ``<references_dir>/<ref_id>/``."""
    pattern = os.path.join(str(references_dir), ref_id, "*.fasta")
    matches = sorted(glob.glob(pattern))
    if not matches:
        raise FileNotFoundError(f"Nenhum FASTA encontrado para referência '{ref_id}' em {pattern}")
    return Path(matches[0])


def classify_rbh_pair(
    target_df: pd.DataFrame,
    ref_df: pd.DataFrame,
    ref_id: str,
    fw_tsv: str | Path,
    rv_tsv: str | Path,
    coverage_min: float = 0.5,
    ambiguity_ratio: float = 0.9,
) -> Tuple[pd.DataFrame, pd.DataFrame]:
    """Classifica ortologia alvo × referência nos dois sentidos.

    Retorna:
        ``(target_centric_df, ref_centric_df)``
    """
    fw = pd.read_csv(fw_tsv, sep="\t", names=DIAMOND_COLS)
    rv = pd.read_csv(rv_tsv, sep="\t", names=DIAMOND_COLS)
    bf = best_hits(fw)
    br = best_hits(rv)

    back_map = br["s"].to_dict()
    emp_rev = br["empate"].to_dict()
    fwd_map = bf["s"].to_dict()

    def _classify(target_seq_id: str, hit) -> Tuple[str, float | None]:
        if hit is None:
            return "sem hit", None
        cob = min(float(hit["length"]) / float(hit["qlen"]), float(hit["length"]) / float(hit["slen"]))
        if back_map.get(hit["s"]) != target_seq_id:
            return "família", cob
        bits2 = hit["bits2"]
        if (
            bool(hit["empate"])
            or bool(emp_rev.get(hit["s"], False))
            or (pd.notna(bits2) and float(bits2) >= ambiguity_ratio * float(hit["bits"]))
        ):
            return "ambíguo", cob
        return ("1:1" if cob >= coverage_min else "1:1 parcial"), cob

    ref_info = ref_df.set_index("id")
    target_acc_map = dict(zip(target_df["id"], target_df["accession"]))

    target_rows = []
    class_by_target_id = {}
    for target_seq_id in target_df["id"]:
        h = bf.loc[target_seq_id] if target_seq_id in bf.index else None
        cls, cob = _classify(target_seq_id, h)
        class_by_target_id[target_seq_id] = cls
        if h is not None:
            r_meta = ref_info.loc[h["s"]]
            target_rows.append(
                {
                    "target_id": target_seq_id,
                    "accession": target_acc_map[target_seq_id],
                    "ref_species": ref_id,
                    "ref_accession": str(r_meta["accession"]),
                    "ref_gene": str(r_meta["gene"]),
                    "ref_description": str(r_meta["description"]),
                    "bitscore": float(h["bits"]),
                    "bitscore_2nd": None if pd.isna(h["bits2"]) else float(h["bits2"]),
                    "pident": float(h["pident"]),
                    "evalue": float(h["evalue"]),
                    "coverage_min": cob,
                    "orthology_class": cls,
                }
            )
        else:
            target_rows.append(
                {
                    "target_id": target_seq_id,
                    "accession": target_acc_map[target_seq_id],
                    "ref_species": ref_id,
                    "ref_accession": "",
                    "ref_gene": "",
                    "ref_description": "",
                    "bitscore": None,
                    "bitscore_2nd": None,
                    "pident": None,
                    "evalue": None,
                    "coverage_min": None,
                    "orthology_class": "sem hit",
                }
            )

    ref_rows = []
    for _, r in ref_df.iterrows():
        rid = r["id"]
        h = br.loc[rid] if rid in br.index else None
        if h is None:
            cls = "sem hit"
            target_seq_id = ""
            target_acc = ""
            bits = None
            bits2 = None
            pident = None
        else:
            target_seq_id = str(h["s"])
            target_acc = target_acc_map.get(target_seq_id, "")
            cls = class_by_target_id[target_seq_id] if fwd_map.get(target_seq_id) == rid else "família"
            bits = float(h["bits"])
            bits2 = None if pd.isna(h["bits2"]) else float(h["bits2"])
            pident = float(h["pident"])

        ref_rows.append(
            {
                "ref_species": ref_id,
                "ref_accession": str(r["accession"]),
                "ref_gene": str(r["gene"]),
                "ref_description": str(r["description"]),
                "target_accession": target_acc,
                "bitscore": bits,
                "bitscore_2nd_in_target": bits2,
                "pident": pident,
                "orthology_class": cls,
            }
        )

    return pd.DataFrame(target_rows), pd.DataFrame(ref_rows)
