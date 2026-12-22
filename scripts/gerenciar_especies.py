"""Assistente portátil de gestão de espécies (v1.0): verificar UniProtKB, reconstruir (--refresh) e adicionar espécies.

Subcomandos:
  - ``verificar``   : compara bancos em ``data/`` com a contagem real entregue hoje pelo UniProtKB.
  - ``reconstruir`` : reconstrói Pb18, Sb5110 e/ou Calbicans em ``data/*_dicionario_v1.0.sqlite``.
                      Use ``--refresh`` para ignorar cache antigo e rebaixar tudo do UniProt.
  - ``adicionar``   : adiciona uma nova espécie a partir de um Proteome ID do UniProt
                      (validando ``Reference proteome``) ou FASTA proteico local.
"""

from __future__ import annotations

import argparse
import os
import shutil
import sqlite3
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

import httpx
import yaml

from dicionario_ortologia import __version__
from dicionario_ortologia.builder.build_atlas import build_atlas
from dicionario_ortologia.core.parsers import sha256_file
from dicionario_ortologia.services.uniprot_service import check_databases_updates, fetch_proteome_info

PKG_ROOT = Path(__file__).resolve().parents[1]
WORK_DIR = PKG_ROOT / "work_species"
DL_DIR = WORK_DIR / "downloads"
DMND_DIR = WORK_DIR / "dmnd"
DATA_DIR = PKG_ROOT / "data"

UNIPROT_STREAM = "https://rest.uniprot.org/uniprotkb/stream"
TOPO_FIELDS = (
    "accession,gene_names,length,ft_transmem,ft_intramem,ft_topo_dom,"
    "ft_domain,ft_region,ft_mod_res,ft_lipid,ft_transit,ft_signal,"
    "xref_pfam,xref_interpro"
)
GO_FIELDS = "accession,gene_names,go_id"
THREADS = min(12, os.cpu_count() or 4)

# Catálogo verificado de referências oficiais (todas Reference proteomes no UniProtKB)
REFERENCE_CATALOG: Dict[str, Dict[str, str]] = {
    "Hcapsulatum": {"id": "Hcapsulatum", "short": "Hc", "scientific_name": "Histoplasma capsulatum", "strain": "G186AR", "proteome_id": "UP000001631"},
    "Pb18": {"id": "Pb18", "short": "Pb", "scientific_name": "Paracoccidioides brasiliensis", "strain": "Pb18", "proteome_id": "UP000001628"},
    "Sb5110": {"id": "Sb5110", "short": "Sb", "scientific_name": "Sporothrix brasiliensis", "strain": "5110", "proteome_id": "UP000031575"},
    "Sschenckii": {"id": "Sschenckii", "short": "Ss", "scientific_name": "Sporothrix schenckii", "strain": "ATCC 58251", "proteome_id": "UP000018087"},
    "Ncrassa": {"id": "Ncrassa", "short": "Nc", "scientific_name": "Neurospora crassa", "strain": "OR74A", "proteome_id": "UP000001805"},
    "Afumigatus": {"id": "Afumigatus", "short": "Af", "scientific_name": "Aspergillus fumigatus", "strain": "Af293", "proteome_id": "UP000002530"},
    "Anidulans": {"id": "Anidulans", "short": "An", "scientific_name": "Aspergillus nidulans", "strain": "FGSC A4", "proteome_id": "UP000000560"},
    "Calbicans": {"id": "Calbicans", "short": "Ca", "scientific_name": "Candida albicans", "strain": "SC5314", "proteome_id": "UP000000559"},
    "Scerevisiae": {"id": "Scerevisiae", "short": "Sc", "scientific_name": "Saccharomyces cerevisiae", "strain": "S288C", "proteome_id": "UP000002311"},
    "Cneoformans": {"id": "Cneoformans", "short": "Cn", "scientific_name": "Cryptococcus neoformans", "strain": "H99", "proteome_id": "UP000010091"},
}

PRESETS: Dict[str, List[str]] = {
    "onygenales": ["Hcapsulatum", "Pb18", "Afumigatus", "Anidulans", "Calbicans", "Scerevisiae", "Cneoformans"],
    "sordariomycetes": ["Sschenckii", "Ncrassa", "Sb5110", "Pb18", "Hcapsulatum", "Afumigatus", "Anidulans", "Calbicans", "Scerevisiae", "Cneoformans"],
    "saccharomycetales_ctg": ["Scerevisiae", "Calbicans", "Pb18", "Sb5110", "Hcapsulatum", "Afumigatus", "Anidulans", "Cneoformans"],
}


