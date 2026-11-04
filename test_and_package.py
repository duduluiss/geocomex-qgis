# -*- coding: utf-8 -*-
"""
Script de testes automatizados e empacotamento (.zip) do plugin GeoComex.
"""

import os
import shutil
import sys
import zipfile

PROJECT_ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, PROJECT_ROOT)

from geocomex_qgis.core.municipality_mapper import MunicipalityMapper
from geocomex_qgis.core.ibge_api import IbgeMalhasClient
from geocomex_qgis.core.comex_client import ComexStatClient, ComexQuery


def test_mapper():
    mapper = MunicipalityMapper.instance()
    code, uf, nome = mapper.resolve(None, "SC", "FLORIANOPOLIS")
    assert code == "4205407" and uf == "SC", f"Erro Florianópolis: {code}, {uf}"

    code, uf, nome = mapper.resolve("355030")
    assert code == "3550308", f"Erro SP 6 dígitos: {code}"

    c_grao, _, _ = mapper.resolve(None, None, "SC-GRAO PARA")
    assert c_grao == "4206108", f"Erro Grão-Pará: {c_grao}"

    print("[OK] MunicipalityMapper validado com sucesso!")


def test_client_aggregation():
    client = ComexStatClient()
    # Teste de agregação rápida com ano 2024 (SC)
    query = ComexQuery(years=[2024], flows=("EXP",), ufs={"SC"})
    res = client.aggregate(query, lambda p, m: None)
    assert len(res.records) > 0, "Nenhum município retornado para SC 2024!"
    assert any(r["CD_MUN_IBGE"] == "4205407" for r in res.records), "Florianópolis ausente em SC 2024!"
    print(f"[OK] ComexStatClient validado com {len(res.records)} municípios exportadores em SC (2024)!")


def test_ibge_api():
    client = IbgeMalhasClient()
    path = client.fetch_geojson_for_ufs(["SC"], qualidade="minima")
    assert os.path.exists(path) and os.path.getsize(path) > 1000
    print(f"[OK] IbgeMalhasClient validado! Cache: {path}")


def package_and_sync():
    plugin_folder = os.path.join(PROJECT_ROOT, "geocomex_qgis")
    out_zip = os.path.join(PROJECT_ROOT, "geocomex_qgis.zip")

    with zipfile.ZipFile(out_zip, "w", zipfile.ZIP_DEFLATED) as zf:
        for root, dirs, files in os.walk(plugin_folder):
            dirs[:] = [d for d in dirs if d != "__pycache__" and not d.startswith(".")]
            for file in files:
                if file.endswith((".pyc", ".pyo")) or file.startswith("."):
                    continue
                abs_path = os.path.join(root, file)
                rel_path = os.path.relpath(abs_path, PROJECT_ROOT)
                zf.write(abs_path, rel_path)

    print(f"[OK] Pacote ZIP gerado: {out_zip} ({os.path.getsize(out_zip):,} bytes)")

    # Sincroniza na pasta do QGIS 4 ativo
    qgis4_dir = os.path.expandvars(r"%APPDATA%\QGIS\QGIS4\profiles\default\python\plugins\geocomex_qgis")
    if os.path.exists(os.path.dirname(qgis4_dir)):
        if os.path.exists(qgis4_dir):
            shutil.rmtree(qgis4_dir)
        shutil.copytree(plugin_folder, qgis4_dir)
        print(f"[OK] Plugin sincronizado na pasta ativa do QGIS 4: {qgis4_dir}")

    from upload_to_qgis_hub import validate_qgis_zip
    ok, msgs = validate_qgis_zip(out_zip)
    for m in msgs:
        print(m)
    assert ok, "Falha na validação oficial do repositório de complementos do QGIS!"


if __name__ == "__main__":
    test_mapper()
    test_client_aggregation()
    test_ibge_api()
    package_and_sync()
