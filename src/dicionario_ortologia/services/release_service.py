"""Serviço de instalação, verificação de GitHub Releases e validação SHA-256 de pacotes .zip de bancos."""

from __future__ import annotations

from datetime import datetime, timezone
import json
import re
import shutil
import tempfile
import zipfile
from pathlib import Path
from typing import Any, Dict, List, Optional

import httpx

from .. import __version__
from ..core.parsers import sha256_file

INSTALLED_RELEASE_FILENAME = ".installed_release.json"


def load_release_sources(pkg_root: Path) -> Dict[str, Any]:
    cfg_path = pkg_root / "configs" / "release_sources.json"
    if not cfg_path.exists():
        return {}
    try:
        return json.loads(cfg_path.read_text(encoding="utf-8"))
    except Exception:
        return {}


def get_installed_release_info(data_dir: Path) -> Dict[str, Any]:
    """Lê metadados da última Release efetivamente instalada em ``data/.installed_release.json``."""
    marker = Path(data_dir) / INSTALLED_RELEASE_FILENAME
    if not marker.exists():
        return {}
    try:
        data = json.loads(marker.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def get_installed_release_version(data_dir: Path, cfg: Optional[Dict[str, Any]] = None) -> str:
    """Retorna a versão dos bancos efetivamente instalados em ``data/`` (fallback para ``release_sources.json``)."""
    info = get_installed_release_info(data_dir)
    has_dbs = any(Path(data_dir).glob("*.sqlite")) if Path(data_dir).exists() else False
    if has_dbs and info.get("version"):
        return str(info["version"]).strip().lstrip("v")
    cfg = cfg or {}
    return str(cfg.get("version") or __version__).strip().lstrip("v")


def record_installed_release(
    data_dir: Path,
    version: str,
    tag_name: str = "",
    zip_sha256: str = "",
    sha256_verified: bool = False,
    sha256_source: str = "none",
    source_url: str = "",
) -> Path:
    """Persiste em ``data/.installed_release.json`` a versão da Release recém-instalada."""
    data_dir = Path(data_dir)
    data_dir.mkdir(parents=True, exist_ok=True)
    clean_ver = str(version or tag_name or __version__).strip().lstrip("v")
    payload = {
        "version": clean_ver,
        "tag_name": str(tag_name or (f"v{clean_ver}" if clean_ver else "")),
        "installed_at_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "zip_sha256": str(zip_sha256 or ""),
        "sha256_verified": bool(sha256_verified),
        "sha256_source": str(sha256_source or "none"),
        "source_url": str(source_url or ""),
    }
    marker = data_dir / INSTALLED_RELEASE_FILENAME
    marker.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return marker


def _extract_sha256_digest(asset: Optional[Dict[str, Any]]) -> str:
    """Extrai hash SHA-256 de 64 hex do campo nativo ``digest`` da API do GitHub Releases."""
    if not asset:
        return ""
    raw = str(asset.get("digest") or "").strip()
    if raw.lower().startswith("sha256:"):
        cand = raw.split(":", 1)[1].strip().lower()
        if re.fullmatch(r"[0-9a-f]{64}", cand):
            return cand
    return ""


def parse_github_release_payload(payload: Dict[str, Any]) -> Dict[str, Any]:
    """Extrai tag, data, URL e digest SHA-256 do asset ``.zip`` de bancos a partir da API do GitHub Releases."""
    tag = str(payload.get("tag_name") or "").strip()
    published_at = str(payload.get("published_at") or "").strip()
    html_url = str(payload.get("html_url") or "").strip()
    assets = payload.get("assets") or []
    zip_asset = None
    for a in assets:
        name = str(a.get("name") or "")
        if name.lower().endswith(".zip") and "bancos" in name.lower():
            zip_asset = a
            break
    if zip_asset is None:
        for a in assets:
            if str(a.get("name") or "").lower().endswith(".zip"):
                zip_asset = a
                break
    return {
        "tag_name": tag,
        "published_at": published_at,
        "html_url": html_url,
        "asset_name": str(zip_asset.get("name") or "") if zip_asset else "",
        "asset_bytes": int(zip_asset.get("size") or 0) if zip_asset else 0,
        "asset_sha256": _extract_sha256_digest(zip_asset),
        "download_url": str(zip_asset.get("browser_download_url") or "") if zip_asset else "",
    }


def check_latest_github_release(
    pkg_root: Path,
    timeout_s: float = 12.0,
    data_dir: Optional[Path] = None,
) -> Dict[str, Any]:
    """Consulta a última Release publicada no repositório GitHub configurado em ``release_sources.json``."""
    cfg = load_release_sources(pkg_root)
    repo = str(cfg.get("github_repo") or "").strip().strip("/")
    resolved_data_dir = Path(data_dir) if data_dir is not None else (pkg_root / "data")
    local_version = get_installed_release_version(resolved_data_dir, cfg)
    fallback_url = str(cfg.get("download_url") or "").strip()

    if not repo:
        return {
            "status": "nao_configurado",
            "local_version": local_version,
            "github_repo": "",
            "download_url": fallback_url,
            "message": (
                "Repositório GitHub ainda não configurado em configs/release_sources.json "
                "(preencha 'github_repo': 'usuario/repositorio' após publicar a Release)."
            ),
            "remote": None,
        }

    url = f"https://api.github.com/repos/{repo}/releases/latest"
    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": f"DicionarioOrtologia/{__version__}",
        "Connection": "close",
    }
    limits = httpx.Limits(max_keepalive_connections=0, max_connections=4)
    try:
        with httpx.Client(timeout=timeout_s, headers=headers, limits=limits, follow_redirects=True) as client:
            resp = client.get(url)
            resp.raise_for_status()
            remote = parse_github_release_payload(resp.json())
    except Exception as exc:
        return {
            "status": "offline_ou_erro",
            "local_version": local_version,
            "github_repo": repo,
            "download_url": fallback_url,
            "message": f"Não foi possível consultar o GitHub Releases agora ({exc.__class__.__name__}).",
            "remote": None,
        }

    remote_ver = remote["tag_name"].lstrip("v")
    has_newer = bool(remote_ver and remote_ver != local_version)
    return {
        "status": "atualizacao_disponivel" if has_newer else "atualizado",
        "local_version": local_version,
        "github_repo": repo,
        "download_url": remote["download_url"] or fallback_url,
        "message": (
            f"Nova Release disponível no GitHub: {remote['tag_name']} ({remote['asset_name']})."
            if has_newer
            else f"Release mais recente do GitHub: {remote['tag_name']} (mesma versão instalada {local_version})."
        ),
        "remote": remote,
    }


