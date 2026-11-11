# -*- coding: utf-8 -*-
"""
Suíte de testes automatizados, verificação de segurança/sintaxe e empacotamento (.zip) do plugin GeoComex.
"""

import os
import py_compile
import shutil
import sys
import tempfile
import zipfile

PROJECT_ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, PROJECT_ROOT)

from geocomex_qgis.core.analytics_engine import AnalyticsEngine
from geocomex_qgis.core.comex_client import ComexQuery, ComexStatClient
from geocomex_qgis.core.ibge_api import IbgeMalhasClient
from geocomex_qgis.core.municipality_mapper import MunicipalityMapper
from geocomex_qgis.core.report_renderer import (
    export_full_report_bundle,
    render_single_chart_payload,
)


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise AssertionError(message)


def test_syntax_and_lazy_imports() -> None:
    plugin_root = os.path.join(PROJECT_ROOT, "geocomex_qgis")
    checked = 0
    for root, dirs, files in os.walk(plugin_root):
        dirs[:] = [d for d in dirs if d != "__pycache__"]
        for fname in files:
            if fname.endswith(".py"):
                fpath = os.path.join(root, fname)
                py_compile.compile(fpath, doraise=True)
                checked += 1
    _require(checked >= 9, f"Esperado ao menos 9 módulos Python, encontrados {checked}.")

    # Garante que report_renderer não trava caso matplotlib falte na inicialização do diálogo
    orig_mpl = sys.modules.get("matplotlib")
    try:
        sys.modules["matplotlib"] = None  # type: ignore[assignment]
        from geocomex_qgis.core import report_renderer
        _require(hasattr(report_renderer, "export_full_report_bundle"), "Função ausente em report_renderer.")
        try:
            report_renderer._load_plotting()
        except RuntimeError as exc:
            _require("matplotlib" in str(exc).lower(), "Mensagem esperada ao faltar matplotlib.")
        else:
            raise AssertionError("Era esperado RuntimeError quando matplotlib está indisponível.")
    finally:
        if orig_mpl is None:
            sys.modules.pop("matplotlib", None)
        else:
            sys.modules["matplotlib"] = orig_mpl

    print(f"[OK] Compilação sintática ({checked} arquivos .py) e lazy import validados!")


def test_mapper() -> None:
    mapper = MunicipalityMapper.instance()
    code, uf, _nome = mapper.resolve(None, "SC", "FLORIANOPOLIS")
    _require(code == "4205407" and uf == "SC", f"Erro Florianópolis: {code}, {uf}")

    code, _uf, _nome = mapper.resolve("355030")
    _require(code == "3550308", f"Erro SP 6 dígitos: {code}")

    c_grao, _, _ = mapper.resolve(None, None, "SC-GRAO PARA")
    _require(c_grao == "4206108", f"Erro Grão-Pará: {c_grao}")

    reg = mapper.get_regional_info("4205407")
    _require(bool(reg.get("meso")), "Informação mesorregional ausente para Florianópolis.")

    print("[OK] MunicipalityMapper validado com sucesso!")


def test_client_aggregation() -> None:
    client = ComexStatClient()
    query = ComexQuery(years=[2024], flows=("EXP",), ufs={"SC"})
    res = client.aggregate(query, lambda _p, _m: None)
    _require(len(res.records) > 0, "Nenhum município retornado para SC 2024!")
    _require(any(r["CD_MUN_IBGE"] == "4205407" for r in res.records), "Florianópolis ausente em SC 2024!")

    q_fat = ComexQuery(years=[2024], flows=("EXP",), ufs={"SC"}, fat_agreg="03")
    res_fat = client.aggregate(q_fat, lambda _p, _m: None)
    _require(len(res_fat.records) > 0, "Filtro Fator Agregado '03' não retornou municípios para SC 2024.")

    print(f"[OK] ComexStatClient validado com {len(res.records)} municípios exportadores em SC (2024)!")


