"""Servidor FastAPI local v1.0 — dicionários RO, projetos.sqlite separado, Releases GitHub, saidas/ e anti-cache."""

from __future__ import annotations

import argparse
import base64
import datetime as dt
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import FastAPI, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from .. import __version__
from ..builder.schema import default_projects_db_path, ensure_projects_db
from ..services.experiment_io import (
    IMPORT_DATA_GUIDE,
    annotate_batch_ids,
    build_audited_excel_bytes,
    delete_all_experiments,
    delete_experiment,
    ingest_experiment_file,
    inspect_uploaded_file,
    save_output_file,
)
from ..services.interpro_service import fetch_and_cache_interpro
from ..services.release_service import (
    _infer_version_from_url,
    check_latest_github_release,
    download_release_zip_and_restore,
    get_installed_release_version,
    load_release_sources,
    record_installed_release,
    restore_databases_from_zip,
)
from ..services.uniprot_service import check_databases_updates
from ..services.query_service import (
    compare_experiments,
    compare_matrix,
    get_overview,
    get_protein_detail,
    search_proteins,
)
from .registry import AtlasRegistry

STATIC_DIR = Path(__file__).resolve().parent / "static"


class BatchAnnotateRequest(BaseModel):
    ids: List[str]
    db_id: Optional[str] = None
    species_id: Optional[str] = None
    include_experiment_id: Optional[str] = None


class BatchExportRequest(BaseModel):
    rows: List[Dict[str, Any]]
    db_id: Optional[str] = None
    context_note: str = ""
    filename: Optional[str] = None
    save_to_saidas: bool = True


class SaveOutputRequest(BaseModel):
    subfolder: str
    filename: str
    content_base64: str


class DownloadReleaseRequest(BaseModel):
    url: Optional[str] = None
    skip_hash_check: bool = False