def _species_prefix(filename: str) -> str:
    m = re.match(r"^([a-zA-Z0-9]+)_dicionario_v", filename)
    return m.group(1).lower() if m else ""


def safe_extract_databases_zip(zip_path: Path, dest_dir: Path) -> List[Path]:
    """Extrai somente ``*.sqlite`` e ``*_manifesto.json`` na raiz do .zip, bloqueando zip-slip."""
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest_resolved = dest_dir.resolve()
    extracted: List[Path] = []
    with zipfile.ZipFile(zip_path, "r") as zf:
        for member in zf.infolist():
            if member.is_dir():
                continue
            name = Path(member.filename).name
            if member.filename != name or ".." in member.filename or not (
                name.endswith(".sqlite") or name.endswith("_manifesto.json")
            ):
                raise ValueError(f"Entrada suspeita ou não permitida no arquivo .zip: '{member.filename}'")
            target = (dest_resolved / name).resolve()
            if target.parent != dest_resolved:
                raise ValueError(f"Caminho de extração inválido: '{member.filename}'")
            tmp_out = target.with_suffix(target.suffix + ".tmp")
            with zf.open(member, "r") as src_fh, open(tmp_out, "wb") as dst_fh:
                shutil.copyfileobj(src_fh, dst_fh, length=1024 * 1024)
            shutil.move(str(tmp_out), str(target))
            extracted.append(target)

    # Remove versões antigas substituídas da mesma espécie em data/ (evita duplicidade no seletor)
    new_names = {p.name for p in extracted}
    new_prefixes = {_species_prefix(p.name) for p in extracted if p.suffix == ".sqlite"} - {""}
    for existing in list(dest_resolved.glob("*.sqlite")) + list(dest_resolved.glob("*_manifesto.json")):
        if existing.name not in new_names and _species_prefix(existing.name) in new_prefixes:
            existing.unlink(missing_ok=True)

    return extracted


def restore_databases_from_zip(
    zip_path: Path,
    data_dir: Path,
    expected_zip_sha256: Optional[str] = None,
    expected_db_hashes: Optional[Dict[str, str]] = None,
) -> Dict[str, Any]:
    """Valida SHA-256 do .zip e de cada .sqlite extraído em ``data_dir``."""
    zp = Path(zip_path).resolve()
    if not zp.exists():
        raise FileNotFoundError(f"Arquivo .zip não encontrado: {zp}")

    actual_zip_sha = sha256_file(zp)
    sha_checked = False
    if expected_zip_sha256:
        if actual_zip_sha.lower() != expected_zip_sha256.strip().lower():
            raise ValueError(
                f"SHA-256 do arquivo .zip não confere (esperado={expected_zip_sha256[:16]}..., obtido={actual_zip_sha[:16]}...)."
            )
        sha_checked = True

    extracted = safe_extract_databases_zip(zp, data_dir)
    verified: Dict[str, str] = {}
    for fpath in extracted:
        if fpath.suffix == ".sqlite":
            got_sha = sha256_file(fpath)
            if expected_db_hashes and fpath.name in expected_db_hashes:
                exp = expected_db_hashes[fpath.name].strip().lower()
                if got_sha.lower() != exp:
                    fpath.unlink(missing_ok=True)
                    raise ValueError(
                        f"SHA-256 corrompido em '{fpath.name}'! Arquivo removido por segurança "
                        f"(esperado={exp[:16]}..., obtido={got_sha[:16]}...)."
                    )
                sha_checked = True
            verified[fpath.name] = got_sha

    if not verified:
        raise ValueError("O arquivo .zip não continha nenhum banco *.sqlite válido.")

    return {
        "zip_sha256": actual_zip_sha,
        "sha256_verified": sha_checked,
        "databases": verified,
    }