def test_ibge_api() -> None:
    client = IbgeMalhasClient()
    path = client.fetch_geojson_for_ufs(["SC"], qualidade="minima")
    _require(os.path.exists(path) and os.path.getsize(path) > 1000, "Arquivo GeoJSON do IBGE inválido.")
    print(f"[OK] IbgeMalhasClient validado! Cache: {path}")


def test_analytics_and_reports() -> None:
    client = ComexStatClient()
    engine = AnalyticsEngine(client)

    with tempfile.TemporaryDirectory(prefix="geocomex_test_") as tmp_dir:
        bundle = engine.run_specific_report(
            report_key="balanca_evolucao",
            uf="SC",
            years=["2024"],
            custom_title="Teste <script>alert(1)</script> & Balança",
            custom_subtitle="Subtítulo seguro",
        )
        _require(len(bundle.tables) >= 1, "Relatório balanca_evolucao deveria gerar ao menos 1 tabela.")
        _require(len(bundle.chart_payloads) >= 1, "Relatório balanca_evolucao deveria gerar ao menos 1 gráfico.")

        out = export_full_report_bundle(
            bundle=bundle,
            output_dir=tmp_dir,
            include_tables=True,
            include_charts=True,
            include_html=True,
        )
        _require(len(out["table_pngs"]) >= 1 and os.path.exists(out["table_pngs"][0][1]), "PNG de tabela não gerado.")
        _require(len(out["chart_pngs"]) >= 1 and os.path.exists(out["chart_pngs"][0][1]), "PNG de gráfico não gerado.")
        _require(len(out["csv_files"]) >= 1 and os.path.exists(out["csv_files"][0]), "CSV de tabela não gerado.")
        _require(bool(out["html_path"]) and os.path.exists(out["html_path"]), "Relatório HTML não gerado.")

        html_text = out["html_content"]
        _require("<script>" not in html_text, "Tag HTML não escapada encontrada em build_html_report!")
        _require("&lt;script&gt;" in html_text, "Escape HTML não aplicado no título customizado!")

        # Testa também donut sem valores positivos (não deve falhar com divisão por zero)
        zero_donut_path = os.path.join(tmp_dir, "zero_donut.png")
        render_single_chart_payload(
            {"type": "donut_chart", "title": "Vazio", "labels": ["A", "B"], "values": [0.0, 0.0]},
            zero_donut_path,
        )
        _require(os.path.exists(zero_donut_path), "Gráfico donut zerado não gerou PNG seguro.")

        for rep_key in ("rank_exp_mun", "pauta_top_sh4_exp", "fator_agregado_exp", "mercados_top_dest_exp"):
            b2 = engine.run_specific_report(report_key=rep_key, uf="SC", years=["2024"], top_n=5)
            _require(bool(b2.tables or b2.chart_payloads), f"Relatório {rep_key} retornou bundle vazio.")

    print("[OK] AnalyticsEngine e report_renderer (PNG/CSV/HTML + escape XSS) validados!")


def package_and_sync() -> None:
    plugin_folder = os.path.join(PROJECT_ROOT, "geocomex_qgis")
    out_zip = os.path.join(PROJECT_ROOT, "geocomex_qgis.zip")

    with zipfile.ZipFile(out_zip, "w", zipfile.ZIP_DEFLATED) as zf:
        for root, dirs, files in os.walk(plugin_folder):
            dirs[:] = sorted(d for d in dirs if d != "__pycache__" and not d.startswith("."))
            for file in sorted(files):
                if file.endswith((".pyc", ".pyo")) or file.startswith("."):
                    continue
                abs_path = os.path.join(root, file)
                rel_path = os.path.relpath(abs_path, PROJECT_ROOT).replace("\\", "/")
                zf.write(abs_path, rel_path)

    print(f"[OK] Pacote ZIP gerado: {out_zip} ({os.path.getsize(out_zip):,} bytes)")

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
    _require(ok, "Falha na validação oficial do repositório de complementos do QGIS!")


if __name__ == "__main__":
    test_syntax_and_lazy_imports()
    test_mapper()
    test_client_aggregation()
    test_ibge_api()
    test_analytics_and_reports()
    package_and_sync()
