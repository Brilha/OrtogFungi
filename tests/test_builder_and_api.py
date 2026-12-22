"""Testes abrangentes v1.0: dicionário RO + projetos.sqlite RW, homônimos, aliases, importação, ranking N1->N2->N3, Releases e CLI."""

from __future__ import annotations

import base64
import io
import json
import shutil
import sqlite3
from pathlib import Path

import openpyxl
import pytest
from fastapi.testclient import TestClient

from dicionario_ortologia.app.server import create_app
from dicionario_ortologia.cli.atlas_cli import main as cli_main
from dicionario_ortologia.core.parsers import sha256_file
from dicionario_ortologia.services.interpro_service import parse_interpro_n_payload
from dicionario_ortologia.services.release_service import parse_github_release_payload
from dicionario_ortologia.services.uniprot_service import parse_proteome_json, parse_uniprotkb_headers

PILOT_ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = PILOT_ROOT / "data"
PB18_DB = DATA_DIR / "pb18_dicionario_v1.0.sqlite"
SB5110_DB = DATA_DIR / "sb5110_dicionario_v1.0.sqlite"
CALB_DB = DATA_DIR / "calbicans_dicionario_v1.0.sqlite"
ALL_DBS_PRESENT = PB18_DB.exists() and SB5110_DB.exists() and CALB_DB.exists()
NO_DBS_REASON = "Bancos *.sqlite ausentes em data/ — baixe a Release (abrir_dicionario.py ou scripts/baixar_bancos.py)."


@pytest.fixture()
def isolated_env(tmp_path: Path):
    """Cria ambiente isolado com cópias dos dicionários RO e projetos.sqlite separado."""
    if not ALL_DBS_PRESENT:
        pytest.skip(NO_DBS_REASON)
    db_dir = tmp_path / "data"
    db_dir.mkdir()
    shutil.copy2(PB18_DB, db_dir / PB18_DB.name)
    shutil.copy2(SB5110_DB, db_dir / SB5110_DB.name)
    shutil.copy2(CALB_DB, db_dir / CALB_DB.name)
    proj_db = tmp_path / "projetos" / "projetos.sqlite"
    saidas_dir = tmp_path / "saidas"
    app = create_app(data_dir=db_dir, saidas_dir=saidas_dir, projects_db=proj_db)
    return {
        "client": TestClient(app),
        "db_dir": db_dir,
        "proj_db": proj_db,
        "saidas_dir": saidas_dir,
    }


def test_manifests_and_reviewed_counts_and_anti_cache(isolated_env):
    c = isolated_env["client"]
    for stem in ("pb18_dicionario_v1.0", "sb5110_dicionario_v1.0", "calbicans_dicionario_v1.0"):
        mp = DATA_DIR / f"{stem}_manifesto.json"
        assert mp.exists()
        m = json.loads(mp.read_text(encoding="utf-8"))
        assert m["schema_version"] == "1.0.0"

    # Anti-cache
    for path in ("/", "/static/app.js"):
        r = c.get(path)
        assert r.status_code == 200
        cc = r.headers.get("cache-control", "").lower()
        assert "no-cache" in cc and "no-store" in cc

    # Contagens reais reviewed/unreviewed por espécie
    expected = {
        "pb18_dicionario_v1.0": ("Pb18", 8398, 53, 8345),
        "sb5110_dicionario_v1.0": ("Sb5110", 9091, 0, 9091),
        "calbicans_dicionario_v1.0": ("Calbicans", 6028, 1198, 4830),
    }
    for db_id, (sp_id, tot, rev, unrev) in expected.items():
        ov = c.get("/api/overview", params={"db_id": db_id}).json()
        assert ov["species_id"] == sp_id
        assert ov["stats"]["total_proteins"] == tot
        assert ov["stats"]["reviewed_count"] == rev
        assert ov["stats"]["unreviewed_count"] == unrev
        assert ov["experiments"] == []  # Dicionários v1.0 saem sem dados inéditos!


def test_rebuild_preserves_user_projects_and_keeps_dict_readonly(isolated_env):
    """Item 1: reconstruir/substituir o dicionário NUNCA apaga projetos nem descobertas do usuário."""
    c = isolated_env["client"]
    pb_copy = isolated_env["db_dir"] / PB18_DB.name
    sha_before = sha256_file(pb_copy)

    tsv = b"proteina\tlogFC\tadjP\tstatus\nC1GFU9\t-2.10\t0.001\tDecreased\nC1FYJ9\t1.50\t0.005\tIncreased\n"
    r_up = c.post(
        "/api/experiments/upload",
        files={"file": ("proj_persist.tsv", tsv, "text/tab-separated-values")},
        data={
            "project_name": "Projeto Persistente",
            "exp_name": "Tratado vs Controle",
            "condition_test": "Tratado",
            "condition_control": "Controle",
            "layer_name": "limma",
            "id_col": "proteina",
            "logfc_col": "logFC",
            "adjp_col": "adjP",
            "status_col": "status",
        },
    )
    assert r_up.status_code == 200
    exp_id = r_up.json()["exp_id"]

    # Inserir também um hit de cache InterPro-N em projetos.sqlite
    conn_p = sqlite3.connect(str(isolated_env["proj_db"]))
    with conn_p:
        conn_p.execute(
            """
            INSERT INTO user_deep_discovery
            (species_id, accession, source, hit_id, hit_name, entry_type, score_or_evalue,
             start_pos, end_pos, in_alphafold, is_prediction, evidence_note, fetched_at)
            VALUES ('Pb18', 'C1FYX3', 'interpro_n_dl', 'PF17316', 'Perilipin_2', 'family',
                    '0.996', 12, 104, 1, 1, 'teste', '2026-12-21T00:00:00Z')
            """
        )
    conn_p.close()

    # Dicionário RO não foi tocado (mesmo SHA-256 exato!)
    assert sha256_file(pb_copy) == sha_before

    # Simular reconstrução/substituição completa do arquivo de dicionário
    pb_copy.unlink()
    shutil.copy2(PB18_DB, pb_copy)

    # Projetos e descobertas continuam 100% intactos!
    ov = c.get("/api/overview", params={"db_id": "pb18_dicionario_v1.0"}).json()
    assert any(e["exp_id"] == exp_id for e in ov["experiments"])
    det = c.get("/api/protein/C1FYX3", params={"db_id": "pb18_dicionario_v1.0"}).json()
    assert any(h["hit_id"] == "PF17316" for h in det["level4_discovery"]["hits"])