def _find_parent_ws() -> Optional[Path]:
    for parent in PKG_ROOT.resolve().parents:
        if (parent / "dados_anotacao").exists() and (parent / "analises_exploratorias").exists():
            return parent
    return None


def _find_diamond() -> str:
    env_bin = os.environ.get("DIAMOND_BIN", "").strip()
    if env_bin and Path(env_bin).exists():
        return env_bin
    found = shutil.which("diamond")
    if found:
        return found
    home = Path.home()
    for base in (home / "miniconda3" / "envs", home / "miniforge3" / "envs", home / "anaconda3" / "envs"):
        if base.is_dir():
            for cand in sorted(base.glob("*/bin/diamond")):
                if cand.is_file():
                    return str(cand)
    raise FileNotFoundError(
        "Binário DIAMOND não encontrado no PATH. Instale com 'conda install -c bioconda diamond' "
        "ou defina DIAMOND_BIN=/caminho/para/diamond."
    )


def _download_stream(url: str, dest: Path, label: str, attempts: int = 3, refresh: bool = False) -> Path:
    if not refresh and dest.exists() and dest.stat().st_size > 1000:
        print(f"  [cache] {label}: {dest.name} ({dest.stat().st_size / 1e6:.2f} MB)")
        return dest

    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(dest.suffix + ".tmp")
    headers = {"User-Agent": f"DicionarioOrtologia/{__version__} (academic-fungal-research; no-email)", "Connection": "close"}
    limits = httpx.Limits(max_keepalive_connections=0, max_connections=4)
    timeout = httpx.Timeout(connect=30.0, read=180.0, write=30.0, pool=30.0)

    last_err: Optional[Exception] = None
    for attempt in range(1, attempts + 1):
        try:
            t0 = time.perf_counter()
            print(f"  [download {attempt}/{attempts}] {label} -> {dest.name} ...")
            with httpx.Client(headers=headers, limits=limits, timeout=timeout, follow_redirects=True) as client:
                with client.stream("GET", url) as resp:
                    resp.raise_for_status()
                    with open(tmp, "wb") as fh:
                        for chunk in resp.iter_bytes(chunk_size=131072):
                            if chunk:
                                fh.write(chunk)
            if tmp.stat().st_size < 1000:
                raise RuntimeError(f"Arquivo baixado muito pequeno ({tmp.stat().st_size} B).")
            shutil.move(str(tmp), str(dest))
            print(f"  [ok] {dest.name}: {dest.stat().st_size / 1e6:.2f} MB em {time.perf_counter() - t0:.1f}s")
            return dest
        except Exception as exc:
            last_err = exc
            if tmp.exists():
                tmp.unlink()
            print(f"  [aviso] tentativa {attempt} falhou para {label}: {exc}")
            time.sleep(2.0 * attempt)
    raise RuntimeError(f"Falha ao baixar {label}: {last_err}")


def _ensure_ref_fasta(ref_id: str, parent_ws: Optional[Path], force_uniprot: bool = False, refresh: bool = False) -> Path:
    meta = REFERENCE_CATALOG[ref_id]
    upid = meta["proteome_id"]
    if parent_ws and not force_uniprot and not refresh:
        if ref_id == "Pb18":
            p = parent_ws / "dados_anotacao" / "UP000001628_502780_UniProt2026_04.fasta"
            if p.exists():
                return p
        ref_orig = parent_ws / "analises_exploratorias" / "20261207_ortologia_referencias" / "ref" / ref_id / f"{upid}.fasta"
        if ref_orig.exists():
            return ref_orig
    dest = DL_DIR / f"{upid}_{ref_id}.fasta"
    return _download_stream(f"{UNIPROT_STREAM}?query=proteome:{upid}&format=fasta", dest, f"FASTA {ref_id} ({upid})", refresh=refresh)


