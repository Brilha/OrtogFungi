#!/usr/bin/env python3
"""Launcher multiplataforma v1.0 (Windows, Linux/WSL, macOS) com download automático e abertura do navegador."""

from __future__ import annotations

import argparse
import json
import os
import socket
import subprocess
import sys
import threading
import time
import urllib.request
import webbrowser
from pathlib import Path


def _port_in_use(host: str, port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.4)
        return s.connect_ex((host, port)) == 0


def _find_python(root: Path) -> str:
    candidates = [
        root / ".venv" / "bin" / "python",
        root / ".venv" / "Scripts" / "python.exe",
    ]
    for c in candidates:
        if c.exists():
            return str(c)
    return sys.executable


def _maybe_download_databases(root: Path, py: str) -> None:
    data_dir = root / "data"
    if list(data_dir.glob("*.sqlite")):
        return

    print("[INFO] Nenhum banco *.sqlite encontrado em data/.")
    rs_file = root / "configs" / "release_sources.json"
    dl_url = ""
    gh_repo = ""
    if rs_file.exists():
        try:
            rs = json.loads(rs_file.read_text(encoding="utf-8"))
            dl_url = str(rs.get("download_url") or "").strip()
            gh_repo = str(rs.get("github_repo") or "").strip()
        except Exception:
            dl_url = ""
            gh_repo = ""

    if dl_url or gh_repo:
        print(f"[INFO] Baixando automaticamente os bancos oficiais da Release ({gh_repo or dl_url})...")
        rc = subprocess.call([py, str(root / "scripts" / "baixar_bancos.py")])
        if rc == 0 and list(data_dir.glob("*.sqlite")):
            print("[OK] Bancos baixados e verificados por SHA-256!")
            return
        print("[AVISO] Download automático falhou — abrindo a interface na aba 'Sobre & Atualizações' para carregar .zip manualmente.")
    else:
        print("[INFO] Release oficial ainda não configurada. Abrindo a interface na aba 'Sobre & Atualizações'")
        print("       para você clicar em 'Carregar pacote .zip local' ou colar a URL da Release.")


def _open_browser_when_ready(url: str) -> None:
    health_url = f"{url}/api/health"
    for _ in range(60):
        try:
            with urllib.request.urlopen(health_url, timeout=1.0) as resp:
                if resp.status == 200:
                    try:
                        webbrowser.open(url)
                    except Exception:
                        pass
                    return
        except Exception:
            time.sleep(0.25)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Inicia o Dicionário de Ortologia Fúngica v1.0.")
    parser.add_argument("port", nargs="?", type=int, default=8765, help="Porta HTTP local (padrão 8765).")
    parser.add_argument("--no-browser", action="store_true", help="Não abre o navegador automaticamente.")
    args = parser.parse_args(argv)

    root = Path(__file__).resolve().parent
    host = "127.0.0.1"
    port = args.port
    url = f"http://{host}:{port}"

    if _port_in_use(host, port):
        print(f"[AVISO] A porta {port} já está em uso por outra instância.")
        print("        Se o Dicionário já estiver aberto, acesse:", url)
        print(f"        Ou rode em outra porta: python abrir_dicionario.py {port + 1}")
        if not args.no_browser:
            try:
                webbrowser.open(url)
            except Exception:
                pass
        return 0

    py = _find_python(root)
    _maybe_download_databases(root, py)

    data_dir = root / "data"
    projects_db = root / "projetos" / "projetos.sqlite"
    print(f"Iniciando Dicionário de Ortologia v1.0 em {url}")
    print(f"  Dicionários (somente leitura): {data_dir}")
    print(f"  Projetos & cache ao vivo (RW): {projects_db}")
    print(f"  Saídas (figuras e tabelas):    {root / 'saidas'}")
    print("Pressione Ctrl+C para encerrar.")

    if not args.no_browser:
        threading.Thread(target=_open_browser_when_ready, args=(url,), daemon=True).start()

    cmd = [
        py,
        "-m",
        "dicionario_ortologia.app.server",
        "--data-dir",
        str(data_dir),
        "--projects-db",
        str(projects_db),
        "--host",
        host,
        "--port",
        str(port),
    ]
    os.chdir(root)
    return subprocess.call(cmd)


if __name__ == "__main__":
    raise SystemExit(main())
