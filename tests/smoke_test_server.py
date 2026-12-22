"""Smoke test ao vivo v1.0: 3 bancos RO limpos, RIM101 #1=C1FYT8, capabilities, UniProt, CYP51/ATRR/orf19 e InterPro-N."""

from __future__ import annotations

import subprocess
import sys
import tempfile
import time
from pathlib import Path

import httpx

from dicionario_ortologia.core.parsers import sha256_file


def main() -> int:
    port = 18770
    base = f"http://127.0.0.1:{port}"
    data_dir = Path("data")
    sb_db = data_dir / "sb5110_dicionario_v1.0.sqlite"
    sha_sb_before = sha256_file(sb_db)

    with tempfile.TemporaryDirectory(prefix="dicionario_smoke_v10_") as tmpd:
        proj_db = Path(tmpd) / "projetos.sqlite"
        proc = subprocess.Popen(
            [
                sys.executable,
                "-m",
                "dicionario_ortologia.app.server",
                "--data-dir",
                "data",
                "--projects-db",
                str(proj_db),
                "--port",
                str(port),
            ],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        try:
            ready = False
            for _ in range(50):
                try:
                    if httpx.get(f"{base}/api/health", timeout=1.0).status_code == 200:
                        ready = True
                        break
                except Exception:
                    time.sleep(0.2)
            if not ready:
                print("[ERRO] Servidor não respondeu a tempo.")
                return 1

            r_home = httpx.get(f"{base}/", timeout=5.0)
            r_js = httpx.get(f"{base}/static/app.js", timeout=5.0)
            r_dbs = httpx.get(f"{base}/api/databases", timeout=5.0)
            r_cap = httpx.get(f"{base}/api/system/capabilities", timeout=5.0)
            db_ids = [d["db_id"] for d in r_dbs.json()["databases"]]
            assert db_ids == [
                "pb18_dicionario_v1.0",
                "sb5110_dicionario_v1.0",
                "calbicans_dicionario_v1.0",
            ], f"Bancos inesperados: {db_ids}"
            assert "no-cache" in r_js.headers.get("cache-control", "")
            print(f"UI: HTTP {r_home.status_code} ({len(r_home.text)} B) | v={r_cap.json()['version']}")

            # 1) Escada de Confiança na busca: RIM101 no Pb18 DEVE retornar C1FYT8 (PADG_00964) em #1!
            r_rim = httpx.get(f"{base}/api/search", params={"db_id": "pb18_dicionario_v1.0", "q": "RIM101"}, timeout=5.0)
            top_rim = r_rim.json()["results"][0]
            assert top_rim["accession"] == "C1FYT8", f"Esperado C1FYT8 em #1, veio {top_rim['accession']}"
            print(f"RIM101 #1 (Pb18): {top_rim['accession']} ({top_rim['locus_tag']}) OK")

            # 2) Verificador ao vivo UniProtKB (X-Total-Results -> ZERO alarme falso em Candida!)
            r_upd = httpx.get(f"{base}/api/updates/check", timeout=25.0)
            assert r_upd.status_code == 200 and r_upd.json()["n_checked"] == 3
            upd_items = r_upd.json()["items"]
            statuses = [(x["species_id"], x["status"], x["remote"]["protein_count"] if x["remote"] else None) for x in upd_items]
            print(f"UNIPROTKB STATUS (X-Total-Results): {statuses}")
            assert all(x["status"] == "atualizado" for x in upd_items), f"Esperado todos atualizados (sem alarme falso): {statuses}"

            r_rel = httpx.get(f"{base}/api/releases/latest", timeout=5.0)
            assert r_rel.status_code == 200
            print(f"GITHUB RELEASE CHECK: {r_rel.json()['status']}")

            # 3) CYP51 + ATRR + orf19.922
            r_cyp = httpx.post(f"{base}/api/batch/annotate", json={"ids": ["CYP51", "ATRR"], "db_id": "pb18_dicionario_v1.0"}, timeout=5.0)
            cyp_rows = r_cyp.json()["rows"]
            cyp_row = next(r for r in cyp_rows if r["input_id"] == "CYP51")
            assert cyp_row["modo_match"] == "nao_encontrado" and "busca textual encontra" in cyp_row["match_alerta"]
            assert {r["accession"] for r in cyp_rows if r["input_id"] == "ATRR"} == {"C1G5X0", "C1GBE9"}

            r_ca = httpx.get(f"{base}/api/search", params={"db_id": "calbicans_dicionario_v1.0", "q": "orf19.922"}, timeout=5.0)
            assert r_ca.json()["results"][0]["accession"] == "P10613"
            print("LOTE (CYP51 + ATRR) e CANDIDA (orf19.922 -> P10613) OK")

            # 4) InterPro-N ao vivo em Sb5110 gravando em projetos.sqlite sem tocar no dicionário RO
            r_disc = httpx.post(f"{base}/api/protein/A0A0C2EJT9/discover", params={"db_id": "sb5110_dicionario_v1.0"}, timeout=30.0)
            assert r_disc.status_code == 200
            assert sha256_file(sb_db) == sha_sb_before
            print(f"DISCOVER Sb5110 ao vivo + SHA-256 RO preservado ({sha_sb_before[:16]}...) OK")

            print("[SMOKE TEST v1.0 PASS]")
            return 0
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()


if __name__ == "__main__":
    raise SystemExit(main())