def create_app(
    db_path: str | Path | None = None,
    data_dir: str | Path | None = None,
    saidas_dir: str | Path | None = None,
    projects_db: str | Path | None = None,
) -> FastAPI:
    pkg_root = Path(__file__).resolve().parents[3]
    default_saidas = pkg_root / "saidas"
    saidas_root = Path(saidas_dir).resolve() if saidas_dir else default_saidas
    proj_db_path = ensure_projects_db(projects_db or default_projects_db_path(db_path))

    registry = AtlasRegistry(
        data_dir=data_dir if db_path is None else None,
        single_db=db_path,
        projects_db=proj_db_path,
    )

    app = FastAPI(
        title="Dicionário de Ortologia Fúngica",
        version=__version__,
        description="Interface local multi-espécie (dicionários somente leitura + projetos.sqlite separado).",
    )
    app.state.registry = registry
    app.state.saidas_root = saidas_root
    app.state.projects_db = proj_db_path
    app.state.pkg_root = pkg_root

    @app.middleware("http")
    async def no_cache_static(request: Request, call_next):
        response = await call_next(request)
        if request.url.path == "/" or request.url.path.startswith("/static/"):
            response.headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
            response.headers["Pragma"] = "no-cache"
        return response

    def _get_db(db_id: Optional[str] = None) -> Path:
        try:
            return app.state.registry.resolve(db_id)
        except (KeyError, FileNotFoundError) as exc:
            raise HTTPException(status_code=404, detail=str(exc))

    @app.get("/", include_in_schema=False)
    def root():
        return FileResponse(STATIC_DIR / "index.html")

    @app.get("/api/health")
    def api_health():
        dbs = app.state.registry.list_databases()
        return {
            "status": "ok",
            "version": __version__,
            "n_databases": len(dbs),
            "databases": [d["db_id"] for d in dbs],
            "projects_db": str(app.state.projects_db),
            "saidas_dir": str(app.state.saidas_root),
        }

    @app.get("/api/databases")
    def api_databases():
        dbs = app.state.registry.list_databases()
        return {
            "databases": [{k: v for k, v in d.items() if k != "path"} for d in dbs],
            "projects_db": str(app.state.projects_db),
            "saidas_dir": str(app.state.saidas_root),
        }

    @app.get("/api/updates/check")
    def api_updates_check():
        dbs = app.state.registry.list_databases()
        return check_databases_updates([d["path"] for d in dbs])

    @app.get("/api/releases/latest")
    def api_releases_latest():
        target_dir = app.state.registry.data_dir or (app.state.pkg_root / "data")
        return check_latest_github_release(app.state.pkg_root, data_dir=target_dir)

    @app.get("/api/system/capabilities")
    def api_system_capabilities():
        rs = load_release_sources(app.state.pkg_root)
        target_dir = app.state.registry.data_dir or (app.state.pkg_root / "data")
        return {
            "version": __version__,
            "github_repo": str(rs.get("github_repo") or ""),
            "release_download_url": str(rs.get("download_url") or ""),
            "release_version": str(rs.get("version") or __version__),
            "installed_release_version": get_installed_release_version(target_dir, rs),
            "projects_db": str(app.state.projects_db),
            "saidas_dir": str(app.state.saidas_root),
        }

    @app.post("/api/databases/download_release")
    def api_databases_download_release(req: DownloadReleaseRequest):
        target_dir = app.state.registry.data_dir or (app.state.pkg_root / "data")
        try:
            res = download_release_zip_and_restore(
                data_dir=target_dir,
                pkg_root=app.state.pkg_root,
                url=req.url,
                skip_hash_check=req.skip_hash_check,
            )
            return {"status": "ok", **res, "databases_active": [d["db_id"] for d in app.state.registry.list_databases()]}
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc))

    @app.post("/api/databases/upload_zip")
    async def api_databases_upload_zip(file: UploadFile = File(...)):
        target_dir = app.state.registry.data_dir or (app.state.pkg_root / "data")
        content = await file.read()
        fname = file.filename or "upload.zip"
        with tempfile.TemporaryDirectory(prefix="dicionario_upzip_") as tmpd:
            tmp_zip = Path(tmpd) / "upload.zip"
            tmp_zip.write_bytes(content)
            try:
                res = restore_databases_from_zip(tmp_zip, target_dir)
                inferred = _infer_version_from_url(fname)
                if inferred:
                    record_installed_release(
                        data_dir=target_dir,
                        version=inferred,
                        tag_name=f"v{inferred}",
                        zip_sha256=res["zip_sha256"],
                        sha256_verified=False,
                        sha256_source="local_zip",
                        source_url=fname,
                    )
                return {"status": "ok", **res, "databases_active": [d["db_id"] for d in app.state.registry.list_databases()]}
            except Exception as exc:
                raise HTTPException(status_code=400, detail=str(exc))

    @app.get("/api/import_guide")
    def api_import_guide():
        return {
            "profiles": IMPORT_DATA_GUIDE,
            "projects_db": str(app.state.projects_db),
            "saidas_dir": str(app.state.saidas_root),
        }

    @app.get("/api/overview")
    def api_overview(db_id: Optional[str] = None, species_id: Optional[str] = None):
        return get_overview(_get_db(db_id), species_id=species_id, projects_db_path=app.state.projects_db)

    @app.get("/api/search")
    def api_search(
        q: str = "",
        db_id: Optional[str] = None,
        species_id: Optional[str] = None,
        only_uncharacterized: bool = False,
        only_tm: bool = False,
        only_significant: bool = False,
        no_yeast_hit: bool = False,
        exp_id: Optional[str] = None,
        layer: Optional[str] = None,
        limit: int = Query(60, ge=1, le=500),
    ):
        return search_proteins(
            _get_db(db_id),
            q=q,
            species_id=species_id,
            only_uncharacterized=only_uncharacterized,
            only_tm=only_tm,
            only_significant=only_significant,
            no_yeast_hit=no_yeast_hit,
            exp_id=exp_id,
            layer=layer,
            limit=limit,
            projects_db_path=app.state.projects_db,
        )

    @app.get("/api/protein/{accession}")
    def api_protein_detail(accession: str, db_id: Optional[str] = None, species_id: Optional[str] = None):
        detail = get_protein_detail(
            _get_db(db_id),
            accession=accession,
            species_id=species_id,
            projects_db_path=app.state.projects_db,
        )
        if not detail:
            raise HTTPException(status_code=404, detail=f"Proteína '{accession}' não encontrada.")
        return detail

    @app.post("/api/protein/{accession}/discover")
    def api_protein_discover(accession: str, db_id: Optional[str] = None, species_id: Optional[str] = None):
        db = _get_db(db_id)
        detail = get_protein_detail(db, accession=accession, species_id=species_id, projects_db_path=app.state.projects_db)
        if not detail:
            raise HTTPException(status_code=404, detail=f"Proteína '{accession}' não encontrada.")
        res = fetch_and_cache_interpro(
            db,
            accession=detail["accession"],
            species_id=detail["species_id"],
            projects_db_path=app.state.projects_db,
        )
        updated = get_protein_detail(
            db,
            accession=detail["accession"],
            species_id=detail["species_id"],
            projects_db_path=app.state.projects_db,
        )
        return {"discovery": res, "protein": updated}

    @app.get("/api/compare")
    def api_compare(
        exp_a: str,
        layer_a: str,
        exp_b: str,
        layer_b: str,
        db_id: Optional[str] = None,
        species_id: Optional[str] = None,
        q: str = "",
        only_uncharacterized: bool = False,
        only_tm: bool = False,
        only_shared: bool = False,
        only_inversions: bool = False,
        only_discordant_or_sig: bool = False,
        min_abs_logfc: float = Query(0.0, ge=0.0, le=50.0),
        limit: int = Query(250, ge=1, le=500),
    ):
        return compare_experiments(
            _get_db(db_id),
            exp_a=exp_a,
            layer_a=layer_a,
            exp_b=exp_b,
            layer_b=layer_b,
            species_id=species_id,
            q=q,
            only_uncharacterized=only_uncharacterized,
            only_tm=only_tm,
            only_shared=only_shared,
            only_inversions=only_inversions,
            only_discordant_or_sig=only_discordant_or_sig,
            min_abs_logfc=min_abs_logfc,
            limit=limit,
            projects_db_path=app.state.projects_db,
        )

    @app.get("/api/compare/matrix")
    def api_compare_matrix(db_id: Optional[str] = None, species_id: Optional[str] = None):
        return compare_matrix(_get_db(db_id), species_id=species_id, projects_db_path=app.state.projects_db)

    @app.post("/api/batch/annotate")
    def api_batch_annotate(req: BatchAnnotateRequest):
        db = _get_db(req.db_id)
        ov = get_overview(db, species_id=req.species_id, projects_db_path=app.state.projects_db)
        items = [{"input_id": x} for x in req.ids if str(x).strip()]
        return annotate_batch_ids(
            db,
            raw_items=items,
            id_field="input_id",
            species_id=ov["species_id"],
            include_experiment_id=req.include_experiment_id,
            projects_db_path=app.state.projects_db,
        )

    @app.post("/api/batch/upload_inspect")
    async def api_upload_inspect(
        file: UploadFile = File(...),
        sheet_name: Optional[str] = Form(None),
    ):
        content = await file.read()
        try:
            return inspect_uploaded_file(content, file.filename or "upload.tsv", sheet_name=sheet_name)
        except Exception as exc:
            raise HTTPException(status_code=400, detail=f"Não foi possível ler a planilha: {exc}")

    @app.post("/api/batch/annotate_file")
    async def api_batch_annotate_file(
        file: UploadFile = File(...),
        id_col: str = Form(...),
        sheet_name: Optional[str] = Form(None),
        db_id: Optional[str] = Form(None),
        species_id: Optional[str] = Form(None),
        include_experiment_id: Optional[str] = Form(None),
    ):
        from ..services.experiment_io import _read_table_bytes

        db = _get_db(db_id)
        ov = get_overview(db, species_id=species_id, projects_db_path=app.state.projects_db)
        content = await file.read()
        try:
            df = _read_table_bytes(content, file.filename or "upload.tsv", sheet_name=sheet_name)
        except Exception as exc:
            raise HTTPException(status_code=400, detail=f"Não foi possível ler a planilha: {exc}")
        if id_col not in df.columns:
            raise HTTPException(status_code=400, detail=f"Coluna '{id_col}' não encontrada.")
        records = df.fillna("").to_dict(orient="records")
        return annotate_batch_ids(
            db,
            raw_items=records,
            id_field=id_col,
            species_id=ov["species_id"],
            include_experiment_id=include_experiment_id or None,
            projects_db_path=app.state.projects_db,
        )

    @app.post("/api/experiments/upload")
    async def api_experiment_upload(
        file: UploadFile = File(...),
        exp_name: str = Form(...),
        project_name: str = Form(""),
        condition_test: str = Form(""),
        condition_control: str = Form(""),
        target_exp_id: Optional[str] = Form(None),
        assay_type: str = Form("proteomics_dia"),
        layer_name: str = Form("padrao"),
        id_col: str = Form(...),
        logfc_col: Optional[str] = Form(None),
        adjp_col: Optional[str] = Form(None),
        adjp_is_neg_log10: bool = Form(False),
        p_value_type: Optional[str] = Form(None),
        status_col: Optional[str] = Form(None),
        nprec_col: Optional[str] = Form(None),
        filter_contaminants: bool = Form(True),
        confounds_note: str = Form(""),
        sheet_name: Optional[str] = Form(None),
        db_id: Optional[str] = Form(None),
        species_id: Optional[str] = Form(None),
    ):
        db = _get_db(db_id)
        ov = get_overview(db, species_id=species_id, projects_db_path=app.state.projects_db)
        content = await file.read()
        try:
            return ingest_experiment_file(
                db_path=db,
                projects_db_path=app.state.projects_db,
                file_bytes=content,
                filename=file.filename or "experimento.tsv",
                exp_name=exp_name,
                project_name=project_name,
                condition_test=condition_test,
                condition_control=condition_control,
                target_exp_id=target_exp_id or None,
                assay_type=assay_type,
                layer_name=layer_name,
                id_col=id_col,
                logfc_col=logfc_col or None,
                adjp_col=adjp_col or None,
                adjp_is_neg_log10=adjp_is_neg_log10,
                p_value_type=p_value_type or None,
                status_col=status_col or None,
                nprec_col=nprec_col or None,
                filter_contaminants=filter_contaminants,
                confounds_note=confounds_note,
                species_id=ov["species_id"],
                sheet_name=sheet_name if (sheet_name is not None and sheet_name != "") else None,
            )
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc))

    @app.delete("/api/experiments/{exp_id}")
    def api_experiment_delete(exp_id: str, db_id: Optional[str] = None):
        res = delete_experiment(_get_db(db_id), exp_id=exp_id, projects_db_path=app.state.projects_db)
        if not res["deleted"]:
            raise HTTPException(status_code=404, detail=f"Experimento '{exp_id}' não encontrado.")
        return res

    @app.delete("/api/experiments")
    def api_experiments_delete_all(db_id: Optional[str] = None, species_id: Optional[str] = None, all_species: bool = False):
        db = _get_db(db_id)
        if all_species:
            return delete_all_experiments(db, species_id=None, projects_db_path=app.state.projects_db)
        ov = get_overview(db, species_id=species_id, projects_db_path=app.state.projects_db)
        return delete_all_experiments(db, species_id=ov["species_id"], projects_db_path=app.state.projects_db)

    @app.post("/api/export/xlsx")
    def api_export_xlsx(req: BatchExportRequest):
        data = build_audited_excel_bytes(
            _get_db(req.db_id),
            annotated_rows=req.rows,
            context_note=req.context_note,
        )
        stamp = dt.datetime.now().strftime("%Y%m%d_%H%M%S")
        fname = req.filename or f"dicionario_ortologia_{stamp}.xlsx"
        headers = {"Content-Disposition": f'attachment; filename="{fname}"'}
        if req.save_to_saidas:
            saved = save_output_file(app.state.saidas_root, "tabelas", fname, data)
            headers["X-Saved-Relative-Path"] = saved["relative_path"]
            headers["X-Saved-Full-Path"] = saved["saved_path"]
        return Response(
            content=data,
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers=headers,
        )

    @app.post("/api/saidas/salvar")
    def api_save_output(req: SaveOutputRequest):
        try:
            raw = base64.b64decode(req.content_base64)
            return save_output_file(app.state.saidas_root, req.subfolder, req.filename, raw)
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc))

    app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")
    return app