def test_batch_homonym_atrr_returns_both_candidates(isolated_env):
    """Item 2: no Pb18, ATRR devolve TANTO C1G5X0 (redutase) QUANTO C1GBE9 (fator de transcrição) com alerta."""
    c = isolated_env["client"]
    r = c.post("/api/batch/annotate", json={"ids": ["ATRR", "ERG2"], "db_id": "pb18_dicionario_v1.0"})
    assert r.status_code == 200
    payload = r.json()
    assert payload["n_homonym_inputs"] == 1
    atrr_rows = [row for row in payload["rows"] if row["input_id"] == "ATRR"]
    atrr_accs = {row["accession"] for row in atrr_rows}
    assert atrr_accs == {"C1G5X0", "C1GBE9"}
    for row in atrr_rows:
        assert row["modo_match"] == "via_referencia_homonimo"
        assert row["match_especie_ref"] != ""
        assert row["match_classe_ortologia"] == "1:1"
        assert "HOMÔNIMO" in row["match_alerta"]


def test_candida_and_sporothrix_aliases_resolution(isolated_env):
    """Item 3: orf19.922, CaO19.922 e CAALFM_C500660CA resolvem P10613 (ERG11) em Candida; SPBR_00181 resolve em Sb5110."""
    c = isolated_env["client"]
    candida_ids = ["orf19.922", "CaO19.922", "CAALFM_C500660CA", "CYP51", "ERG11"]
    r_batch = c.post("/api/batch/annotate", json={"ids": candida_ids, "db_id": "calbicans_dicionario_v1.0"})
    assert r_batch.status_code == 200
    data = r_batch.json()
    assert data["n_resolved"] == len(candida_ids)
    assert data["n_not_found"] == 0
    for row in data["rows"]:
        assert row["accession"] == "P10613"
        assert row["modo_match"] == "alvo_direto"

    # Detalhe direto por orf19.922 e busca textual
    det = c.get("/api/protein/orf19.922", params={"db_id": "calbicans_dicionario_v1.0"})
    assert det.status_code == 200
    assert det.json()["accession"] == "P10613"
    assert "orf19.922" in det.json()["level1_reference"]["aliases"]

    # S. brasiliensis locus tag secundário (SPBR_00181 onde GN=MCM7)
    r_sb = c.post("/api/batch/annotate", json={"ids": ["SPBR_00181"], "db_id": "sb5110_dicionario_v1.0"})
    assert r_sb.status_code == 200
    assert r_sb.json()["rows"][0]["accession"] == "A0A0C2FIF6"