def _make_dmnd(diamond: str, fasta: Path, sp_id: str, refresh: bool = False) -> Path:
    prefix = DMND_DIR / sp_id
    dmnd = Path(str(prefix) + ".dmnd")
    if not refresh and dmnd.exists() and dmnd.stat().st_size > 1000:
        return dmnd
    prefix.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run([diamond, "makedb", "--in", str(fasta), "--db", str(prefix), "--quiet"], check=True)
    return dmnd


def _run_diamond(diamond: str, query_fasta: Path, db_dmnd: Path, out_tsv: Path, refresh: bool = False) -> None:
    if not refresh and out_tsv.exists() and out_tsv.stat().st_size > 1000:
        print(f"  [cache] {out_tsv.name}")
        return
    out_tsv.parent.mkdir(parents=True, exist_ok=True)
    tmp = out_tsv.with_suffix(".tsv.tmp")
    t0 = time.perf_counter()
    subprocess.run(
        [
            diamond, "blastp", "--ultra-sensitive", "--evalue", "1e-5",
            "--max-target-seqs", "25", "--threads", str(THREADS),
            "--query", str(query_fasta), "--db", str(db_dmnd), "--out", str(tmp),
            "--outfmt", "6", "qseqid", "sseqid", "pident", "length", "qlen", "slen", "evalue", "bitscore",
            "--quiet",
        ],
        check=True,
    )
    shutil.move(str(tmp), str(out_tsv))
    print(f"  [DIAMOND] {out_tsv.name} em {time.perf_counter() - t0:.1f}s")


def cmd_verificar() -> int:
    dbs = sorted(DATA_DIR.glob("*.sqlite"))
    if not dbs:
        print(f"Nenhum banco *.sqlite encontrado em {DATA_DIR}.")
        return 1
    res = check_databases_updates(dbs)
    print(f"\nVerificação UniProt Proteomes ({res['n_checked']} bancos em data/):")
    print(f"{'Espécie':<12} {'Proteome':<13} {'Local':<24} {'UniProt atual':<24} {'Status'}")
    print("-" * 92)
    for it in res["items"]:
        loc = f"{it['local_protein_count']} ({(it['local_build_utc'] or '')[:10]})"
        rem = f"{it['remote']['protein_count']} ({it['remote']['modified']})" if it.get("remote") else "—"
        print(f"{it['species_id']:<12} {it['proteome_id']:<13} {loc:<24} {rem:<24} {it['status']}")
    print(f"\nAtualizações disponíveis: {res['n_updates_available']}")
    return 0


