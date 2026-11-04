# -*- coding: utf-8 -*-
"""
Janela principal do GeoComex - Espacializador de Comércio Exterior (Comex Stat / MDIC).
"""

import csv
import logging
import os
from typing import Any, Callable, Dict, List, Optional

from qgis.core import QgsProject
from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QCompleter,
    QDialog,
    QFileDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
)

from ..core.background_job import BackgroundJob
from ..core.comex_client import ComexQuery, ComexStatClient
from ..core.ibge_api import IbgeMalhasClient
from ..core.layer_builder import GeoComexLayerBuilder

LOGGER = logging.getLogger("GeoComex")

UFS = [
    "AC", "AL", "AM", "AP", "BA", "CE", "DF", "ES", "GO", "MA", "MG", "MS", "MT", "PA",
    "PB", "PE", "PI", "PR", "RJ", "RN", "RO", "RR", "RS", "SC", "SE", "SP", "TO",
]

# (rótulo, campo, tipo de mapa, paleta padrão)
VARIABLES = [
    ("Exportações (US$ FOB)", "EXP_FOB", "value", "blue"),
    ("Importações (US$ FOB)", "IMP_FOB", "value", "amber"),
    ("Corrente de comércio (Exp. + Imp., US$ FOB)", "CORRENTE", "value", "purple"),
    ("Saldo da balança comercial (Exp. - Imp.)", "SALDO_FOB", "balance", ""),
    ("Exportações em peso (kg líquido)", "EXP_KG", "value", "green"),
    ("Importações em peso (kg líquido)", "IMP_KG", "value", "amber"),
    ("Produto principal exportado (SH4)", "PROD_PRINC", "category", ""),
    ("Principal país de destino das exportações", "DEST_PRINC", "category", ""),
    ("Principal país de origem das importações", "ORIG_PRINC", "category", ""),
]

MONTHS = ["Jan", "Fev", "Mar", "Abr", "Mai", "Jun", "Jul", "Ago", "Set", "Out", "Nov", "Dez"]


def _enum(owner: Any, scope: str, name: str) -> Any:
    """Acessa enums de forma compatível com Qt5 (plano) e Qt6 (escopado)."""
    scoped = getattr(owner, scope, None)
    if scoped is not None and hasattr(scoped, name):
        return getattr(scoped, name)
    return getattr(owner, name)