def test_import_five_silent_bugs_fixed(isolated_env):
    """Item 4: testa os 5 erros silenciosos corrigidos na importação."""
    c = isolated_env["client"]

    # (A) CSV brasileiro (; e vírgula decimal) + (B) Dois grupos na mesma proteína (C1GFU9)
    br_csv = (
        "proteina;logFC;adjP;status\n"
        "C1GFU9; -1,20; 0,0400; Decreased\n"
        "C1GFU9; -2,85; 0,0015; Decreased\n"
        "C1FYJ9; 1,75; 0,0020; Increased\n"
    ).encode("utf-8")

    r_up = c.post(
        "/api/experiments/upload",
        files={"file": ("brasileiro.csv", br_csv, "text/csv")},
        data={
            "project_name": "Teste CSV BR",
            "exp_name": "Estresse vs Controle",
            "condition_test": "Estresse",
            "condition_control": "Controle",
            "layer_name": "limma",
            "id_col": "proteina",
            "logfc_col": "logFC",
            "adjp_col": "adjP",
            "status_col": "status",
            "db_id": "pb18_dicionario_v1.0",
        },
    )
    assert r_up.status_code == 200
    up = r_up.json()
    assert up["n_rows_mapped"] == 3
    assert up["n_unique_proteins"] == 2
    assert up["n_mapped"] == 2
    assert up["n_duplicate_accessions"] == 1
    assert "C1GFU9" in up["duplicate_examples"]
    assert any("múltiplos grupos" in w for w in up["warnings"])

    # Regra determinística: manteve a linha com menor adj_p (0.0015, logFC = -2.85)
    det = c.get("/api/protein/C1GFU9", params={"db_id": "pb18_dicionario_v1.0"}).json()
    ev = next(e for e in det["experiments"] if e["exp_id"] == up["exp_id"])
    assert abs(ev["logfc"] - (-2.85)) < 1e-6
    assert abs(ev["adj_p"] - 0.0015) < 1e-6

    # (C) Camada reenviada no mesmo contraste substitui integralmente (não mistura antigas e novas!)
    br_csv_v2 = (
        "proteina;logFC;adjP;status\n"
        "C1G7S0; 2,10; 0,0005; Increased\n"
    ).encode("utf-8")
    r_re = c.post(
        "/api/experiments/upload",
        files={"file": ("brasileiro_v2.csv", br_csv_v2, "text/csv")},
        data={
            "exp_name": "Estresse vs Controle",
            "target_exp_id": up["exp_id"],
            "layer_name": "limma",
            "id_col": "proteina",
            "logfc_col": "logFC",
            "adjp_col": "adjP",
            "status_col": "status",
            "db_id": "pb18_dicionario_v1.0",
        },
    )
    assert r_re.status_code == 200
    re_data = r_re.json()
    assert re_data["replaced_previous_layer_rows"] == 2
    assert re_data["n_unique_proteins"] == 1

    # C1GFU9 (da versão antiga da camada limma) NÃO pode mais estar lá!
    det_after = c.get("/api/protein/C1GFU9", params={"db_id": "pb18_dicionario_v1.0"}).json()
    assert not any(e["exp_id"] == up["exp_id"] for e in det_after["experiments"])

    # (D) Espécie errada (IDs de Candida enviados no banco Pb18) -> HTTP 400, zero experimentos criados!
    n_exps_before = len(c.get("/api/overview", params={"db_id": "pb18_dicionario_v1.0"}).json()["experiments"])
    wrong_sp = b"proteina\tlogFC\tadjP\norf19.922\t2.0\t0.001\nCAALFM_C500660CA\t-1.5\t0.01\n"
    r_wrong = c.post(
        "/api/experiments/upload",
        files={"file": ("candida_no_pb18.tsv", wrong_sp, "text/tab-separated-values")},
        data={
            "exp_name": "Errado",
            "layer_name": "limma",
            "id_col": "proteina",
            "logfc_col": "logFC",
            "adjp_col": "adjP",
            "db_id": "pb18_dicionario_v1.0",
        },
    )
    assert r_wrong.status_code == 400
    assert "Nenhuma proteína" in r_wrong.json()["detail"]
    n_exps_after = len(c.get("/api/overview", params={"db_id": "pb18_dicionario_v1.0"}).json()["experiments"])
    assert n_exps_after == n_exps_before

    # (E) p-valor nominal do Perseus (-Log Student's T-test p-value) gera aviso explícito na inspeção e no cartão!
    perseus_tsv = (
        "Majority protein IDs\tStudent's T-test Difference\t-Log Student's T-test p-value\tStudent's T-test Significant\n"
        "C1FYJ9\t1.85\t3.0\t+\n"
    ).encode("utf-8")
    r_ins = c.post("/api/batch/upload_inspect", files={"file": ("perseus.tsv", perseus_tsv, "text/tab-separated-values")})
    assert r_ins.status_code == 200
    ins = r_ins.json()
    assert ins["suggested_mapping"]["adjp_is_unadjusted_warning"] is True
    assert ins["suggested_mapping"]["p_value_type"] == "nominal_unadjusted"
    assert len(ins["warnings"]) >= 1

    r_p_up = c.post(
        "/api/experiments/upload",
        files={"file": ("perseus.tsv", perseus_tsv, "text/tab-separated-values")},
        data={
            "exp_name": "Perseus Teste",
            "layer_name": "t_test",
            "id_col": "Majority protein IDs",
            "logfc_col": "Student's T-test Difference",
            "adjp_col": "-Log Student's T-test p-value",
            "adjp_is_neg_log10": "true",
            "status_col": "Student's T-test Significant",
            "db_id": "pb18_dicionario_v1.0",
        },
    )
    assert r_p_up.status_code == 200
    assert r_p_up.json()["p_value_type"] == "nominal_unadjusted"
    det_p = c.get("/api/protein/C1FYJ9", params={"db_id": "pb18_dicionario_v1.0"}).json()
    assert any(a["code"] == "UNADJUSTED_PVALUE" for a in det_p["alerts"])


def test_compare_matrix_and_saidas_and_excel_and_interpro_parser(isolated_env):
    c = isolated_env["client"]

    # Subir 2 camadas no mesmo contraste para validar matriz e comparação
    tsv_a = b"proteina\tlogFC\tadjP\tstatus\nC1GFU9\t-2.5\t0.001\tDecreased\nC1FYJ9\t1.8\t0.002\tIncreased\nC1G7S0\t-1.2\t0.01\tDecreased\n"
    tsv_b = b"proteina\tlogFC\tadjP\tstatus\nC1GFU9\t-2.2\t0.002\tDecreased\nC1FYJ9\t1.9\t0.001\tIncreased\nC1G7S0\t-1.0\t0.02\tDecreased\n"
    r1 = c.post(
        "/api/experiments/upload",
        files={"file": ("a.tsv", tsv_a, "text/tab-separated-values")},
        data={"exp_name": "A vs B", "condition_test": "A", "condition_control": "B", "layer_name": "limma", "id_col": "proteina", "logfc_col": "logFC", "adjp_col": "adjP", "status_col": "status"},
    )
    assert r1.status_code == 200
    eid = r1.json()["exp_id"]
    r2 = c.post(
        "/api/experiments/upload",
        files={"file": ("b.tsv", tsv_b, "text/tab-separated-values")},
        data={"exp_name": "A vs B", "target_exp_id": eid, "layer_name": "limpa", "id_col": "proteina", "logfc_col": "logFC", "adjp_col": "adjP", "status_col": "status"},
    )
    assert r2.status_code == 200

    mat = c.get("/api/compare/matrix").json()
    assert len(mat["tracks"]) == 2
    assert mat["matrix"][0][1]["shared_n"] == 3
    assert mat["matrix"][0][1]["pearson_r"] > 0.99

    # Saídas seguras
    svg = b'<svg xmlns="http://www.w3.org/2000/svg" width="10" height="10"></svg>'
    r_svg = c.post("/api/saidas/salvar", json={"subfolder": "figuras", "filename": "ok.svg", "content_base64": base64.b64encode(svg).decode()})
    assert r_svg.status_code == 200
    assert Path(r_svg.json()["saved_path"]).exists()
    assert c.post("/api/saidas/salvar", json={"subfolder": "../etc", "filename": "ok.svg", "content_base64": base64.b64encode(svg).decode()}).status_code == 400
    assert c.post("/api/saidas/salvar", json={"subfolder": "figuras", "filename": "x.sh", "content_base64": base64.b64encode(b"x").decode()}).status_code == 400

    # Excel auditado com colunas de homônimo e Nível 1 UniProt
    batch_rows = c.post("/api/batch/annotate", json={"ids": ["ATRR", "ERG2"]}).json()["rows"]
    r_x = c.post("/api/export/xlsx", json={"rows": batch_rows, "filename": "audit_v04.xlsx"})
    assert r_x.status_code == 200
    wb = openpyxl.load_workbook(io.BytesIO(r_x.content))
    assert wb.sheetnames == ["LEIA_PROVENIENCIA", "Tabela_Completa", "Uncharacterized_Prioritarias"]

    # Parser InterPro-N
    hits = parse_interpro_n_payload(
        {"PF17316": {"accession": "PF17316", "name": "Perilipin protein", "short_name": "Perilipin_2", "type": "family", "source_database": "pfam", "entry_protein_locations": [{"fragments": [{"start": 12, "end": 104}], "score": 0.99568564}]}},
        "C1FYX3",
    )
    assert len(hits) == 1 and hits[0]["score_or_evalue"] == "0.996"