def run_cli() -> None:
    import uvicorn

    pkg_root = Path(__file__).resolve().parents[3]
    default_data_dir = pkg_root / "data"
    default_proj = pkg_root / "projetos" / "projetos.sqlite"
    parser = argparse.ArgumentParser(description="Inicia o servidor visual local do Dicionário de Ortologia.")
    parser.add_argument("--data-dir", default=str(default_data_dir), help="Pasta com bancos *.sqlite (modo multi-espécie).")
    parser.add_argument("--db", default=None, help="Opcional: força um único arquivo .sqlite de dicionário.")
    parser.add_argument("--projects-db", default=str(default_proj), help="Banco SQLite separado de projetos do usuário.")
    parser.add_argument("--host", default="127.0.0.1", help="Host de escuta (padrão 127.0.0.1).")
    parser.add_argument("--port", type=int, default=8765, help="Porta HTTP local (padrão 8765).")
    args = parser.parse_args()

    app = create_app(db_path=args.db, data_dir=args.data_dir, projects_db=args.projects_db)
    print(f"Dicionário de Ortologia v{__version__} rodando em http://{args.host}:{args.port}")
    print(f"  Dicionários (somente leitura): {args.db or args.data_dir}")
    print(f"  Projetos & cache ao vivo (RW): {args.projects_db}")
    uvicorn.run(app, host=args.host, port=args.port, log_level="info")


if __name__ == "__main__":
    run_cli()