def _build_pb18_standalone(diamond: str, refresh: bool = False, eggnog_path: Optional[str] = None) -> Path:
    """Constrói Pb18 via UniProt; preserva eggNOG (Nível 3) se fornecido ou presente no workspace."""
    upid = "UP000001628"
    fasta = _download_stream(f"{UNIPROT_STREAM}?query=proteome:{upid}&format=fasta", DL_DIR / f"{upid}_Pb18.fasta", "FASTA Pb18", refresh=refresh)
    topo = _download_stream(f"{UNIPROT_STREAM}?query=proteome:{upid}&format=tsv&fields={TOPO_FIELDS}", DL_DIR / f"{upid}_topologia.tsv", "Topologia Pb18", refresh=refresh)
    go = _download_stream(f"{UNIPROT_STREAM}?query=proteome:{upid}&format=tsv&fields={GO_FIELDS}", DL_DIR / f"{upid}_GO.tsv", "GO Pb18", refresh=refresh)
    refs = ["Hcapsulatum", "Anidulans", "Afumigatus", "Cneoformans", "Scerevisiae", "Calbicans"]
    busca_dir = WORK_DIR / "busca_Pb18_standalone"
    dmnd_pb = _make_dmnd(diamond, fasta, "Pb18_standalone", refresh=refresh)
    ref_cfgs = []
    for r in refs:
        rf = _ensure_ref_fasta(r, parent_ws=None, force_uniprot=True, refresh=refresh)
        rd = _make_dmnd(diamond, rf, r, refresh=refresh)
        _run_diamond(diamond, fasta, rd, busca_dir / f"Pb18_vs_{r}.tsv", refresh=refresh)
        _run_diamond(diamond, rf, dmnd_pb, busca_dir / f"{r}_vs_Pb18.tsv", refresh=refresh)
        rc = dict(REFERENCE_CATALOG[r])
        rc["fasta_path"] = str(rf.relative_to(PKG_ROOT))
        ref_cfgs.append(rc)

    egg_resolved = ""
    if eggnog_path and Path(eggnog_path).exists():
        egg_resolved = str(Path(eggnog_path).resolve())
    else:
        pws = _find_parent_ws()
        if pws and (pws / "dados_anotacao" / "EggNog3_local" / "rodada3.emapper.annotations").exists():
            egg_resolved = str((pws / "dados_anotacao" / "EggNog3_local" / "rodada3.emapper.annotations").resolve())
    if not egg_resolved:
        print("[AVISO] Construindo Pb18 SEM arquivo eggNOG (Nível 3 ficará vazio; passe --eggnog <caminho> para incluí-lo).")

    cfg = {
        "schema_version": __version__,
        "ui_examples": [
            {"label": "ERG2 (esterol)", "query": "ERG2"},
            {"label": "RIM101 (pH)", "query": "RIM101"},
            {"label": "OLE1 (membrana)", "query": "OLE1"},
            {"label": "HOG1 (estresse)", "query": "HOG1"},
        ],
        "species": {
            "id": "Pb18",
            "scientific_name": "Paracoccidioides brasiliensis",
            "strain": "Pb18",
            "taxon_id": 502780,
            "excluded_genus_taxon_id": 38946,
            "proteome_id": upid,
            "uniprot_release": "uniprot_stream",
            "fasta_path": str(fasta.relative_to(PKG_ROOT)),
            "locus_tag_prefix": "PADG_",
        },
        "orthology": {
            "method": "DIAMOND blastp --ultra-sensitive --evalue 1e-5 --max-target-seqs 25",
            "coverage_min": 0.5,
            "ambiguity_ratio": 0.9,
            "references_dir": str(DL_DIR.relative_to(PKG_ROOT)),
            "searches_dir": str(busca_dir.relative_to(PKG_ROOT)),
            "target_search_prefix": "Pb18",
            "references": ref_cfgs,
        },
        "annotations": {
            "uniprot_topology_tsv": str(topo.relative_to(PKG_ROOT)),
            "uniprot_go_tsv": str(go.relative_to(PKG_ROOT)),
            "eggnog": {"annotations_path": egg_resolved, "expected_excluded_taxa": "38946", "import_go": False},
            "frozen_interpro_dir": "",
        },
        "experiments": [],
    }
    cfg_out = WORK_DIR / "pb18_standalone.yaml"
    cfg_out.parent.mkdir(parents=True, exist_ok=True)
    cfg_out.write_text(yaml.safe_dump(cfg, sort_keys=False, allow_unicode=True), encoding="utf-8")
    out_db = DATA_DIR / f"pb18_dicionario_v{__version__[:3]}.sqlite"
    build_atlas(cfg_out, out_db, workspace_root=PKG_ROOT)
    return out_db


def cmd_reconstruir(species: str, from_uniprot: bool, refresh: bool = False, eggnog_path: Optional[str] = None) -> int:
    parent_ws = _find_parent_ws()
    targets = ["calbicans", "sb5110", "pb18"] if species == "all" else [species.lower()]
    ver_tag = f"v{__version__[:3]}"

    if parent_ws and not from_uniprot and not refresh:
        cfg_map = {
            "pb18": (PKG_ROOT / "configs" / "pb18.yaml", DATA_DIR / f"pb18_dicionario_{ver_tag}.sqlite"),
            "sb5110": (PKG_ROOT / "configs" / "sb5110.yaml", DATA_DIR / f"sb5110_dicionario_{ver_tag}.sqlite"),
            "calbicans": (PKG_ROOT / "configs" / "calbicans.yaml", DATA_DIR / f"calbicans_dicionario_{ver_tag}.sqlite"),
        }
        for sp in targets:
            cfg_p, out_p = cfg_map[sp]
            t0 = time.perf_counter()
            m = build_atlas(cfg_p, out_p, workspace_root=parent_ws)
            c = m["counts"]
            print(
                f"[OK] {out_p.name}: {m['output_db_bytes']/1e6:.2f} MB | {c['proteins']} prot "
                f"(rev={c['reviewed_swissprot']}, aliases={c['aliases_indexed']}) em {time.perf_counter()-t0:.1f}s"
            )
    else:
        diamond = _find_diamond()
        for sp in targets:
            if sp == "pb18":
                out_p = _build_pb18_standalone(diamond, refresh=refresh, eggnog_path=eggnog_path)
                print(f"[OK] {out_p.name} reconstruído via UniProt (refresh={refresh}).")
            elif sp == "sb5110":
                cmd_adicionar("Sb5110", "UP000031575", "sordariomycetes", None, "SPBR_", None, refresh=refresh)
            elif sp == "calbicans":
                cmd_adicionar("Calbicans", "UP000000559", "saccharomycetales_ctg", None, "CAALFM_", None, refresh=refresh)

    for old_pat in ("*v0.1.sqlite*", "*v0.2.sqlite*", "*v0.3.sqlite*", "*v0.4.sqlite*", "*v0.4_manifesto.json", "*v0.5.sqlite*", "*v0.5_manifesto.json"):
        for p in DATA_DIR.glob(old_pat):
            p.unlink()
    return 0