@pytest.mark.skipif(not ALL_DBS_PRESENT, reason=NO_DBS_REASON)
def test_cli_prints_bank_and_species_explicitly(capsys, tmp_path: Path):
    """CLI sempre informa explicitamente qual banco e espécie consultou e aceita --species."""
    proj = tmp_path / "projetos.sqlite"
    rc = cli_main(["ERG2", "--projects-db", str(proj)])
    assert rc == 0
    out = capsys.readouterr().out
    assert "[Banco: pb18_dicionario_v1.0.sqlite" in out
    assert "Paracoccidioides brasiliensis" in out

    rc_ca = cli_main(["orf19.922", "--species", "calbicans", "--projects-db", str(proj)])
    assert rc_ca == 0
    out_ca = capsys.readouterr().out
    assert "[Banco: calbicans_dicionario_v1.0.sqlite" in out_ca
    assert "P10613" in out_ca


def test_reimport_same_file_does_not_overwrite_contrast_silently(isolated_env):
    """Reimportar mesmo arquivo com outra camada sem target_exp_id NÃO sobrescreve o contraste anterior."""
    c = isolated_env["client"]
    tsv = b"proteina\tlogFC_A\tlogFC_B\tadjP\nC1GFU9\t-2.1\t-1.8\t0.001\nC1FYJ9\t1.5\t1.9\t0.002\n"
    r1 = c.post(
        "/api/experiments/upload",
        files={"file": ("combinado.tsv", tsv, "text/tab-separated-values")},
        data={"exp_name": "pH vs Ctrl", "condition_test": "pH", "condition_control": "Ctrl", "layer_name": "limma", "id_col": "proteina", "logfc_col": "logFC_A", "adjp_col": "adjP"},
    )
    assert r1.status_code == 200
    id1 = r1.json()["exp_id"]
    assert r1.json()["avoided_exp_id_collision"] is False

    # Reimporta o MESMO arquivo com outra coluna/camada sem marcar anexar
    r2 = c.post(
        "/api/experiments/upload",
        files={"file": ("combinado.tsv", tsv, "text/tab-separated-values")},
        data={"exp_name": "pH vs Ctrl", "condition_test": "pH", "condition_control": "Ctrl", "layer_name": "limpa", "id_col": "proteina", "logfc_col": "logFC_B", "adjp_col": "adjP"},
    )
    assert r2.status_code == 200
    d2 = r2.json()
    assert d2["avoided_exp_id_collision"] is True
    assert d2["exp_id"] != id1
    assert d2["exp_id"].endswith("_2")
    assert any("sobrescrever" in w for w in d2["warnings"])

    ov = c.get("/api/overview").json()
    exp_ids = {e["exp_id"] for e in ov["experiments"]}
    assert {id1, d2["exp_id"]}.issubset(exp_ids)


def test_non_numeric_logfc_or_adjp_column_rejected_with_400(isolated_env):
    """Coluna de logFC ou adjP só com texto é recusada com HTTP 400; parcialmente inválida gera aviso."""
    c = isolated_env["client"]
    bad_tsv = b"proteina\ttexto_lfc\ttexto_p\nC1GFU9\tIncreased\tSim\nC1FYJ9\tDecreased\tNao\n"
    r_bad_lfc = c.post(
        "/api/experiments/upload",
        files={"file": ("bad.tsv", bad_tsv, "text/tab-separated-values")},
        data={"exp_name": "BadLFC", "layer_name": "limma", "id_col": "proteina", "logfc_col": "texto_lfc"},
    )
    assert r_bad_lfc.status_code == 400
    assert "não contém valores numéricos" in r_bad_lfc.json()["detail"]

    r_bad_p = c.post(
        "/api/experiments/upload",
        files={"file": ("bad.tsv", bad_tsv, "text/tab-separated-values")},
        data={"exp_name": "BadP", "layer_name": "limma", "id_col": "proteina", "adjp_col": "texto_p"},
    )
    assert r_bad_p.status_code == 400
    assert "não contém valores numéricos" in r_bad_p.json()["detail"]

    mixed_tsv = b"proteina\tlogFC\tadjP\nC1GFU9\t-2.1\t0.001\nC1FYJ9\ttexto_errado\t0.01\n"
    r_mix = c.post(
        "/api/experiments/upload",
        files={"file": ("mix.tsv", mixed_tsv, "text/tab-separated-values")},
        data={"exp_name": "Mix", "layer_name": "limma", "id_col": "proteina", "logfc_col": "logFC", "adjp_col": "adjP"},
    )
    assert r_mix.status_code == 200
    assert any("não numérico" in w for w in r_mix.json()["warnings"])


