"""CLI auxiliar para baixar e validar bancos SQLite oficiais (delegando para release_service)."""

from __future__ import annotations

import argparse
from pathlib import Path
from typing import Any, Dict, List, Optional

from dicionario_ortologia.services.release_service import (
    download_release_zip_and_restore,
    load_release_sources,
    restore_databases_from_zip,
)

PKG_ROOT = Path(__file__).resolve().parents[1]


def download_and_restore(
    data_dir: Optional[Path] = None,
    url: Optional[str] = None,
    local_zip: Optional[Path] = None,
    config_path: Optional[Path] = None,
    skip_hash_check: bool = False,
) -> Dict[str, Any]:
    target_data = (data_dir or (PKG_ROOT / "data")).resolve()
    if local_zip:
        cfg = load_release_sources(config_path.parent.parent if config_path else PKG_ROOT)
        exp_zip = None if skip_hash_check else (cfg.get("zip_sha256") or None)
        exp_dbs = None if skip_hash_check else (cfg.get("databases") or None)
        return restore_databases_from_zip(Path(local_zip), target_data, exp_zip, exp_dbs)
    return download_release_zip_and_restore(target_data, PKG_ROOT, url=url, skip_hash_check=skip_hash_check)


def main(argv: List[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Baixa e valida bancos SQLite oficiais em data/.")
    parser.add_argument("--url", default=None, help="URL direta do .zip na GitHub Release.")
    parser.add_argument("--local-zip", default=None, help="Caminho para .zip local (instalação offline).")
    parser.add_argument("--data-dir", default=None, help="Pasta de destino (padrão: data/).")
    parser.add_argument("--skip-hash-check", action="store_true", help="Ignora conferência contra release_sources.json.")
    args = parser.parse_args(argv)

    res = download_and_restore(
        data_dir=Path(args.data_dir) if args.data_dir else None,
        url=args.url,
        local_zip=Path(args.local_zip) if args.local_zip else None,
        skip_hash_check=args.skip_hash_check,
    )
    print(f"[OK] {len(res['databases'])} banco(s) restaurados e verificados por SHA-256 em data/:")
    for name, sha in sorted(res["databases"].items()):
        print(f"     - {name} ({sha[:16]}...)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