def cmd_adicionar(
    sp_id: str,
    proteome_id: Optional[str],
    preset: str,
    local_fasta: Optional[str],
    locus_prefix: str,
    scientific_name_override: Optional[str],
    refresh: bool = False,
) -> int:
    diamond = _find_diamond()
    parent_ws = _find_parent_ws()
    ver_tag = f"v{__version__[:3]}"

    if not proteome_id and not local_fasta:
        raise ValueError("Informe --proteome <UPID> (UniProt) ou --fasta <arquivo.fasta>.")

    sci_name = scientific_name_override or sp_id
    strain = ""
    taxon_id = None
    topo_rel = ""
    go_rel = ""

    if local_fasta:
        src = Path(local_fasta).resolve()
        if not src.exists():
            raise FileNotFoundError(f"FASTA local não encontrado: {src}")
        fasta_dest = DL_DIR / f"custom_{sp_id}.fasta"
        fasta_dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, fasta_dest)
        upid = proteome_id or ""
    else:
        upid = str(proteome_id).strip().upper()
        info = fetch_proteome_info(upid)
        if not info["is_reference_proteome"]:
            raise RuntimeError(
                f"O proteoma {upid} ({info['scientific_name']}) tem tipo '{info['proteome_type']}' "
                "e não 'Reference proteome' — o stream do UniProtKB pode retornar vazio. Escolha o Reference proteome oficial."
            )
        sci_name = scientific_name_override or info["scientific_name"]
        strain = info["strain"]
        taxon_id = info["taxon_id"]
        fasta_dest = _download_stream(f"{UNIPROT_STREAM}?query=proteome:{upid}&format=fasta", DL_DIR / f"{upid}_{sp_id}.fasta", f"FASTA {sp_id}", refresh=refresh)
        topo_p = _download_stream(f"{UNIPROT_STREAM}?query=proteome:{upid}&format=tsv&fields={TOPO_FIELDS}", DL_DIR / f"{upid}_topologia.tsv", f"Topologia {sp_id}", refresh=refresh)
        go_p = _download_stream(f"{UNIPROT_STREAM}?query=proteome:{upid}&format=tsv&fields={GO_FIELDS}", DL_DIR / f"{upid}_GO.tsv", f"GO {sp_id}", refresh=refresh)
        topo_rel = str(topo_p.relative_to(PKG_ROOT))
        go_rel = str(go_p.relative_to(PKG_ROOT))

    ref_ids = [r for r in PRESETS[preset] if r.lower() != sp_id.lower()]
    busca_dir = WORK_DIR / f"busca_{sp_id}"
    dmnd_target = _make_dmnd(diamond, fasta_dest, sp_id, refresh=refresh)
    ref_cfgs = []
    for ref_id in ref_ids:
        rf = _ensure_ref_fasta(ref_id, parent_ws=parent_ws, force_uniprot=refresh, refresh=refresh)
        rd = _make_dmnd(diamond, rf, ref_id, refresh=refresh)
        _run_diamond(diamond, fasta_dest, rd, busca_dir / f"{sp_id}_vs_{ref_id}.tsv", refresh=refresh)
        _run_diamond(diamond, rf, dmnd_target, busca_dir / f"{ref_id}_vs_{sp_id}.tsv", refresh=refresh)
        rc = dict(REFERENCE_CATALOG[ref_id])
        rc["fasta_path"] = str(rf.resolve())
        ref_cfgs.append(rc)

    cfg = {
        "schema_version": __version__,
        "ui_examples": [
            {"label": "ERG2 (esterol)", "query": "ERG2"},
            {"label": "RIM101 (pH)", "query": "RIM101"},
            {"label": "HOG1 (estresse)", "query": "HOG1"},
            {"label": "peroxiredoxin", "query": "peroxiredoxin"},
        ],
        "species": {
            "id": sp_id,
            "scientific_name": sci_name,
            "strain": strain,
            "taxon_id": taxon_id,
            "proteome_id": upid,
            "uniprot_release": "uniprot_stream" if upid else "local_fasta",
            "fasta_path": str(fasta_dest.relative_to(PKG_ROOT)),
            "locus_tag_prefix": locus_prefix,
        },
        "orthology": {
            "method": "DIAMOND blastp --ultra-sensitive --evalue 1e-5 --max-target-seqs 25",
            "coverage_min": 0.5,
            "ambiguity_ratio": 0.9,
            "references_dir": str(DL_DIR.relative_to(PKG_ROOT)),
            "searches_dir": str(busca_dir.relative_to(PKG_ROOT)),
            "target_search_prefix": sp_id,
            "references": ref_cfgs,
        },
        "annotations": {
            "uniprot_topology_tsv": topo_rel,
            "uniprot_go_tsv": go_rel,
            "eggnog": {"annotations_path": "", "import_go": False},
            "frozen_interpro_dir": "",
        },
        "experiments": [],
    }
    cfg_path = PKG_ROOT / "configs" / f"{sp_id.lower()}_auto.yaml"
    cfg_path.write_text(yaml.safe_dump(cfg, sort_keys=False, allow_unicode=True), encoding="utf-8")
    out_db = DATA_DIR / f"{sp_id.lower()}_dicionario_{ver_tag}.sqlite"
    m = build_atlas(cfg_path, out_db, workspace_root=PKG_ROOT)
    print(f"[OK] Nova espécie construída: {out_db.name} ({m['counts']['proteins']} proteínas, {len(ref_ids)} referências).")
    return 0