def test_batch_not_found_cyp51_suggests_text_search_candidates(isolated_env):
    """CYP51 no lote do Pb18 permanece nao_encontrado, mas sugere busca textual FTS5."""
    c = isolated_env["client"]
    r = c.post("/api/batch/annotate", json={"ids": ["CYP51", "ID_QUE_NAO_EXISTE_999"], "db_id": "pb18_dicionario_v1.0"})
    assert r.status_code == 200
    rows = {row["input_id"]: row for row in r.json()["rows"]}
    assert rows["CYP51"]["modo_match"] == "nao_encontrado"
    assert rows["CYP51"]["accession"] == ""
    assert "busca textual encontra" in rows["CYP51"]["match_alerta"]
    assert rows["ID_QUE_NAO_EXISTE_999"]["match_alerta"] == ""


def test_search_respects_confidence_ladder_rim101(isolated_env):
    """v1.0: busca por RIM101 no Pb18 DEVE retornar o ortólogo N2 (C1FYT8 / PADG_00964) antes do palpite N3 (PADG_11177)."""
    c = isolated_env["client"]
    r = c.get("/api/search", params={"q": "RIM101", "db_id": "pb18_dicionario_v1.0"})
    assert r.status_code == 200
    results = r.json()["results"]
    assert len(results) >= 2
    assert results[0]["accession"] == "C1FYT8"
    assert results[0]["locus_tag"] == "PADG_00964"


def test_ui_database_upload_zip_and_capabilities(tmp_path: Path):
    """v1.0: testa GET /api/system/capabilities, /api/releases/latest, ausência de /rebuild e POST /api/databases/upload_zip."""
    import zipfile

    empty_data = tmp_path / "empty_data"
    empty_data.mkdir()
    app = create_app(data_dir=empty_data, saidas_dir=tmp_path / "saidas", projects_db=tmp_path / "projetos.sqlite")
    c = TestClient(app)

    r_cap = c.get("/api/system/capabilities")
    assert r_cap.status_code == 200
    assert r_cap.json()["version"] == "1.0.0"

    r_rel = c.get("/api/releases/latest")
    assert r_rel.status_code == 200
    assert r_rel.json()["status"] in ("nao_configurado", "atualizado", "atualizacao_disponivel", "offline_ou_erro")

    # Botão/endpoint de rebuild removido da interface web (responsabilidade do mantenedor via CLI)
    r_reb = c.post("/api/databases/rebuild", json={"species": "all"})
    assert r_reb.status_code == 404

    # Criar .zip válido contendo 1 banco sintético (funciona mesmo sem data/*.sqlite no clone!)
    valid_buf = io.BytesIO()
    with zipfile.ZipFile(valid_buf, "w", compression=zipfile.ZIP_STORED) as zf:
        if PB18_DB.exists():
            zf.write(PB18_DB, arcname=PB18_DB.name)
            expected_name = PB18_DB.name
        else:
            zf.writestr("mini_dicionario_v1.0.sqlite", b"SQLite format 3\x00" + b"0" * 1024)
            expected_name = "mini_dicionario_v1.0.sqlite"
    r_up = c.post(
        "/api/databases/upload_zip",
        files={"file": ("bancos.zip", valid_buf.getvalue(), "application/zip")},
    )
    assert r_up.status_code == 200
    assert expected_name in r_up.json()["databases"]

    # Rejeitar .zip com entrada maliciosa (zip-slip)
    bad_buf = io.BytesIO()
    with zipfile.ZipFile(bad_buf, "w") as zf:
        zf.writestr("../evil.sqlite", b"bad")
    r_bad = c.post(
        "/api/databases/upload_zip",
        files={"file": ("evil.zip", bad_buf.getvalue(), "application/zip")},
    )
    assert r_bad.status_code == 400