def _infer_version_from_url(url: str) -> str:
    m = re.search(r"/releases/download/v?([0-9]+(?:\.[0-9]+)+)", url or "")
    if m:
        return m.group(1)
    m2 = re.search(r"_v([0-9]+(?:\.[0-9]+)+)\.zip", url or "")
    return m2.group(1) if m2 else ""


def download_release_zip_and_restore(
    data_dir: Path,
    pkg_root: Path,
    url: Optional[str] = None,
    skip_hash_check: bool = False,
) -> Dict[str, Any]:
    """Baixa o pacote .zip da última Release do GitHub (ou URL explícita) e restaura em ``data_dir``."""
    cfg = load_release_sources(pkg_root)
    dl_url = (url or "").strip()
    latest_remote: Optional[Dict[str, Any]] = None

    if cfg.get("github_repo"):
        latest = check_latest_github_release(pkg_root, data_dir=data_dir)
        latest_remote = latest.get("remote")
        if not dl_url:
            dl_url = str(latest.get("download_url") or "").strip()

    if not dl_url:
        dl_url = str(cfg.get("download_url") or "").strip()
    if not dl_url:
        raise ValueError(
            "Nenhuma Release do GitHub configurada ainda em configs/release_sources.json. "
            "Cole a URL do .zip da Release ou use o botão 'Carregar pacote .zip local'."
        )

    using_pinned_url = bool(cfg.get("download_url")) and (dl_url == str(cfg.get("download_url") or "").strip())
    using_latest_remote = bool(latest_remote) and (dl_url == str(latest_remote.get("download_url") or "").strip())

    exp_zip_sha: Optional[str] = None
    exp_dbs: Optional[Dict[str, str]] = None
    sha256_source = "none"

    if not skip_hash_check:
        if using_pinned_url and (cfg.get("zip_sha256") or cfg.get("databases")):
            exp_zip_sha = cfg.get("zip_sha256") or None
            exp_dbs = cfg.get("databases") or None
            sha256_source = "release_sources.json"
        elif using_latest_remote and latest_remote and latest_remote.get("asset_sha256"):
            exp_zip_sha = str(latest_remote["asset_sha256"])
            sha256_source = "github_release_digest"

    headers = {"User-Agent": f"DicionarioOrtologia/{__version__}", "Connection": "close"}
    timeout = httpx.Timeout(connect=30.0, read=300.0, write=30.0, pool=30.0)
    with tempfile.TemporaryDirectory(prefix="dicionario_dl_") as tmpd:
        tmp_zip = Path(tmpd) / "bancos.zip"
        with httpx.Client(headers=headers, timeout=timeout, follow_redirects=True) as client:
            with client.stream("GET", dl_url) as resp:
                resp.raise_for_status()
                with open(tmp_zip, "wb") as fh:
                    for chunk in resp.iter_bytes(chunk_size=131072):
                        if chunk:
                            fh.write(chunk)
        result = restore_databases_from_zip(tmp_zip, data_dir, exp_zip_sha, exp_dbs)

    installed_tag = (
        str(latest_remote.get("tag_name") or "")
        if using_latest_remote and latest_remote
        else ""
    )
    installed_ver = (
        installed_tag.lstrip("v")
        or _infer_version_from_url(dl_url)
        or (str(cfg.get("version") or __version__).lstrip("v") if using_pinned_url else __version__)
    )
    record_installed_release(
        data_dir=data_dir,
        version=installed_ver,
        tag_name=installed_tag or f"v{installed_ver}",
        zip_sha256=result["zip_sha256"],
        sha256_verified=bool(result["sha256_verified"]),
        sha256_source=sha256_source if result["sha256_verified"] else "none",
        source_url=dl_url,
    )
    result["installed_version"] = installed_ver
    result["sha256_source"] = sha256_source if result["sha256_verified"] else "none"
    return result