def main(argv: List[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Assistente de espécies e atualizações UniProt (v1.0).")
    sub = parser.add_subparsers(dest="cmd", required=True)

    sub.add_parser("verificar", help="Verifica atualizações no UniProt para os bancos em data/.")

    p_rec = sub.add_parser("reconstruir", help="Reconstrói um ou todos os bancos do trio em data/.")
    p_rec.add_argument("--species", default="all", choices=["all", "pb18", "sb5110", "calbicans"])
    p_rec.add_argument("--from-uniprot", action="store_true", help="Baixa proteomas direto do UniProt (sem pasta pai).")
    p_rec.add_argument("--refresh", action="store_true", help="Ignora cache antigo em work_species/ e rebaixa tudo do UniProt.")
    p_rec.add_argument("--eggnog", default=None, help="Caminho opcional para .emapper.annotations (ex.: Pb18 Nível 3).")

    p_add = sub.add_parser("adicionar", help="Adiciona nova espécie por Proteome ID do UniProt ou FASTA local.")
    p_add.add_argument("--id", required=True, help="Identificador curto da espécie (ex.: Plutzii, Cauris, Sb1168).")
    p_add.add_argument("--proteome", default=None, help="Proteome ID oficial do UniProt (ex.: UP000001631).")
    p_add.add_argument("--fasta", default=None, help="Opcional: caminho para FASTA proteico local próprio.")
    p_add.add_argument("--preset", default="onygenales", choices=sorted(PRESETS.keys()))
    p_add.add_argument("--locus-prefix", default="", help="Prefixo de locus tag opcional (ex.: PAAG_).")
    p_add.add_argument("--scientific-name", default=None, help="Nome científico opcional.")
    p_add.add_argument("--refresh", action="store_true", help="Ignora cache antigo e rebaixa insumos.")

    args = parser.parse_args(argv)
    if args.cmd == "verificar":
        return cmd_verificar()
    if args.cmd == "reconstruir":
        return cmd_reconstruir(args.species, args.from_uniprot, refresh=args.refresh, eggnog_path=args.eggnog)
    if args.cmd == "adicionar":
        return cmd_adicionar(args.id, args.proteome, args.preset, args.fasta, args.locus_prefix, args.scientific_name, refresh=args.refresh)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
