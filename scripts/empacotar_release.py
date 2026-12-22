"""Empacota os bancos SQLite em data/ num único .zip auditado por SHA-256 para GitHub Releases."""

from __future__ import annotations

import argparse
import datetime as dt
import json
import zipfile
from pathlib import Path
from typing import Any, Dict, List

from dicionario_ortologia import __version__
from dicionario_ortologia.core.parsers import sha256_file

PKG_ROOT = Path(__file__).resolve().parents[1]


def package_databases(
    data_dir: Path | None = None,
    out_dir: Path | None = None,
    update_release_sources: bool = True,
) -> Dict[str, Any]:
    src_data = (data_dir or (PKG_ROOT / "data")).resolve()
    dst_dir = (out_dir or (PKG_ROOT / "release_dist")).resolve()
    dst_dir.mkdir(parents=True, exist_ok=True)

    sqlite_files = sorted(src_data.glob("*.sqlite"))
    if not sqlite_files:
        raise FileNotFoundError(f"Nenhum banco *.sqlite encontrado em {src_data}.")

    zip_name = f"dicionario_ortologia_bancos_v{__version__}.zip"
    zip_path = dst_dir / zip_name

    db_entries: List[Dict[str, Any]] = []
    manifest_files = sorted(src_data.glob("*_manifesto.json"))
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        for dbp in sqlite_files:
            zf.write(dbp, arcname=dbp.name)
            db_entries.append(
                {
                    "filename": dbp.name,
                    "bytes": dbp.stat().st_size,
                    "sha256": sha256_file(dbp),
                }
            )
        for mp in manifest_files:
            zf.write(mp, arcname=mp.name)

    zip_sha = sha256_file(zip_path)
    zip_bytes = zip_path.stat().st_size
    uncompressed_total = sum(e["bytes"] for e in db_entries)

    manifest = {
        "package_version": __version__,
        "created_at_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
        "zip_filename": zip_name,
        "zip_bytes": zip_bytes,
        "zip_sha256": zip_sha,
        "uncompressed_sqlite_bytes": uncompressed_total,
        "databases": db_entries,
    }
    (dst_dir / "manifesto_release.json").write_text(json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8")

    if update_release_sources:
        rs_path = PKG_ROOT / "configs" / "release_sources.json"
        existing_url = ""
        existing_repo = ""
        if rs_path.exists():
            try:
                old_rs = json.loads(rs_path.read_text(encoding="utf-8"))
                existing_url = str(old_rs.get("download_url") or "")
                existing_repo = str(old_rs.get("github_repo") or "")
            except Exception:
                existing_url = ""
                existing_repo = ""
        rs_payload = {
            "version": __version__,
            "github_repo": existing_repo,
            "download_url": existing_url,
            "zip_filename": zip_name,
            "zip_sha256": zip_sha,
            "databases": {e["filename"]: e["sha256"] for e in db_entries},
            "note": (
                "Preencha 'github_repo' (ex.: 'usuario/dicionario-ortologia-fungica') e/ou 'download_url' "
                "com o link do asset .zip na aba Releases do GitHub."
            ),
        }
        rs_path.write_text(json.dumps(rs_payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    return {"zip_path": str(zip_path), "manifest": manifest}


def main(argv: List[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Empacota bancos SQLite para distribuição via GitHub Releases.")
    parser.add_argument("--data-dir", default=None)
    parser.add_argument("--out-dir", default=None)
    parser.add_argument("--no-update-config", action="store_true")
    args = parser.parse_args(argv)

    res = package_databases(
        data_dir=Path(args.data_dir) if args.data_dir else None,
        out_dir=Path(args.out_dir) if args.out_dir else None,
        update_release_sources=not args.no_update_config,
    )
    m = res["manifest"]
    print(f"[OK] Pacote criado: {res['zip_path']}")
    print(
        f"     Compactado: {m['zip_bytes']/1e6:.2f} MB (original: {m['uncompressed_sqlite_bytes']/1e6:.2f} MB) | "
        f"SHA-256: {m['zip_sha256'][:16]}..."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
