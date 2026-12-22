"""CLI instantânea sobre o SQLite do Dicionário de Ortologia (sempre informa banco e espécie)."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import List, Optional

from ..app.registry import AtlasRegistry
from ..builder.schema import default_projects_db_path
from ..services.query_service import get_overview, get_protein_detail, search_proteins


def _resolve_cli_db(db_arg: Optional[str], species_arg: Optional[str], projects_db: Path) -> Path:
    if db_arg:
        return Path(db_arg).resolve()
    data_dir = Path(__file__).resolve().parents[3] / "data"
    registry = AtlasRegistry(data_dir=data_dir, projects_db=projects_db)
    return registry.resolve(species_arg)


def main(argv: List[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Consulta rápida ao Dicionário de Ortologia (SQLite).")
    parser.add_argument("termo", help="Gene (RIM101, ERG2, orf19.922), acesso UniProt, locus tag, Pfam ou termo.")
    parser.add_argument("--species", default=None, help="Espécie/banco (ex.: pb18, sb5110, calbicans). Padrão: Pb18 se disponível.")
    parser.add_argument("--db", default=None, help="Caminho explícito para um arquivo .sqlite de dicionário.")
    parser.add_argument("--projects-db", default=None, help="Caminho opcional para projetos.sqlite.")
    parser.add_argument("--limit", type=int, default=10, help="Máximo de proteínas exibidas.")
    args = parser.parse_args(argv)

    proj_db = Path(args.projects_db).resolve() if args.projects_db else default_projects_db_path()
    try:
        db_path = _resolve_cli_db(args.db, args.species, proj_db)
    except (KeyError, FileNotFoundError) as exc:
        print(f"[ERRO] {exc}", file=sys.stderr)
        return 1

    ov = get_overview(db_path, projects_db_path=proj_db)
    sp_cat = next((s for s in ov["species_catalog"] if s["species_id"] == ov["species_id"]), {})
    sp_label = f"{sp_cat.get('scientific_name', ov['species_id'])} {sp_cat.get('strain', '')}".strip()
    print(f"[Banco: {db_path.name} | Espécie: {sp_label} ({ov['species_id']})]")
    print()

    res = search_proteins(db_path, q=args.termo, limit=args.limit, projects_db_path=proj_db)
    if res["ref_matches"]:
        print("=== Correspondências nas espécies de referência ===")
        for rm in res["ref_matches"][:10]:
            tgt = rm["target_accession"] or "sem hit"
            bits = "—" if rm["bitscore"] is None else f"{rm['bitscore']:.0f} bits"
            print(f"  [{rm.get('short_code') or rm['ref_species']}] {rm['ref_gene'] or rm['ref_accession']} -> {tgt} ({bits}, {rm['orthology_class']})")
        print()

    if not res["results"]:
        print(f"Nada encontrado para '{args.termo}' em {ov['species_id']}.")
        return 0

    for item in res["results"][: args.limit]:
        det = get_protein_detail(db_path, item["accession"], projects_db_path=proj_db)
        if not det:
            continue
        p = det["level1_reference"]
        print(
            f"[N1:{p['review_status']}] {p['accession']} ({p['locus_tag'] or p['gene_name']}) — "
            f"{p['description']} | {p['length']} aa | TM={p['tm_count']} | GO={p['go_uniprot_count']}"
        )
        if det["experiments"]:
            for ev in det["experiments"]:
                fc = "—" if ev["logfc"] is None else f"{ev['logfc']:+.2f}"
                print(f"     [EXP:{ev['layer']}] logFC={fc} status={ev['status']} n_prec={ev['n_precursors']}")
        for o in det["level2_orthologs"]:
            if o["orthology_class"] == "sem hit":
                print(f"     [N2:{o['short_code']}] sem hit")
            else:
                g = o["ref_gene"] or o["ref_accession"]
                print(f"     [N2:{o['short_code']}] {g:<14} {o['bitscore']:6.0f} bits  {o['orthology_class']}")
        if det["level3_eggnog"]:
            eg = det["level3_eggnog"]
            print(f"     [N3:eggNOG putativo] nome={eg['preferred_name'] or '—'} | COG={eg['cog_category'] or '—'} | PFAM={eg['pfams'] or '—'}")
        if det["level4_discovery"]["hits"]:
            n4 = len(det["level4_discovery"]["hits"])
            print(f"     [N4:Descoberta] {n4} hit(s) em cache InterPro/InterPro-N")
        for al in det["alerts"]:
            print(f"     [!] {al['title']}")
        print()
    return 0


if __name__ == "__main__":
    sys.exit(main())