def test_uniprot_update_checker_parser_and_release_restore(tmp_path: Path):
    """v1.0: valida parsers UniProtKB (X-Total-Results), GitHub Releases e empacotamento/restauração SHA-256."""
    ref_ok = parse_proteome_json(
        {
            "id": "UP000001628",
            "taxonomy": {"scientificName": "Paracoccidioides brasiliensis (strain Pb18)", "taxonId": 502780},
            "modified": "2026-07-07",
            "proteomeType": "Reference proteome",
            "strain": "Pb18",
            "components": [{"proteinCount": 17}, {"proteinCount": 8381}],
        }
    )
    assert ref_ok["is_reference_proteome"] is True
    assert ref_ok["protein_count"] == 8398

    non_ref = parse_proteome_json({"id": "UP000033710", "proteomeType": "Non Reference proteome", "components": [{"proteinCount": 10293}]})
    assert non_ref["is_reference_proteome"] is False

    # Cabeçalhos reais do UniProtKB para Candida albicans (elimina alarme falso 6028 vs 6030!)
    ca_hdr = parse_uniprotkb_headers(
        {"X-Total-Results": "6028", "X-UniProt-Release": "2026_04", "X-UniProt-Release-Date": "2026-07-07"},
        "UP000000559",
    )
    assert ca_hdr["protein_count"] == 6028
    assert ca_hdr["uniprot_release"] == "2026_04"

    # Parser da API GitHub Releases latest
    gh_rel = parse_github_release_payload(
        {
            "tag_name": "v1.1.0",
            "published_at": "2027-01-10T12:00:00Z",
            "html_url": "https://github.com/lab/repo/releases/tag/v1.1.0",
            "assets": [
                {"name": "dicionario_ortologia_bancos_v1.1.0.zip", "size": 34000000, "browser_download_url": "https://example.org/bancos.zip"}
            ],
        }
    )
    assert gh_rel["tag_name"] == "v1.1.0"
    assert gh_rel["download_url"] == "https://example.org/bancos.zip"

    # Teste de empacotamento e restauração com verificação SHA-256 (e rejeição de hash adulterado)
    import importlib.util

    def _load_script(name: str):
        spec = importlib.util.spec_from_file_location(name, PILOT_ROOT / "scripts" / f"{name}.py")
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod

    emp = _load_script("empacotar_release")
    dl = _load_script("baixar_bancos")

    mini_src = tmp_path / "src_data"
    mini_src.mkdir()
    fake_db = mini_src / "mini_dicionario_v1.0.sqlite"
    fake_db.write_bytes(b"SQLite format 3\x00" + b"0" * 2048)

    pack = emp.package_databases(data_dir=mini_src, out_dir=tmp_path / "dist", update_release_sources=False)
    zip_path = Path(pack["zip_path"])
    m = pack["manifest"]
    assert zip_path.exists()

    restored_dir = tmp_path / "restored_data"
    res = dl.restore_databases_from_zip(
        zip_path,
        restored_dir,
        expected_zip_sha256=m["zip_sha256"],
        expected_db_hashes={e["filename"]: e["sha256"] for e in m["databases"]},
    )
    assert (restored_dir / "mini_dicionario_v1.0.sqlite").exists()
    assert res["databases"]["mini_dicionario_v1.0.sqlite"] == m["databases"][0]["sha256"]

    # Hash adulterado deve ser rejeitado!
    with pytest.raises(ValueError, match="SHA-256"):
        dl.restore_databases_from_zip(zip_path, tmp_path / "bad_data", expected_zip_sha256="0" * 64)