class GeoComexDialog(QDialog):
    def __init__(self, iface, parent=None):
        super().__init__(parent or (iface.mainWindow() if iface else None))
        self.iface = iface
        self.client = ComexStatClient()
        self._job: Optional[BackgroundJob] = None
        self.setWindowTitle("GeoComex - Espacializador de Comércio Exterior (Comex Stat / MDIC)")
        self.resize(640, 780)
        self._build_ui()
        self._load_catalogs()

    # ------------------------------------------------------------------ UI
    def _build_ui(self) -> None:
        root = QVBoxLayout(self)

        intro = QLabel(
            "Exportações e importações por município (domicílio fiscal da empresa), a partir da "
            "base bruta oficial do Comex Stat (MDIC). Os arquivos ficam em cache local após o primeiro download."
        )
        intro.setWordWrap(True)
        root.addWidget(intro)

        # Recorte
        g_rec = QGroupBox("1. Recorte territorial e temporal")
        f_rec = QFormLayout(g_rec)
        self.cmb_uf = QComboBox()
        self.cmb_uf.addItem("Brasil (todas as UFs)", "")
        for uf in UFS:
            self.cmb_uf.addItem(uf, uf)
        self.cmb_uf.setCurrentIndex(UFS.index("SC") + 1)
        f_rec.addRow("Unidade da Federação:", self.cmb_uf)

        self.lst_years = QListWidget()
        self.lst_years.setSelectionMode(_enum(QAbstractItemView, "SelectionMode", "ExtendedSelection"))
        self.lst_years.setMaximumHeight(110)
        for y in ComexStatClient.available_years():
            self.lst_years.addItem(str(y))
        if self.lst_years.count() > 1:
            self.lst_years.item(1).setSelected(True)
        f_rec.addRow("Ano(s) (valores somados):", self.lst_years)

        h_m = QHBoxLayout()
        self.sp_m0 = QSpinBox()
        self.sp_m1 = QSpinBox()
        for sp, val in ((self.sp_m0, 1), (self.sp_m1, 12)):
            sp.setRange(1, 12)
            sp.setValue(val)
        h_m.addWidget(QLabel("de"))
        h_m.addWidget(self.sp_m0)
        h_m.addWidget(QLabel("até"))
        h_m.addWidget(self.sp_m1)
        h_m.addStretch(1)
        f_rec.addRow("Meses:", h_m)
        root.addWidget(g_rec)

        # Filtros
        g_fil = QGroupBox("2. Filtros opcionais")
        f_fil = QFormLayout(g_fil)
        self.cmb_prod = QComboBox()
        self.cmb_prod.setEditable(True)
        self.cmb_prod.addItem("Todos os produtos", "")
        self.cmb_prod.lineEdit().setPlaceholderText("Digite parte do nome ou código SH2/SH4 (ex.: soja, 0207)")
        f_fil.addRow("Produto (SH):", self.cmb_prod)

        self.cmb_pais = QComboBox()
        self.cmb_pais.setEditable(True)
        self.cmb_pais.addItem("Todos os países", "")
        f_fil.addRow("País parceiro:", self.cmb_pais)
        root.addWidget(g_fil)

        # Mapa
        g_map = QGroupBox("3. Variável e simbologia")
        f_map = QFormLayout(g_map)
        self.cmb_var = QComboBox()
        for label, fld, kind, pal in VARIABLES:
            self.cmb_var.addItem(label, (fld, kind, pal))
        f_map.addRow("Variável mapeada:", self.cmb_var)

        self.cmb_symb = QComboBox()
        self.cmb_symb.addItem("Círculos proporcionais no centroide", "circles")
        self.cmb_symb.addItem("Mapa coroplético (quantis)", "choropleth")
        f_map.addRow("Técnica:", self.cmb_symb)

        self.chk_csv = QCheckBox("Exportar também a tabela agregada em CSV")
        f_map.addRow("", self.chk_csv)
        self.cmb_var.currentIndexChanged.connect(self._on_var_changed)
        root.addWidget(g_map)

        # Ações
        h_btn = QHBoxLayout()
        self.btn_run = QPushButton("Consultar e gerar camada no QGIS")
        self.btn_run.setMinimumHeight(30)
        self.btn_run.clicked.connect(self._run)
        self.btn_cancel = QPushButton("Cancelar")
        self.btn_cancel.setEnabled(False)
        self.btn_cancel.clicked.connect(self._cancel)
        h_btn.addStretch(1)
        h_btn.addWidget(self.btn_cancel)
        h_btn.addWidget(self.btn_run)
        root.addLayout(h_btn)

        self.progress = QProgressBar()
        self.progress.setRange(0, 100)
        root.addWidget(self.progress)
        self.txt_log = QPlainTextEdit()
        self.txt_log.setReadOnly(True)
        root.addWidget(self.txt_log, 1)

        src = QLabel("Fonte dos dados: MDIC/SECEX - Comex Stat. Malha municipal: IBGE.")
        src.setStyleSheet("color: #64748b; font-size: 10px;")
        root.addWidget(src)

    def _on_var_changed(self) -> None:
        _fld, kind, _pal = self.cmb_var.currentData()
        self.cmb_symb.setEnabled(kind == "value")

    def _log(self, msg: str) -> None:
        self.txt_log.appendPlainText(msg)
        LOGGER.info(msg)

    # ------------------------------------------------------------------ jobs
    def _start_job(self, fn: Callable, on_success: Callable, start_msg: str) -> None:
        self._job = BackgroundJob(fn)
        self._job.progress.connect(self._on_progress)
        self._job.succeeded.connect(lambda r: self._job_done(on_success, r))
        self._job.failed.connect(self._on_failed)
        self._job.cancelled.connect(self._on_cancelled)
        self._set_busy(True)
        self._log(start_msg)
        self._job.start()

    def _set_busy(self, busy: bool) -> None:
        self.btn_run.setEnabled(not busy)
        self.btn_cancel.setEnabled(busy)

    def _on_progress(self, pct: int, msg: str) -> None:
        self.progress.setValue(pct)
        if msg and msg != getattr(self, "_last_msg", ""):
            self._last_msg = msg
            if not msg.startswith("Baixando") and "linhas" not in msg:
                self._log(msg)
            else:
                self.progress.setFormat(f"%p% - {msg}")

    def _job_done(self, on_success: Callable, result: Any) -> None:
        self._set_busy(False)
        self.progress.setFormat("%p%")
        try:
            on_success(result)
        except Exception as exc:  # noqa: BLE001 - erro deve ser exibido, nunca derrubar o QGIS
            LOGGER.exception("Falha ao finalizar")
            self._on_failed(str(exc))

    def _on_failed(self, msg: str) -> None:
        self._set_busy(False)
        self.progress.setFormat("%p%")
        self._log(f"ERRO: {msg}")
        QMessageBox.critical(self, "GeoComex", f"Falha no processamento:\n{msg}")

    def _on_cancelled(self) -> None:
        self._set_busy(False)
        self.progress.setFormat("%p%")
        self._log("Operação cancelada pelo usuário.")

    def _cancel(self) -> None:
        if self._job is not None:
            self._job.request_cancel()

    def reject(self) -> None:  # noqa: D401
        if self._job is not None and self._job.isRunning():
            self._job.request_cancel()
        super().reject()

    # ------------------------------------------------------------------ catálogos
    def _load_catalogs(self) -> None:
        def work(report):
            return self.client.products(report), self.client.countries(report)

        self._start_job(work, self._fill_catalogs, "Carregando catálogos de produtos (SH) e países do MDIC...")

    def _fill_catalogs(self, result) -> None:
        prods, countries = result
        items: List[str] = []
        for code, name in sorted(prods["sh2"].items()):
            items.append(f"{code} - {name}")
        for code, name in sorted(prods["sh4"].items()):
            items.append(f"{code} - {name}")
        for it in items:
            self.cmb_prod.addItem(it, it.split(" ")[0])
        for code, name in sorted(countries.items(), key=lambda kv: kv[1]):
            if code != "000":
                self.cmb_pais.addItem(name, code)
        for cmb in (self.cmb_prod, self.cmb_pais):
            comp = QCompleter(cmb.model(), cmb)
            comp.setCaseSensitivity(_enum(Qt, "CaseSensitivity", "CaseInsensitive"))
            comp.setFilterMode(_enum(Qt, "MatchFlag", "MatchContains"))
            comp.setCompletionMode(_enum(QCompleter, "CompletionMode", "PopupCompletion"))
            cmb.setCompleter(comp)
            cmb.setInsertPolicy(_enum(QComboBox, "InsertPolicy", "NoInsert"))
        self._log(f"Catálogos prontos: {len(prods['sh4'])} produtos SH4, {len(prods['sh2'])} capítulos SH2, {len(countries)} países.")

    # ------------------------------------------------------------------ execução
    def _resolve_combo_code(self, cmb: QComboBox) -> str:
        text = cmb.currentText().strip()
        idx = cmb.findText(text)
        if idx >= 0:
            return cmb.itemData(idx) or ""
        token = text.split(" ")[0]
        return token if token.isdigit() else ""

    def _run(self) -> None:
        years = sorted(int(i.text()) for i in self.lst_years.selectedItems())
        if not years:
            QMessageBox.warning(self, "GeoComex", "Selecione ao menos um ano.")
            return
        m0, m1 = self.sp_m0.value(), self.sp_m1.value()
        if m0 > m1:
            QMessageBox.warning(self, "GeoComex", "O mês inicial deve ser menor ou igual ao mês final.")
            return

        uf = self.cmb_uf.currentData()
        prod = self._resolve_combo_code(self.cmb_prod)
        if self.cmb_prod.currentText().strip() and self.cmb_prod.currentIndex() != 0 and not prod:
            QMessageBox.warning(self, "GeoComex", "Produto não reconhecido. Escolha um item da lista ou informe um código SH2/SH4.")
            return
        pais = self._resolve_combo_code(self.cmb_pais)
        fld, kind, pal = self.cmb_var.currentData()

        csv_path = ""
        if self.chk_csv.isChecked():
            csv_path, _ = QFileDialog.getSaveFileName(self, "Salvar tabela CSV", "geocomex.csv", "CSV (*.csv)")
            if not csv_path:
                return

        flows = ("EXP", "IMP")
        if fld in ("EXP_FOB", "EXP_KG", "PROD_PRINC", "DEST_PRINC"):
            flows = ("EXP",)
        elif fld in ("IMP_FOB", "IMP_KG", "ORIG_PRINC"):
            flows = ("IMP",)

        query = ComexQuery(
            years=years, flows=flows, ufs={uf} if uf else None,
            sh_prefixes=[prod] if prod else None, countries={pais} if pais else None,
            month_start=m0, month_end=m1,
        )
        params = {
            "field": fld, "kind": kind, "palette": pal, "symb": self.cmb_symb.currentData(),
            "csv": csv_path, "uf": uf or "BR", "pais_nome": self.cmb_pais.currentText() if pais else "",
        }

        def work(report):
            res = self.client.aggregate(query, report)
            if not res.records:
                return {"result": res, "geojson": ""}
            report(99, "Obtendo malha municipal do IBGE...")
            geo = IbgeMalhasClient().fetch_geojson_for_ufs(sorted(query.ufs) if query.ufs else res.detected_ufs)
            return {"result": res, "geojson": geo}

        period = f"{years[0]}" if len(years) == 1 else f"{years[0]}-{years[-1]}"
        self._log(f"Consulta: {params['uf']} | {period} | meses {m0}-{m1} | fluxo {'/'.join(flows)}")
        self._start_job(work, lambda p: self._finish(p, params, period), "Iniciando processamento em segundo plano...")

    def _finish(self, payload: Dict[str, Any], params: Dict[str, Any], period: str) -> None:
        res = payload["result"]
        for y, tot in sorted(res.yearly_totals.items()):
            parts = [f"{k}: US$ {v / 1e6:,.1f} mi".replace(",", "X").replace(".", ",").replace("X", ".") for k, v in tot.items() if v]
            self._log(f"  {y} - " + " | ".join(parts))
        if res.unmatched_fob:
            self._log(f"  Valores sem município identificado (UF não declarada/exterior): {res.unmatched_fob}")
        if not res.records:
            QMessageBox.information(self, "GeoComex", "Nenhum registro encontrado para os filtros escolhidos.")
            return

        fld = params["field"]
        name = f"GeoComex_{params['uf']}_{fld}_{period}"
        if res.filter_label:
            name += f"_SH{res.query.sh_prefixes[0]}"
        layer = GeoComexLayerBuilder.build_layer(res, name, geojson_path=payload["geojson"])
        project = QgsProject.instance()

        pt_layer = None
        if params["kind"] == "balance":
            GeoComexLayerBuilder.apply_balance(layer, fld)
            project.addMapLayer(layer)
        elif params["kind"] == "category":
            GeoComexLayerBuilder.apply_categorized(layer, fld)
            project.addMapLayer(layer)
        elif params["symb"] == "circles":
            GeoComexLayerBuilder.apply_base_polygon(layer)
            pt_layer = GeoComexLayerBuilder.build_centroid_points(layer, fld, f"{name}_Circulos")
            circle_pal = {"purple": "blue"}.get(params["palette"], params["palette"])
            GeoComexLayerBuilder.apply_proportional_circles(pt_layer, fld, circle_pal)
            project.addMapLayer(layer)
            project.addMapLayer(pt_layer)
        else:
            GeoComexLayerBuilder.apply_graduated(layer, fld, params["palette"])
            project.addMapLayer(layer)

        if params["csv"]:
            self._write_csv(params["csv"], res)
            self._log(f"Tabela CSV salva em: {params['csv']}")

        try:
            if self.iface and self.iface.mapCanvas():
                self.iface.mapCanvas().setExtent(layer.extent().scaled(1.08))
                self.iface.mapCanvas().refresh()
        except (AttributeError, RuntimeError) as exc:
            self._log(f"Aviso ao ajustar visualização: {exc}")

        self.progress.setValue(100)
        msg = f"Camada '{name}' criada: {len(res.records)} municípios com comércio exterior."
        if res.filter_label:
            msg += f"\nProduto: {res.filter_label}"
        if params["pais_nome"]:
            msg += f"\nPaís parceiro: {params['pais_nome']}"
        if pt_layer is not None:
            msg += f"\nCírculos proporcionais: '{pt_layer.name()}'"
        self._log(msg)
        QMessageBox.information(self, "GeoComex", msg)

    @staticmethod
    def _write_csv(path: str, res) -> None:
        names = [n for n, _ in res.field_specs]
        with open(path, "w", newline="", encoding="utf-8-sig") as f:
            w = csv.writer(f, delimiter=";")
            w.writerow(names)
            for r in sorted(res.records, key=lambda r: -float(r.get("CORRENTE") or 0)):
                w.writerow([str(r.get(n, "")).replace(".", ",") if isinstance(r.get(n), float) else r.get(n, "") for n in names])