def test_release_version_tracking_clears_update_banner_after_upgrade(tmp_path, monkeypatch):
    """Após atualizar para v1.1.0, data/.installed_release.json limpa o aviso de nova Release."""
    import httpx
    from dicionario_ortologia.services.release_service import (
        check_latest_github_release,
        record_installed_release,
    )

    fake_root = tmp_path / "repo"
    (fake_root / "configs").mkdir(parents=True)
    (fake_root / "data").mkdir(parents=True)
    (fake_root / "data" / "pb18_dicionario_v1.0.sqlite").write_bytes(b"SQLite format 3\x00" + b"0" * 128)
    (fake_root / "configs" / "release_sources.json").write_text(
        json.dumps({"version": "1.0.0", "github_repo": "lab/dicionario-teste", "download_url": ""}),
        encoding="utf-8",
    )

    fake_payload = {
        "tag_name": "v1.1.0",
        "published_at": "2026-12-25T10:00:00Z",
        "html_url": "https://github.com/lab/dicionario-teste/releases/tag/v1.1.0",
        "assets": [
            {
                "name": "dicionario_ortologia_bancos_v1.1.0.zip",
                "size": 12345,
                "digest": "sha256:" + ("a" * 64),
                "browser_download_url": "https://example.org/dicionario_ortologia_bancos_v1.1.0.zip",
            }
        ],
    }

    class _FakeResp:
        def raise_for_status(self):
            return None

        def json(self):
            return fake_payload

    class _FakeClient:
        def __init__(self, *args, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def get(self, url):
            return _FakeResp()

    monkeypatch.setattr(httpx, "Client", _FakeClient)

    # Antes de atualizar: local = 1.0.0 vs remoto = 1.1.0 -> atualizacao_disponivel
    before = check_latest_github_release(fake_root)
    assert before["status"] == "atualizacao_disponivel"
    assert before["local_version"] == "1.0.0"
    assert before["remote"]["asset_sha256"] == "a" * 64

    # Simula instalacao da v1.1.0 gravando data/.installed_release.json
    record_installed_release(
        data_dir=fake_root / "data",
        version="1.1.0",
        tag_name="v1.1.0",
        zip_sha256="a" * 64,
        sha256_verified=True,
        sha256_source="github_release_digest",
    )

    # Depois de atualizar: o aviso de nova Release deve sumir imediatamente!
    after = check_latest_github_release(fake_root)
    assert after["status"] == "atualizado"
    assert after["local_version"] == "1.1.0"


def test_github_release_digest_sha256_validation_and_honest_flag(tmp_path):
    """Valida extração do digest nativo do GitHub Releases e flag honesta sha256_verified."""
    import zipfile
    from dicionario_ortologia.core.parsers import sha256_file
    from dicionario_ortologia.services.release_service import (
        parse_github_release_payload,
        restore_databases_from_zip,
    )

    zp = tmp_path / "bancos_v1.1.0.zip"
    with zipfile.ZipFile(zp, "w") as zf:
        zf.writestr("pb18_dicionario_v1.1.sqlite", b"SQLite format 3\x00" + b"1" * 256)
    real_sha = sha256_file(zp)

    parsed = parse_github_release_payload(
        {
            "tag_name": "v1.1.0",
            "assets": [
                {
                    "name": "dicionario_ortologia_bancos_v1.1.0.zip",
                    "size": zp.stat().st_size,
                    "digest": f"sha256:{real_sha}",
                    "browser_download_url": "https://example.org/bancos.zip",
                }
            ],
        }
    )
    assert parsed["asset_sha256"] == real_sha

    # Com digest correto -> sha256_verified True
    ok = restore_databases_from_zip(zp, tmp_path / "d1", expected_zip_sha256=parsed["asset_sha256"])
    assert ok["sha256_verified"] is True

    # Sem hash de referência -> sha256_verified False (nunca mente!)
    unverified = restore_databases_from_zip(zp, tmp_path / "d2")
    assert unverified["sha256_verified"] is False
    assert unverified["zip_sha256"] == real_sha

    # Digest adulterado -> rejeitado com ValueError
    with pytest.raises(ValueError, match="SHA-256"):
        restore_databases_from_zip(zp, tmp_path / "d3", expected_zip_sha256="f" * 64)


def test_desinstalar_sh_preserves_projects_and_saidas(tmp_path):
    """desinstalar.sh --clean-env remove ambiente e bancos preservando projetos/ e saidas/; --purge-all limpa tudo."""
    import shutil
    import subprocess

    app_dir = tmp_path / "app_copy"
    app_dir.mkdir()
    shutil.copy2(PILOT_ROOT / "desinstalar.sh", app_dir / "desinstalar.sh")

    for rel in (
        ".venv/bin",
        ".tools",
        "data",
        "projetos",
        "saidas/figuras",
        "saidas/tabelas",
        "src",
        "tests",
        "scripts",
    ):
        (app_dir / rel).mkdir(parents=True, exist_ok=True)

    (app_dir / ".venv/bin/python").write_text("fake", encoding="utf-8")
    (app_dir / ".tools/uv").write_text("fake", encoding="utf-8")
    (app_dir / "data/pb18_dicionario_v1.0.sqlite").write_bytes(b"sqlite")
    (app_dir / "data/.installed_release.json").write_text('{"version":"1.0.0"}', encoding="utf-8")
    (app_dir / "projetos/projetos.sqlite").write_bytes(b"my_precious_research")
    (app_dir / "saidas/figuras/scatter.svg").write_text("<svg/>", encoding="utf-8")

    # Opção 1 (--clean-env): limpa ambiente e bancos, PRESERVA projetos e saidas
    r1 = subprocess.run(
        ["bash", "desinstalar.sh", "--clean-env", "--yes"],
        cwd=str(app_dir),
        capture_output=True,
        text=True,
        check=True,
    )
    assert "[OK]" in r1.stdout
    assert not (app_dir / ".venv").exists()
    assert not (app_dir / ".tools").exists()
    assert not (app_dir / "data/pb18_dicionario_v1.0.sqlite").exists()
    assert not (app_dir / "data/.installed_release.json").exists()
    assert (app_dir / "projetos/projetos.sqlite").read_bytes() == b"my_precious_research"
    assert (app_dir / "saidas/figuras/scatter.svg").exists()

    # Opção 2 (--purge-all): limpa tudo
    r2 = subprocess.run(
        ["bash", "desinstalar.sh", "--purge-all", "--yes"],
        cwd=str(app_dir),
        capture_output=True,
        text=True,
        check=True,
    )
    assert "[OK]" in r2.stdout
    assert not (app_dir / "projetos").exists()
    assert not (app_dir / "saidas/figuras/scatter.svg").exists()


def test_delete_all_experiments_for_species(isolated_env):
    """DELETE /api/experiments limpa todos os contrastes da espécie ativa sem tocar nos dicionários."""
    client = isolated_env["client"]

    tsv = "Protein\tlogFC\tadjP\nC1G5X0\t1.5\t0.001\nC1GBE9\t-1.2\t0.002\n"
    for name in ("Contraste A", "Contraste B"):
        r = client.post(
            "/api/experiments/upload",
            files={"file": ("exp.tsv", tsv.encode("utf-8"), "text/tab-separated-values")},
            data={
                "exp_name": name,
                "project_name": "Proj Limpeza",
                "assay_type": "proteomics_dia",
                "layer_name": "limma",
                "id_col": "Protein",
                "logfc_col": "logFC",
                "adjp_col": "adjP",
            },
        )
        assert r.status_code == 200, r.text

    assert len(client.get("/api/overview").json()["experiments"]) == 2

    r_del = client.delete("/api/experiments")
    assert r_del.status_code == 200, r_del.text
    assert r_del.json()["deleted_experiments"] == 2
    assert client.get("/api/overview").json()["experiments"] == []


def test_excel_multi_sheet_inspect_import_and_batch_annotate(isolated_env):
    """Planilhas Excel (.xlsx) multi-aba: abas com espaços nas bordas, origem por camada, lote e rejeição clara de .xls."""
    client = isolated_env["client"]

    wb = openpyxl.Workbook()
    ws0 = wb.active
    ws0.title = "Resumo"
    ws0.append(["Nota", "Valor"])
    ws0.append(["Experimento", "Teste multi-aba"])

    # Abas intencionalmente com espaço no início/fim (bug real de nomes de aba no Excel)
    ws1 = wb.create_sheet(" Limma ")
    ws1.append(["Protein", "logFC", "adj.P.Val"])
    ws1.append(["C1G5X0", 1.8, 0.001])

    ws2 = wb.create_sheet("Limpa ")
    ws2.append(["Accession", "log2FC", "FDR"])
    ws2.append(["C1GBE9", -2.3, 0.002])

    buf = io.BytesIO()
    wb.save(buf)
    xlsx_bytes = buf.getvalue()

    # 1) Inspecao sem sheet_name lista as 3 abas preservando espacos e pula 'Resumo' automaticamente para ' Limma '
    r_insp = client.post(
        "/api/batch/upload_inspect",
        files={"file": ("multi.xlsx", xlsx_bytes, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
    )
    assert r_insp.status_code == 200, r_insp.text
    insp = r_insp.json()
    assert insp["sheets"] == ["Resumo", " Limma ", "Limpa "]
    assert insp["selected_sheet"] == " Limma "
    assert insp["suggested_mapping"]["id_col"] == "Protein"

    # 2) Inspecao explicita da 3ª aba ('Limpa ') preservando espaco no fim
    r_insp2 = client.post(
        "/api/batch/upload_inspect",
        files={"file": ("multi.xlsx", xlsx_bytes, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
        data={"sheet_name": "Limpa "},
    )
    assert r_insp2.status_code == 200, r_insp2.text
    insp2 = r_insp2.json()
    assert insp2["selected_sheet"] == "Limpa "
    assert insp2["suggested_mapping"]["id_col"] == "Accession"
    assert insp2["suggested_mapping"]["logfc_col"] == "log2FC"

    # 3) Importar aba ' Limma ' (camada limma) e depois anexar aba 'Limpa ' (camada limpa) ao mesmo contraste
    r_up1 = client.post(
        "/api/experiments/upload",
        files={"file": ("multi.xlsx", xlsx_bytes, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
        data={
            "exp_name": "pH MultiAba",
            "project_name": "Teste MultiAba",
            "assay_type": "proteomics_dia",
            "layer_name": "limma",
            "id_col": "Protein",
            "logfc_col": "logFC",
            "adjp_col": "adj.P.Val",
            "sheet_name": " Limma ",
        },
    )
    assert r_up1.status_code == 200, r_up1.text
    exp_id = r_up1.json()["exp_id"]
    assert r_up1.json()["sheet_name"] == " Limma "

    r_up2 = client.post(
        "/api/experiments/upload",
        files={"file": ("multi.xlsx", xlsx_bytes, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
        data={
            "exp_name": "pH MultiAba",
            "project_name": "Teste MultiAba",
            "target_exp_id": exp_id,
            "assay_type": "proteomics_dia",
            "layer_name": "limpa",
            "id_col": "Accession",
            "logfc_col": "log2FC",
            "adjp_col": "FDR",
            "sheet_name": "Limpa ",
        },
    )
    assert r_up2.status_code == 200, r_up2.text
    assert r_up2.json()["sheet_name"] == "Limpa "

    # Verifica rastreamento de arquivo + aba POR CAMADA no overview e no detalhe da proteína
    ov_exp = [e for e in client.get("/api/overview").json()["experiments"] if e["exp_id"] == exp_id][0]
    assert ov_exp["layer_sources"]["limma"]["filename"] == "multi.xlsx"
    assert ov_exp["layer_sources"]["limma"]["sheet_name"] == " Limma "
    assert ov_exp["layer_sources"]["limpa"]["filename"] == "multi.xlsx"
    assert ov_exp["layer_sources"]["limpa"]["sheet_name"] == "Limpa "

    # Substituir apenas a camada 'limpa' por outro arquivo/aba atualiza só a origem da camada 'limpa'
    wb_v2 = openpyxl.Workbook()
    ws_v2 = wb_v2.active
    ws_v2.title = "Limpa_v2"
    ws_v2.append(["Accession", "log2FC", "FDR"])
    ws_v2.append(["C1GBE9", -2.9, 0.0005])
    buf_v2 = io.BytesIO()
    wb_v2.save(buf_v2)

    r_up3 = client.post(
        "/api/experiments/upload",
        files={"file": ("limpa_novo.xlsx", buf_v2.getvalue(), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
        data={
            "exp_name": "pH MultiAba",
            "project_name": "Teste MultiAba",
            "target_exp_id": exp_id,
            "assay_type": "proteomics_dia",
            "layer_name": "limpa",
            "id_col": "Accession",
            "logfc_col": "log2FC",
            "adjp_col": "FDR",
            "sheet_name": "Limpa_v2",
        },
    )
    assert r_up3.status_code == 200, r_up3.text
    ov_exp2 = [e for e in client.get("/api/overview").json()["experiments"] if e["exp_id"] == exp_id][0]
    assert ov_exp2["layer_sources"]["limma"]["sheet_name"] == " Limma "
    assert ov_exp2["layer_sources"]["limpa"]["filename"] == "limpa_novo.xlsx"
    assert ov_exp2["layer_sources"]["limpa"]["sheet_name"] == "Limpa_v2"

    det_limpa = client.get("/api/protein/C1GBE9").json()
    limpa_vals = [e for e in det_limpa["experiments"] if e["layer"] == "limpa"]
    assert len(limpa_vals) == 1 and abs(limpa_vals[0]["logfc"] - (-2.9)) < 1e-6
    assert limpa_vals[0]["layer_filename"] == "limpa_novo.xlsx"
    assert limpa_vals[0]["layer_sheet_name"] == "Limpa_v2"

    # 4) Anotacao em lote direto da 3ª aba ('Limpa ') + erro 400 claro para aba inexistente e .xls antigo
    r_batch = client.post(
        "/api/batch/annotate_file",
        files={"file": ("multi.xlsx", xlsx_bytes, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
        data={"id_col": "Accession", "sheet_name": "Limpa "},
    )
    assert r_batch.status_code == 200, r_batch.text
    rows = r_batch.json()["rows"]
    assert len(rows) == 1 and rows[0]["accession"] == "C1GBE9"

    r_bad_sheet = client.post(
        "/api/batch/annotate_file",
        files={"file": ("multi.xlsx", xlsx_bytes, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
        data={"id_col": "Accession", "sheet_name": "Inexistente"},
    )
    assert r_bad_sheet.status_code == 400

    r_old_xls = client.post(
        "/api/batch/upload_inspect",
        files={"file": ("legado.xls", b"dummy", "application/vnd.ms-excel")},
    )
    assert r_old_xls.status_code == 400
    assert ".xls" in r_old_xls.json()["detail"]
