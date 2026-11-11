# -*- coding: utf-8 -*-
"""
Janela principal do GeoComex - Espacializador de Comércio Exterior (Comex Stat / MDIC).
"""

import csv
import logging
import os
from typing import Any, Callable, Dict, List, Optional, Set, Tuple

from qgis.core import QgsProject
from qgis.PyQt.QtCore import Qt, QUrl
from qgis.PyQt.QtGui import QColor, QDesktopServices, QIcon, QPainter, QPixmap
from qgis.PyQt.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QCompleter,
    QDialog,
    QFileDialog,
    QFormLayout,
    QFrame,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSpinBox,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from ..core.analytics_engine import (
    AnalyticsEngine,
    REPORT_CATEGORIES,
    StyledTableSpec,
    UF_NAMES,
    fmt_float_br,
    fmt_fob_br,
    fmt_int_br,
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

PALETTES_INFO = [
    ("Azul clássico (Blues)", "blue", ["#eff6ff", "#bfdbfe", "#60a5fa", "#2563eb", "#1e3a8a"]),
    ("Verde agro e florestal (Greens)", "green", ["#edf8e9", "#bae4b3", "#74c476", "#31a354", "#006d2c"]),
    ("Âmbar / Laranja comercial (Oranges)", "amber", ["#fffbeb", "#fde68a", "#f59e0b", "#d97706", "#92400e"]),
    ("Vermelho / Rubi destaque (Reds)", "ruby", ["#fee5d9", "#fcae91", "#fb6a4a", "#de2d26", "#a50f15"]),
    ("Roxo / Violeta tecnológico (Purples)", "purple", ["#f5f3ff", "#ddd6fe", "#a78bfa", "#7c3aed", "#4c1d95"]),
    ("Ciano / Turquesa moderno (Teal)", "teal", ["#e0f2fe", "#7dd3fc", "#0284c7", "#0369a1", "#082f49"]),
    ("Coral / Magma vibrante (YlOrRd)", "coral", ["#ffffb2", "#fecc5c", "#fd8d3c", "#f03b20", "#bd0026"]),
    ("Cinza neutro (Greys / P&B)", "gray", ["#f8fafc", "#cbd5e1", "#94a3b8", "#475569", "#0f172a"]),
]


def _palette_swatch_icon(colors: List[str], width: int = 48, height: int = 16) -> QIcon:
    """Gera um ícone retangular com as 5 faixas de cores da paleta."""
    pix = QPixmap(width, height)
    pix.fill(QColor(0, 0, 0, 0))
    p = QPainter(pix)
    step = width / len(colors)
    for i, c in enumerate(colors):
        p.fillRect(int(i * step), 0, int(step) + 1, height, QColor(c))
    p.setPen(QColor("#94a3b8"))
    p.drawRect(0, 0, width - 1, height - 1)
    p.end()
    return QIcon(pix)


def _enum(owner: Any, scope: str, name: str) -> Any:
    """Acessa enums de forma compatível com Qt5 (plano) e Qt6 (escopado)."""
    scoped = getattr(owner, scope, None)
    if scoped is not None and hasattr(scoped, name):
        return getattr(scoped, name)
    return getattr(owner, name)


def _friendly_sh2(code: str, name: str) -> str:
    """Encurta amigavelmente a descrição de capítulos longos para o combobox."""
    parts = [p.strip() for p in name.split(";")]
    lead = parts[0]
    if len(lead) > 65:
        lead = lead[:62].rsplit(" ", 1)[0] + "..."
    elif len(parts) > 1 and len(lead) < 35:
        extra = parts[1]
        combo = f"{lead}; {extra}"
        lead = combo if len(combo) <= 65 else combo[:62].rsplit(" ", 1)[0] + "..."
    return f"{code} - {lead}"


def make_compact_button(text: str, primary: bool = False) -> QPushButton:
    """Cria botão compacto com estilo padronizado."""
    btn = QPushButton(text)
    if hasattr(QSizePolicy, "Policy"):
        btn.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
    else:
        btn.setSizePolicy(QSizePolicy.Maximum, QSizePolicy.Fixed)
    if primary:
        btn.setMinimumHeight(30)
        btn.setStyleSheet(
            "QPushButton { background-color: #0f2c59; color: #ffffff; font-weight: bold; "
            "padding: 5px 14px; border-radius: 4px; }"
            "QPushButton:hover { background-color: #1e3a8a; }"
            "QPushButton:disabled { background-color: #94a3b8; }"
        )
    else:
        btn.setMinimumHeight(26)
        btn.setStyleSheet("padding: 3px 10px;")
    return btn


class GeoComexDialog(QDialog):
    def __init__(self, iface, parent=None):
        super().__init__(parent or (iface.mainWindow() if iface else None))
        self.iface = iface
        self.client = ComexStatClient()
        self.analytics_engine = AnalyticsEngine(self.client)
        self._job: Optional[BackgroundJob] = None
        self._all_prods: Dict[str, Dict[str, str]] = {"sh4": {}, "sh2": {}, "sec": {}}
        self._selected_sh4: Set[str] = set()
        self._updating_prods_list: bool = False

        # Variáveis da Aba de Relatórios e Gráficos
        self._rep_year_checkboxes: Dict[str, QCheckBox] = {}
        self._report_meta_by_key: Dict[str, Dict[str, Any]] = {}
        self._subtab_lists: List[QListWidget] = []
        self._preview_items: List[Tuple[str, str]] = []
        self._last_report_export: Optional[Dict[str, Any]] = None
        self._rep_sync_sh_prefixes: Optional[List[str]] = None
        self._rep_sync_fat_agreg: Optional[str] = None
        self.setWindowTitle("GeoComex - Espacializador de Comércio Exterior (Comex Stat / MDIC)")
        self.resize(800, 740)
        self._build_ui()
        self._load_catalogs()

    # ------------------------------------------------------------------ UI
    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(10, 10, 10, 10)
        root.setSpacing(6)

        self.tabs = QTabWidget()
        root.addWidget(self.tabs, 1)

        # ==============================================================
        # ABA 1: Dados e Filtros
        # ==============================================================
        tab_dados = QWidget()
        v_dados = QVBoxLayout(tab_dados)
        v_dados.setContentsMargins(8, 8, 8, 8)
        v_dados.setSpacing(6)

        # 1. Recorte territorial, temporal e parceiro (Compacto em Grid)
        grp_rec = QGroupBox("1. Recorte territorial, temporal e parceiro")
        grid_rec = QGridLayout(grp_rec)
        grid_rec.setContentsMargins(10, 8, 10, 8)
        grid_rec.setHorizontalSpacing(10)
        grid_rec.setVerticalSpacing(6)

        grid_rec.addWidget(QLabel("UF:"), 0, 0)
        self.cmb_uf = QComboBox()
        self.cmb_uf.addItem("Brasil (todas as UFs)", "")
        for uf in UFS:
            self.cmb_uf.addItem(uf, uf)
        self.cmb_uf.setCurrentIndex(UFS.index("SC") + 1)
        grid_rec.addWidget(self.cmb_uf, 0, 1)

        grid_rec.addWidget(QLabel("Ano(s):"), 0, 2)
        self.lst_years = QListWidget()
        self.lst_years.setSelectionMode(_enum(QAbstractItemView, "SelectionMode", "ExtendedSelection"))
        self.lst_years.setMaximumHeight(65)
        for y in ComexStatClient.available_years():
            self.lst_years.addItem(str(y))
        if self.lst_years.count() > 1:
            self.lst_years.item(1).setSelected(True)
        grid_rec.addWidget(self.lst_years, 0, 3, 2, 1)

        grid_rec.addWidget(QLabel("Meses:"), 1, 0)
        h_m = QHBoxLayout()
        self.sp_m0 = QSpinBox()
        self.sp_m1 = QSpinBox()
        for sp, val in ((self.sp_m0, 1), (self.sp_m1, 12)):
            sp.setRange(1, 12)
            sp.setValue(val)
        h_m.addWidget(self.sp_m0)
        h_m.addWidget(QLabel("a"))
        h_m.addWidget(self.sp_m1)
        h_m.addStretch(1)
        grid_rec.addLayout(h_m, 1, 1)

        grid_rec.addWidget(QLabel("País parceiro:"), 2, 0)
        self.cmb_pais = QComboBox()
        self.cmb_pais.setEditable(True)
        self.cmb_pais.addItem("Todos os países", "")
        grid_rec.addWidget(self.cmb_pais, 2, 1, 1, 3)

        v_dados.addWidget(grp_rec)

        # 2. Filtro de produtos e cadeias produtivas (Espaço Amplo com Cesta e Checkboxes)
        grp_prod = QGroupBox("2. Filtro de produtos e cadeias produtivas")
        v_prod = QVBoxLayout(grp_prod)
        v_prod.setContentsMargins(10, 8, 10, 8)
        v_prod.setSpacing(6)

        h_modo = QHBoxLayout()
        h_modo.addWidget(QLabel("Agrupamento de produto:"))
        self.cmb_filtro_modo = QComboBox()
        self.cmb_filtro_modo.addItem("Por Cadeia e Produtos (Sistema Harmonizado - SH)", "sh")
        self.cmb_filtro_modo.addItem("Por Fator Agregado (Básicos, Manufaturados - MDIC)", "fat_agreg")
        self.cmb_filtro_modo.currentIndexChanged.connect(self._on_filtro_modo_changed)
        h_modo.addWidget(self.cmb_filtro_modo, 1)
        v_prod.addLayout(h_modo)

        # Modo SH (Opção 1 com seleção múltipla e busca rápida)
        self.box_sh = QWidget()
        v_sh = QVBoxLayout(self.box_sh)
        v_sh.setContentsMargins(0, 2, 0, 2)
        v_sh.setSpacing(5)

        h_setor = QHBoxLayout()
        h_setor.addWidget(QLabel("Setor (SH2):"))
        self.cmb_setor = QComboBox()
        self.cmb_setor.addItem("Todos os setores (1.274 produtos)", "")
        self.cmb_setor.setMaxVisibleItems(10)
        self.cmb_setor.setSizeAdjustPolicy(_enum(QComboBox, "SizeAdjustPolicy", "AdjustToMinimumContentsLengthWithIcon"))
        view_setor = self.cmb_setor.view()
        if hasattr(view_setor, "setTextElideMode"):
            view_setor.setTextElideMode(_enum(Qt, "TextElideMode", "ElideRight"))
        self.cmb_setor.currentIndexChanged.connect(self._on_setor_changed)
        h_setor.addWidget(self.cmb_setor, 1)
        v_sh.addLayout(h_setor)

        h_busca = QHBoxLayout()
        h_busca.addWidget(QLabel("Busca rápida:"))
        self.txt_busca_prod = QLineEdit()
        self.txt_busca_prod.setPlaceholderText("Filtrar produtos abaixo por nome ou código (ex.: suíno, soja, 0203)...")
        self.txt_busca_prod.textChanged.connect(self._on_busca_prod_changed)
        h_busca.addWidget(self.txt_busca_prod, 1)
        v_sh.addLayout(h_busca)

        # Lista de produtos com checkboxes, word-wrap e altura confortável
        self.lst_prods = QListWidget()
        self.lst_prods.setWordWrap(True)
        self.lst_prods.setMinimumHeight(170)
        self.lst_prods.itemChanged.connect(self._on_prod_item_changed)
        v_sh.addWidget(self.lst_prods, 1)

        h_sh_btn = QHBoxLayout()
        self.btn_check_vis = QPushButton("Marcar visíveis")
        self.btn_check_vis.setToolTip("Marca todos os produtos visíveis na lista")
        self.btn_check_vis.clicked.connect(self._check_visible_prods)
        self.btn_uncheck_all = QPushButton("Desmarcar todos")
        self.btn_uncheck_all.setToolTip("Desmarca todos os produtos selecionados")
        self.btn_uncheck_all.clicked.connect(self._uncheck_all_prods)
        self.lbl_selected_prods = QLabel("Nenhum produto marcado (agrega todo o setor)")
        self.lbl_selected_prods.setStyleSheet("color: #475569; font-size: 11px;")
        h_sh_btn.addWidget(self.btn_check_vis)
        h_sh_btn.addWidget(self.btn_uncheck_all)
        h_sh_btn.addWidget(self.lbl_selected_prods, 1)
        v_sh.addLayout(h_sh_btn)
        v_prod.addWidget(self.box_sh, 1)

        # Modo Fator Agregado (Opção 4 extra)
        self.box_fat = QWidget()
        f_fat = QFormLayout(self.box_fat)
        f_fat.setContentsMargins(0, 4, 0, 4)
        self.cmb_fat_agreg = QComboBox()
        self.cmb_fat_agreg.addItem("Todos os produtos (sem restrição)", "")
        self.cmb_fat_agreg.addItem("Produtos Básicos (Commodities agropecuárias e minerais)", "01")
        self.cmb_fat_agreg.addItem("Produtos Semimanufaturados (Insumos industriais brutos)", "02")
        self.cmb_fat_agreg.addItem("Produtos Manufaturados (Indústria de transformação, veículos, máquinas)", "03")
        self.cmb_fat_agreg.addItem("Operações Especiais (Consumo de bordo, reexportação)", "04")
        f_fat.addRow("Fator Agregado:", self.cmb_fat_agreg)
        lbl_fat_info = QLabel("Classificação oficial do MDIC/SECEX sobre a intensidade e agregação de valor na pauta exportadora.")
        lbl_fat_info.setStyleSheet("color: #64748b; font-size: 10px; font-style: italic;")
        f_fat.addRow("", lbl_fat_info)
        self.box_fat.setVisible(False)
        v_prod.addWidget(self.box_fat)

        v_dados.addWidget(grp_prod, 1)
        self.tabs.addTab(tab_dados, "1. Dados e Filtros")

        # ==============================================================
        # ABA 2: Mapa e Simbologia
        # ==============================================================
        tab_map = QWidget()
        v_map = QVBoxLayout(tab_map)
        v_map.setContentsMargins(10, 10, 10, 10)
        v_map.setSpacing(10)

        grp_symb = QGroupBox("Configurações Cartográficas e Temáticas")
        f_symb = QFormLayout(grp_symb)
        f_symb.setContentsMargins(12, 12, 12, 12)
        f_symb.setVerticalSpacing(10)

        self.cmb_var = QComboBox()
        for label, fld, kind, pal in VARIABLES:
            self.cmb_var.addItem(label, (fld, kind, pal))
        f_symb.addRow("Variável mapeada:", self.cmb_var)

        self.cmb_symb = QComboBox()
        self.cmb_symb.addItem("Círculos proporcionais no centroide", "circles")
        self.cmb_symb.addItem("Mapa coroplético (quantis)", "choropleth")
        f_symb.addRow("Técnica de representação:", self.cmb_symb)

        self.cmb_palette = QComboBox()
        for label, code, colors in PALETTES_INFO:
            self.cmb_palette.addItem(_palette_swatch_icon(colors), label, code)
        f_symb.addRow("Paleta de cores:", self.cmb_palette)

        self.chk_csv = QCheckBox("Exportar também a tabela agregada em CSV")
        f_symb.addRow("", self.chk_csv)
        self.cmb_var.currentIndexChanged.connect(self._on_var_changed)

        v_map.addWidget(grp_symb)
        v_map.addStretch(1)

        self.tabs.addTab(tab_map, "2. Mapa e Simbologia")

        # ==============================================================
        # ABA 3: Relatórios, Tabelas e Gráficos
        # ==============================================================
        self._build_reports_tab()

        # ==============================================================
        # ABA 4: Log e Diagnóstico
        # ==============================================================
        tab_log = QWidget()
        v_log = QVBoxLayout(tab_log)
        v_log.setContentsMargins(8, 8, 8, 8)
        self.txt_log = QPlainTextEdit()
        self.txt_log.setReadOnly(True)
        v_log.addWidget(self.txt_log)
        self.tabs.addTab(tab_log, "4. Log e Diagnóstico")
        self.tabs.currentChanged.connect(self._on_main_tab_changed)

        # ==============================================================
        # RODAPÉ FIXO (Progresso e Ações)
        # ==============================================================
        self.progress = QProgressBar()
        self.progress.setRange(0, 100)
        root.addWidget(self.progress)

        h_footer = QHBoxLayout()
        src = QLabel("Fonte: MDIC/SECEX (Comex Stat) | Malha: IBGE")
        src.setStyleSheet("color: #64748b; font-size: 10px;")
        h_footer.addWidget(src)
        h_footer.addStretch(1)

        self.btn_cancel = QPushButton("Cancelar")
        self.btn_cancel.setEnabled(False)
        self.btn_cancel.clicked.connect(self._cancel)
        h_footer.addWidget(self.btn_cancel)

        self.btn_run = QPushButton("Consultar e gerar camada no QGIS")
        self.btn_run.setMinimumHeight(32)
        self.btn_run.setStyleSheet("font-weight: bold;")
        self.btn_run.clicked.connect(self._run)
        h_footer.addWidget(self.btn_run)

        root.addLayout(h_footer)

    def _build_reports_tab(self) -> None:
        """Constrói a Aba 3 com layout limpo e suporte a relatórios e gráficos."""
        rep_scroll = QScrollArea()
        rep_scroll.setWidgetResizable(True)
        rep_scroll.setFrameShape(_enum(QFrame, "Shape", "NoFrame"))

        rep_page = QWidget()
        rep_layout = QVBoxLayout(rep_page)
        rep_layout.setContentsMargins(6, 6, 6, 6)
        rep_layout.setSpacing(6)

        # -------------------------------------------------------------
        # 1. Recorte Territorial e Pauta Comercial
        # -------------------------------------------------------------
        grp_scope = QGroupBox("1. Recorte Territorial e Pauta Comercial")
        grid_scope = QGridLayout(grp_scope)
        grid_scope.setContentsMargins(8, 6, 8, 6)
        grid_scope.setHorizontalSpacing(8)
        grid_scope.setVerticalSpacing(4)

        grid_scope.addWidget(QLabel("UF:"), 0, 0)
        self.cmb_rep_uf = QComboBox()
        self.cmb_rep_uf.addItem("TODAS (Brasil)", "BR")
        for u in sorted(UFS):
            self.cmb_rep_uf.addItem(u, u)
        self.cmb_rep_uf.setCurrentText("SC")
        grid_scope.addWidget(self.cmb_rep_uf, 0, 1)

        btn_sync = make_compact_button("Copiar da Aba 1")
        btn_sync.setToolTip("Importa a UF, Anos e filtros de produtos/setor configurados na Aba 1")
        btn_sync.clicked.connect(self._sync_from_tab1)
        grid_scope.addWidget(btn_sync, 0, 2)

        grid_scope.addWidget(QLabel("Filtro Ativo:"), 0, 3)
        self.lbl_rep_filtro_resumo = QLabel("Pauta Completa (Sem filtro específico)")
        self.lbl_rep_filtro_resumo.setStyleSheet("font-weight: bold; color: #1e3a8a;")
        grid_scope.addWidget(self.lbl_rep_filtro_resumo, 0, 4)
        grid_scope.setColumnStretch(4, 1)

        rep_layout.addWidget(grp_scope)

        # -------------------------------------------------------------
        # 2. Seleção de Anos para a Análise
        # -------------------------------------------------------------
        grp_years = QGroupBox("2. Seleção de Anos")
        vbox_years = QVBoxLayout(grp_years)
        vbox_years.setContentsMargins(8, 5, 8, 5)
        vbox_years.setSpacing(4)

        grid_y = QGridLayout()
        grid_y.setContentsMargins(0, 0, 0, 0)
        grid_y.setHorizontalSpacing(8)
        grid_y.setVerticalSpacing(2)

        rep_years = [str(y) for y in sorted(ComexStatClient.available_years()) if y >= 2005]
        for idx, yr in enumerate(rep_years):
            chk = QCheckBox(yr)
            chk.setChecked(yr == "2025")
            chk.toggled.connect(self._on_rep_year_selection_changed)
            self._rep_year_checkboxes[yr] = chk
            grid_y.addWidget(chk, idx // 8, idx % 8)
        vbox_years.addLayout(grid_y)

        row_y_btns = QHBoxLayout()
        row_y_btns.setSpacing(6)
        self.lbl_years_summary = QLabel("1 ano marcado: 2025")
        self.lbl_years_summary.setStyleSheet("color: #334155; font-size: 11px;")
        row_y_btns.addWidget(self.lbl_years_summary, stretch=1)

        btn_y_clear = make_compact_button("Limpar")
        btn_y_clear.clicked.connect(lambda: self._set_rep_checked_years([]))
        btn_y_2025 = make_compact_button("Apenas 2025")
        btn_y_2025.clicked.connect(lambda: self._set_rep_checked_years(["2025"]))
        btn_y_2026 = make_compact_button("Ano 2026 (Atual)")
        btn_y_2026.clicked.connect(lambda: self._set_rep_checked_years(["2026"]))
        btn_y_3 = make_compact_button("Últimos 3 Anos (2023-2025)")
        btn_y_3.clicked.connect(lambda: self._set_rep_checked_years(["2023", "2024", "2025"]))
        btn_y_5 = make_compact_button("Últimos 5 Anos (2021-2025)")
        btn_y_5.clicked.connect(lambda: self._set_rep_checked_years(["2021", "2022", "2023", "2024", "2025"]))

        row_y_btns.addWidget(btn_y_clear)
        row_y_btns.addWidget(btn_y_2025)
        row_y_btns.addWidget(btn_y_2026)
        row_y_btns.addWidget(btn_y_3)
        row_y_btns.addWidget(btn_y_5)
        vbox_years.addLayout(row_y_btns)

        rep_layout.addWidget(grp_years)

        # -------------------------------------------------------------
        # 3. Escolha da Categoria e Relatório / Gráfico Específico
        # -------------------------------------------------------------
        grp_specific = QGroupBox("3. Escolha da Categoria e do Relatório / Gráfico")
        vbox_spec = QVBoxLayout(grp_specific)
        vbox_spec.setContentsMargins(8, 6, 8, 6)
        vbox_spec.setSpacing(6)

        self.subtabs_reports = QTabWidget()
        sel_mode = _enum(QAbstractItemView, "SelectionMode", "SingleSelection")

        for cat_title, items in REPORT_CATEGORIES:
            tab_w = QWidget()
            tab_l = QVBoxLayout(tab_w)
            tab_l.setContentsMargins(4, 4, 4, 4)
            lst = QListWidget()
            lst.setSelectionMode(sel_mode)
            lst.setMinimumHeight(96)
            lst.setMaximumHeight(118)
            for r_key, r_label, r_meta in items:
                self._report_meta_by_key[r_key] = r_meta
                lw_item = QListWidgetItem(r_label)
                lw_item.setData(_enum(Qt, "ItemDataRole", "UserRole"), r_key)
                lst.addItem(lw_item)
            lst.setCurrentRow(0)
            self._subtab_lists.append(lst)
            tab_l.addWidget(lst)
            self.subtabs_reports.addTab(tab_w, cat_title)

        vbox_spec.addWidget(self.subtabs_reports)

        # Opções contextuais
        self.wid_ctx_opts = QWidget()
        grid_opts = QGridLayout(self.wid_ctx_opts)
        grid_opts.setContentsMargins(2, 0, 2, 0)
        grid_opts.setHorizontalSpacing(8)
        grid_opts.setVerticalSpacing(4)

        self.lbl_opt_out = QLabel("Formato de Saída:")
        self.cmb_opt_out = QComboBox()
        self.cmb_opt_out.addItem("Apenas Gráfico (PNG)", "chart")
        self.cmb_opt_out.addItem("Apenas Tabela (PNG + CSV)", "table")
        self.cmb_opt_out.addItem("Gráfico e Tabela (PNG + CSV)", "both")
        grid_opts.addWidget(self.lbl_opt_out, 0, 0)
        grid_opts.addWidget(self.cmb_opt_out, 0, 1)

        self.lbl_opt_topn = QLabel("Tamanho do Ranking:")
        self.cmb_opt_topn = QComboBox()
        self.cmb_opt_topn.addItem("Top 5 Itens", 5)
        self.cmb_opt_topn.addItem("Top 10 Itens", 10)
        self.cmb_opt_topn.addItem("Top 15 Itens", 15)
        self.cmb_opt_topn.addItem("Top 20 Itens", 20)
        self.cmb_opt_topn.addItem("Top 30 Itens", 30)
        self.cmb_opt_topn.setCurrentIndex(1)
        grid_opts.addWidget(self.lbl_opt_topn, 0, 2)
        grid_opts.addWidget(self.cmb_opt_topn, 0, 3)

        self.lbl_opt_style = QLabel("Exibição do Gráfico:")
        self.cmb_opt_style = QComboBox()
        self.cmb_opt_style.addItem("Barras (Valores Absolutos)", "bars")
        self.cmb_opt_style.addItem("Rosca / Proporção (%)", "donut")
        grid_opts.addWidget(self.lbl_opt_style, 1, 0)
        grid_opts.addWidget(self.cmb_opt_style, 1, 1)

        self.lbl_opt_rank_style = QLabel("Gráfico do Ranking:")
        self.cmb_opt_rank_style = QComboBox()
        self.cmb_opt_rank_style.addItem("Barras Horizontais (Valores e %)", "bars")
        self.cmb_opt_rank_style.addItem("Linhas de Evolução Temporal", "lines")
        grid_opts.addWidget(self.lbl_opt_rank_style, 1, 2)
        grid_opts.addWidget(self.cmb_opt_rank_style, 1, 3)

        grid_opts.setColumnStretch(1, 1)
        grid_opts.setColumnStretch(3, 1)
        vbox_spec.addWidget(self.wid_ctx_opts)

        # Controles para personalização do Nome / Título do Gráfico e Subtítulo
        row_title = QHBoxLayout()
        row_title.setSpacing(6)
        row_title.addWidget(QLabel("Título do Gráfico:"))
        self.txt_custom_title = QLineEdit()
        self.txt_custom_title.setPlaceholderText("Título que aparecerá no topo do gráfico e tabela...")
        row_title.addWidget(self.txt_custom_title, stretch=3)

        row_title.addWidget(QLabel("Subtítulo:"))
        self.txt_custom_subtitle = QLineEdit()
        self.txt_custom_subtitle.setPlaceholderText("Subtítulo descritivo (opcional)...")
        row_title.addWidget(self.txt_custom_subtitle, stretch=2)

        btn_reset_title = make_compact_button("Título Padrão")
        btn_reset_title.setToolTip("Restaura a sugestão de título e subtítulo padrão para o indicador selecionado")
        btn_reset_title.clicked.connect(self._reset_to_default_title)
        row_title.addWidget(btn_reset_title)

        vbox_spec.addLayout(row_title)
        rep_layout.addWidget(grp_specific)

        # -------------------------------------------------------------
        # 4. Bloco de Exportação e Ação
        # -------------------------------------------------------------
        grp_export = QGroupBox("4. Exportação")
        vbox_exp = QVBoxLayout(grp_export)
        vbox_exp.setContentsMargins(8, 6, 8, 6)
        vbox_exp.setSpacing(5)

        row_dir = QHBoxLayout()
        row_dir.setSpacing(6)
        default_rep_dir = os.path.join(os.path.expanduser("~"), "GeoComex_Relatorios")
        row_dir.addWidget(QLabel("Pasta:"))
        self.txt_rep_out_dir = QLineEdit(default_rep_dir)
        btn_rep_dir = make_compact_button("Procurar...")
        btn_rep_dir.clicked.connect(self._choose_rep_out_dir)
        btn_open_dir = make_compact_button("Abrir Pasta")
        btn_open_dir.clicked.connect(self._open_rep_out_dir)
        row_dir.addWidget(self.txt_rep_out_dir, stretch=1)
        row_dir.addWidget(btn_rep_dir)
        row_dir.addWidget(btn_open_dir)
        vbox_exp.addLayout(row_dir)

        row_act = QHBoxLayout()
        row_act.setSpacing(8)
        self.chk_export_html = QCheckBox("Salvar também em página HTML")
        self.chk_export_html.setChecked(False)
        row_act.addWidget(self.chk_export_html)

        self.btn_open_html = make_compact_button("Abrir HTML")
        self.btn_open_html.setEnabled(False)
        self.btn_open_html.clicked.connect(self._open_last_html_report)
        row_act.addWidget(self.btn_open_html)

        row_act.addStretch(1)

        self.btn_generate_reports = make_compact_button("Gerar Item Selecionado", primary=True)
        self.btn_generate_reports.clicked.connect(self._on_generate_reports_clicked)
        row_act.addWidget(self.btn_generate_reports)
        vbox_exp.addLayout(row_act)

        rep_layout.addWidget(grp_export)

        # -------------------------------------------------------------
        # 5. Painel de Pré-visualização Integrada
        # -------------------------------------------------------------
        grp_prev = QGroupBox("5. Pré-visualização do Resultado")
        grp_prev.setMinimumHeight(450)
        vbox_prev = QVBoxLayout(grp_prev)
        vbox_prev.setContentsMargins(8, 8, 8, 8)
        vbox_prev.setSpacing(6)

        self.wid_prev_selector = QWidget()
        row_sel_prev = QHBoxLayout(self.wid_prev_selector)
        row_sel_prev.setContentsMargins(0, 0, 0, 0)
        row_sel_prev.setSpacing(8)
        row_sel_prev.addWidget(QLabel("Item gerado:"))
        self.cmb_preview_item = QComboBox()
        self.cmb_preview_item.currentIndexChanged.connect(self._on_preview_item_changed)
        row_sel_prev.addWidget(self.cmb_preview_item, stretch=1)

        self.btn_open_img_full = make_compact_button("Abrir em Tamanho Real (300 DPI)")
        self.btn_open_img_full.setToolTip("Abre o arquivo PNG em resolução total no visualizador padrão do sistema")
        self.btn_open_img_full.clicked.connect(self._open_current_preview_image)
        row_sel_prev.addWidget(self.btn_open_img_full)

        self.wid_prev_selector.setVisible(False)
        vbox_prev.addWidget(self.wid_prev_selector)

        self.lbl_image_preview = QLabel(
            "Selecione o indicador desejado acima e clique em 'Gerar Item Selecionado' para visualizar o gráfico ou tabela aqui em alta resolução."
        )
        self.lbl_image_preview.setWordWrap(True)
        self.lbl_image_preview.setAlignment(_enum(Qt, "AlignmentFlag", "AlignCenter"))
        self.lbl_image_preview.setStyleSheet("background-color: #ffffff; border: 1px solid #cbd5e1; padding: 10px; color: #475569;")
        self.lbl_image_preview.setMinimumHeight(380)

        prev_img_scroll = QScrollArea()
        prev_img_scroll.setWidgetResizable(True)
        prev_img_scroll.setMinimumHeight(400)
        prev_img_scroll.setWidget(self.lbl_image_preview)
        self._prev_img_scroll = prev_img_scroll
        vbox_prev.addWidget(prev_img_scroll, stretch=1)

        rep_layout.addWidget(grp_prev, stretch=1)

        rep_scroll.setWidget(rep_page)
        self.tabs.addTab(rep_scroll, "3. Relatórios, Tabelas e Gráficos")

    def _on_main_tab_changed(self, idx: int) -> None:
        if hasattr(self, "btn_run"):
            self.btn_run.setVisible(idx in (0, 1))

    def _get_rep_selected_years(self) -> List[str]:
        return [yr for yr, chk in self._rep_year_checkboxes.items() if chk.isChecked()]

    def _set_rep_checked_years(self, target_years: List[str]) -> None:
        tset = set(target_years)
        for yr, chk in self._rep_year_checkboxes.items():
            chk.blockSignals(True)
            chk.setChecked(yr in tset)
            chk.blockSignals(False)
        self._on_rep_year_selection_changed()

    def _on_rep_year_selection_changed(self) -> None:
        sel = self._get_rep_selected_years()
        if not sel:
            self.lbl_years_summary.setText("Nenhum ano marcado")
        elif len(sel) <= 4:
            self.lbl_years_summary.setText(f"{len(sel)} ano(s): {', '.join(sel)}")
        else:
            self.lbl_years_summary.setText(f"{len(sel)} anos ({sel[0]} a {sel[-1]})")

    def _current_report_key(self) -> Optional[str]:
        tab_idx = self.subtabs_reports.currentIndex() if hasattr(self, "subtabs_reports") else 0
        if 0 <= tab_idx < len(self._subtab_lists):
            item = self._subtab_lists[tab_idx].currentItem()
            if item is not None:
                return item.data(_enum(Qt, "ItemDataRole", "UserRole"))
        return None

    def _get_default_title_and_sub(self, r_key: str) -> Tuple[str, str]:
        """Gera título e subtítulo padrão contextual para o indicador selecionado."""
        uf = self.cmb_rep_uf.currentData() or "SC"
        uf_name = UF_NAMES.get(uf, uf)
        sel_y = self._get_rep_selected_years()
        period_str = sel_y[0] if len(sel_y) == 1 else (f"{sel_y[0]} a {sel_y[-1]}" if sel_y else "2025")
        top_n = int(self.cmb_opt_topn.currentData() or 10)

        defaults = {
            "balanca_evolucao": (f"Balança Comercial — {uf_name} ({period_str})", "Exportações (FOB), Importações (FOB) e Saldo Comercial (US$ Mi)"),
            "balanca_saldo_divergente": (f"Saldo Comercial Anual — {uf_name} ({period_str})", "Valores em US$ Milhões (Superávit em Verde, Déficit em Vermelho)"),
            "balanca_corrente": (f"Corrente de Comércio Internacional — {uf_name}", f"Evolução em US$ Milhões (FOB) e Taxa de Crescimento ({period_str})"),
            "balanca_volume_fisico": (f"Movimentação Física — {uf_name} ({period_str})", "Peso Líquido em Toneladas Métricas (t)"),
            "rank_exp_mun": (f"Top {top_n} Municípios Exportadores — {uf_name} ({period_str})", "Valores em US$ Milhões (FOB) e Participação Estadual (%)"),
            "rank_imp_mun": (f"Top {top_n} Municípios Importadores — {uf_name} ({period_str})", "Valores em US$ Milhões (FOB) e Participação Estadual (%)"),
            "rank_saldo_mun": (f"Maiores Saldos Municipais — {uf_name} ({period_str})", "Superávits (+) e Déficits (-) em US$ Milhões"),
            "rank_corrente_mun": (f"Top {top_n} Municípios por Corrente Comercial — {uf_name}", f"Volume Transacionado (EXP + IMP) em US$ Mi ({period_str})"),
            "rank_volume_mun": (f"Top {top_n} Municípios por Volume Físico — {uf_name}", f"Toneladas Métricas Exportadas (t) ({period_str})"),
            "pauta_top_sh4_exp": (f"Top {top_n} Produtos Exportados — {uf_name} ({period_str})", "Valores em US$ Milhões (FOB) e Participação na Pauta (%)"),
            "pauta_top_sh4_imp": (f"Top {top_n} Produtos Importados — {uf_name} ({period_str})", "Valores em US$ Milhões (FOB) e Participação (%)"),
            "pauta_setores_sh2": (f"Principais Capítulos Setoriais (SH2) — {uf_name}", f"Exportações por Setor em US$ Milhões (FOB) ({period_str})"),
            "fator_agregado_exp": (f"Perfil da Pauta por Fator Agregado — {uf_name}", f"Básicos, Semimanufaturados e Manufaturados (US$ Mi) ({period_str})"),
            "mercados_top_dest_exp": (f"Top {top_n} Mercados de Destino — {uf_name} ({period_str})", "Valores em US$ Milhões (FOB) e Participação (%)"),
            "mercados_top_orig_imp": (f"Top {top_n} Mercados de Origem — {uf_name} ({period_str})", f"Importações em US$ Milhões (FOB) ({period_str})"),
            "mercados_balanca_parceiros": (f"Balança Bilateral com Parceiros — {uf_name} ({period_str})", "Exportações vs. Importações por Parceiro Comercial (US$ Mi)"),
        }
        return defaults.get(r_key, (f"Relatório de Comércio Exterior — {uf_name} ({period_str})", "Fonte: Comex Stat / MDIC — GeoComex QGIS"))

    def _reset_to_default_title(self) -> None:
        r_key = self._current_report_key()
        if r_key and hasattr(self, "txt_custom_title"):
            d_title, d_sub = self._get_default_title_and_sub(r_key)
            self.txt_custom_title.setText(d_title)
            self.txt_custom_subtitle.setText(d_sub)

    def _open_current_preview_image(self) -> None:
        img_path = self.cmb_preview_item.currentData() if hasattr(self, "cmb_preview_item") else None
        if img_path and os.path.exists(img_path):
            QDesktopServices.openUrl(QUrl.fromLocalFile(img_path))
        else:
            QMessageBox.information(self, "Visualização", "Nenhuma imagem foi gerada ainda. Clique em 'Gerar Item Selecionado'.")

    def _update_contextual_options(self, *args: Any) -> None:
        if not hasattr(self, "cmb_opt_out"):
            return
        r_key = self._current_report_key()
        meta = self._report_meta_by_key.get(r_key or "", {})

        has_topn = bool(meta.get("has_topn"))
        self.lbl_opt_topn.setVisible(has_topn)
        self.cmb_opt_topn.setVisible(has_topn)

        has_style = bool(meta.get("has_chart_style"))
        self.lbl_opt_style.setVisible(has_style)
        self.cmb_opt_style.setVisible(has_style)

        has_rank_style = bool(meta.get("has_rank_style"))
        self.lbl_opt_rank_style.setVisible(has_rank_style)
        self.cmb_opt_rank_style.setVisible(has_rank_style)

        if hasattr(self, "txt_custom_title") and not self.txt_custom_title.text().strip():
            self._reset_to_default_title()

    def _sync_from_tab1(self) -> None:
        """Sincroniza a UF, anos e filtros selecionados na Aba 1 para a Aba 3."""
        uf_tab1 = self.cmb_uf.currentText().strip()
        idx_uf = self.cmb_rep_uf.findData(uf_tab1)
        if idx_uf >= 0:
            self.cmb_rep_uf.setCurrentIndex(idx_uf)

        sel_years = [item.text() for item in self.lst_years.selectedItems()]
        if sel_years:
            self._set_rep_checked_years(sel_years)

        modo = self.cmb_filtro_modo.currentData()
        if modo == "fat_agreg":
            fat_code = self.cmb_fat_agreg.currentData()
            fat_name = self.cmb_fat_agreg.currentText()
            self._rep_sync_sh_prefixes = None
            self._rep_sync_fat_agreg = fat_code
            self.lbl_rep_filtro_resumo.setText(f"Fator Agregado: {fat_name}")
        else:
            self._rep_sync_fat_agreg = None
            if self._selected_sh4:
                self._rep_sync_sh_prefixes = sorted(self._selected_sh4)
                self.lbl_rep_filtro_resumo.setText(f"{len(self._selected_sh4)} produto(s) SH4 selecionado(s)")
            else:
                setor_code = self.cmb_setor.currentData()
                if setor_code:
                    self._rep_sync_sh_prefixes = [setor_code]
                    self.lbl_rep_filtro_resumo.setText(f"Setor SH2: {self.cmb_setor.currentText()}")
                else:
                    self._rep_sync_sh_prefixes = None
                    self.lbl_rep_filtro_resumo.setText("Pauta Completa (Sem filtro específico)")

        QMessageBox.information(
            self,
            "Sincronização",
            f"Filtros copiados da Aba 1:\n"
            f"• UF: {uf_tab1}\n"
            f"• Anos: {', '.join(sel_years) if sel_years else '2025'}\n"
            f"• Pauta: {self.lbl_rep_filtro_resumo.text()}",
        )

    def _choose_rep_out_dir(self) -> None:
        chosen = QFileDialog.getExistingDirectory(self, "Escolha a pasta para salvar os relatórios", self.txt_rep_out_dir.text())
        if chosen:
            self.txt_rep_out_dir.setText(chosen)

    def _open_rep_out_dir(self) -> None:
        out_dir = self.txt_rep_out_dir.text().strip()
        if out_dir and os.path.exists(out_dir):
            QDesktopServices.openUrl(QUrl.fromLocalFile(out_dir))
        else:
            QMessageBox.information(self, "Pasta de Saída", "A pasta ainda não foi criada. Gere um relatório primeiro.")

    def _open_last_html_report(self) -> None:
        if hasattr(self, "_last_report_export") and self._last_report_export and self._last_report_export.get("html_path"):
            hp = self._last_report_export["html_path"]
            if os.path.exists(hp):
                QDesktopServices.openUrl(QUrl.fromLocalFile(hp))

    def _on_generate_reports_clicked(self) -> None:
        r_key = self._current_report_key()
        if not r_key:
            QMessageBox.information(self, "Selecionar Item", "Selecione um relatório ou gráfico na lista.")
            return

        sel_years = self._get_rep_selected_years()
        if not sel_years:
            QMessageBox.warning(self, "Selecionar Anos", "Marque pelo menos um ano na seção '2. Seleção de Anos'.")
            return

        uf = self.cmb_rep_uf.currentData() or "SC"
        top_n = int(self.cmb_opt_topn.currentData() or 10)
        chart_style = str(self.cmb_opt_style.currentData() or "bars")
        rank_chart_style = str(self.cmb_opt_rank_style.currentData() or "bars")
        out_mode = self.cmb_opt_out.currentData() or "chart"
        include_charts = out_mode in ("chart", "both")
        include_tables = out_mode in ("table", "both")
        include_html = self.chk_export_html.isChecked()
        out_dir = self.txt_rep_out_dir.text().strip() or os.path.join(os.path.expanduser("~"), "GeoComex_Relatorios")

        sh_prefixes = getattr(self, "_rep_sync_sh_prefixes", None)
        fat_agreg = getattr(self, "_rep_sync_fat_agreg", None)
        custom_title = self.txt_custom_title.text().strip() if hasattr(self, "txt_custom_title") and self.txt_custom_title.text().strip() else None
        custom_sub = self.txt_custom_subtitle.text().strip() if hasattr(self, "txt_custom_subtitle") and self.txt_custom_subtitle.text().strip() else None

        from ..core.report_renderer import export_full_report_bundle

        self._log(f"Iniciando geração do relatório '{r_key}' para {uf} ({', '.join(sel_years)})...")
        self.progress.setValue(5)

        engine = self.analytics_engine

        def work(report):
            bundle = engine.run_specific_report(
                report_key=r_key,
                uf=uf,
                years=sel_years,
                sh_prefixes=sh_prefixes,
                fat_agreg=fat_agreg,
                top_n=top_n,
                chart_style=chart_style,
                rank_chart_style=rank_chart_style,
                custom_title=custom_title,
                custom_subtitle=custom_sub,
                prog_cb=report,
            )
            report(85, "Renderizando arquivos (PNG, CSV, HTML)...")
            export_info = export_full_report_bundle(
                bundle=bundle,
                output_dir=out_dir,
                include_tables=include_tables,
                include_charts=include_charts,
                include_html=include_html,
            )
            return bundle, export_info

        def on_success(result):
            bundle, export_info = result
            self._last_report_export = export_info
            self.btn_open_html.setEnabled(bool(export_info.get("html_path")))

            self._preview_items = []
            self.cmb_preview_item.blockSignals(True)
            self.cmb_preview_item.clear()

            for title, p in export_info["chart_pngs"]:
                self._preview_items.append((f"Gráfico: {title}", p))
                self.cmb_preview_item.addItem(f"Gráfico: {title}", p)

            for title, p in export_info["table_pngs"]:
                self._preview_items.append((f"Tabela: {title}", p))
                self.cmb_preview_item.addItem(f"Tabela: {title}", p)

            self.cmb_preview_item.blockSignals(False)
            self.wid_prev_selector.setVisible(len(self._preview_items) > 1)

            if self._preview_items:
                self.cmb_preview_item.setCurrentIndex(0)
                self._on_preview_item_changed()

            self.progress.setValue(100)
            parts = []
            if export_info["chart_pngs"]:
                parts.append(f"{len(export_info['chart_pngs'])} gráfico(s) PNG")
            if export_info["table_pngs"]:
                parts.append(f"{len(export_info['table_pngs'])} tabela(s) PNG/CSV")
            if export_info.get("html_path"):
                parts.append("relatório HTML")

            msg_done = f"Geração concluída com sucesso:\n• {', '.join(parts)}\n\nSalvo em:\n{out_dir}"
            self._log(f"Concluído: {', '.join(parts)} salvo(s) em {out_dir}")
            QMessageBox.information(self, "GeoComex - Relatório Gerado", msg_done)

        self._start_job(work, on_success, f"Gerando {r_key} em segundo plano...")

    def _on_preview_item_changed(self) -> None:
        img_path = self.cmb_preview_item.currentData() if hasattr(self, "cmb_preview_item") else None
        if not img_path or not os.path.exists(img_path):
            return
        pix = QPixmap(img_path)
        if not pix.isNull():
            # Usa a largura visível do scroll viewport para exibir a imagem com proporção perfeita
            vp_w = self._prev_img_scroll.viewport().width() if hasattr(self, "_prev_img_scroll") else self.lbl_image_preview.width()
            target_w = max(660, min(vp_w - 24, 1100))
            scaled = pix.scaledToWidth(
                target_w,
                _enum(Qt, "TransformationMode", "SmoothTransformation"),
            )
            self.lbl_image_preview.setPixmap(scaled)

    def _on_var_changed(self) -> None:
        _fld, kind, pal = self.cmb_var.currentData()
        is_val = kind == "value"
        self.cmb_symb.setEnabled(is_val)
        self.cmb_palette.setEnabled(is_val)
        if pal:
            idx = self.cmb_palette.findData(pal)
            if idx >= 0:
                self.cmb_palette.setCurrentIndex(idx)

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
        if hasattr(self, "btn_generate_reports"):
            self.btn_generate_reports.setEnabled(not busy)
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
        self._all_prods = prods
        self.cmb_setor.clear()
        self.cmb_setor.addItem("Todos os setores (1.274 produtos)", "")
        for code, name in sorted(prods["sh2"].items()):
            label = _friendly_sh2(code, name)
            self.cmb_setor.addItem(label, code)
            idx = self.cmb_setor.count() - 1
            self.cmb_setor.setItemData(idx, f"Capítulo {code}: {name}", _enum(Qt, "ItemDataRole", "ToolTipRole"))

        for code, name in sorted(countries.items(), key=lambda kv: kv[1]):
            if code != "000":
                self.cmb_pais.addItem(name, code)
        comp = QCompleter(self.cmb_pais.model(), self.cmb_pais)
        comp.setCaseSensitivity(_enum(Qt, "CaseSensitivity", "CaseInsensitive"))
        comp.setFilterMode(_enum(Qt, "MatchFlag", "MatchContains"))
        comp.setCompletionMode(_enum(QCompleter, "CompletionMode", "PopupCompletion"))
        self.cmb_pais.setCompleter(comp)
        self.cmb_pais.setInsertPolicy(_enum(QComboBox, "InsertPolicy", "NoInsert"))

        self._refresh_prods_list()
        self._log(f"Catálogos prontos: {len(prods['sh4'])} produtos SH4, {len(prods['sh2'])} capítulos SH2, {len(countries)} países.")

    def _on_filtro_modo_changed(self) -> None:
        modo = self.cmb_filtro_modo.currentData()
        self.box_sh.setVisible(modo == "sh")
        self.box_fat.setVisible(modo == "fat_agreg")

    def _on_setor_changed(self) -> None:
        self._refresh_prods_list()

    def _on_busca_prod_changed(self, text: str) -> None:
        query = text.strip().lower()
        for i in range(self.lst_prods.count()):
            item = self.lst_prods.item(i)
            match = (not query) or (query in item.text().lower())
            item.setHidden(not match)

    def _on_prod_item_changed(self, item: QListWidgetItem) -> None:
        if self._updating_prods_list:
            return
        user_role = _enum(Qt, "ItemDataRole", "UserRole")
        code = item.data(user_role)
        if not code:
            return
        checked_state = _enum(Qt, "CheckState", "Checked")
        if item.checkState() == checked_state:
            self._selected_sh4.add(code)
        else:
            self._selected_sh4.discard(code)
        self._update_selected_label()

    def _check_visible_prods(self) -> None:
        self._updating_prods_list = True
        checked_state = _enum(Qt, "CheckState", "Checked")
        user_role = _enum(Qt, "ItemDataRole", "UserRole")
        for i in range(self.lst_prods.count()):
            item = self.lst_prods.item(i)
            if not item.isHidden():
                item.setCheckState(checked_state)
                code = item.data(user_role)
                if code:
                    self._selected_sh4.add(code)
        self._updating_prods_list = False
        self._update_selected_label()

    def _uncheck_all_prods(self) -> None:
        self._updating_prods_list = True
        unchecked_state = _enum(Qt, "CheckState", "Unchecked")
        for i in range(self.lst_prods.count()):
            self.lst_prods.item(i).setCheckState(unchecked_state)
        self._selected_sh4.clear()
        self._updating_prods_list = False
        self._update_selected_label()

    def _update_selected_label(self) -> None:
        n = len(self._selected_sh4)
        setor = self.cmb_setor.currentText().split(" - ")[0] if self.cmb_setor.currentData() else ""
        if n == 0:
            if setor:
                self.lbl_selected_prods.setText(f"Nenhum produto marcado (agrega todo o Cap. {setor})")
            else:
                self.lbl_selected_prods.setText("Nenhum produto marcado (agrega todos os produtos)")
        elif n == 1:
            code = next(iter(self._selected_sh4))
            name = self.client.product_name(code)
            self.lbl_selected_prods.setText(f"1 produto na cesta: {code} ({name[:28]}...)")
        else:
            self.lbl_selected_prods.setText(f"Cesta com {n} produtos selecionados")

    def _refresh_prods_list(self) -> None:
        self._updating_prods_list = True
        self.lst_prods.clear()
        setor_code = self.cmb_setor.currentData() or ""
        sh4_dict = self._all_prods.get("sh4", {})
        query = self.txt_busca_prod.text().strip().lower()

        check_flag = _enum(Qt, "ItemFlag", "ItemIsUserCheckable")
        enabled_flag = _enum(Qt, "ItemFlag", "ItemIsEnabled")
        selectable_flag = _enum(Qt, "ItemFlag", "ItemIsSelectable")
        checked_state = _enum(Qt, "CheckState", "Checked")
        unchecked_state = _enum(Qt, "CheckState", "Unchecked")
        user_role = _enum(Qt, "ItemDataRole", "UserRole")

        for code, name in sorted(sh4_dict.items()):
            if setor_code and not code.startswith(setor_code):
                continue
            label = f"{code} - {name}"
            item = QListWidgetItem(label, self.lst_prods)
            item.setData(user_role, code)
            item.setData(_enum(Qt, "ItemDataRole", "ToolTipRole"), f"SH4 {code}: {name}")
            item.setFlags(item.flags() | check_flag | enabled_flag | selectable_flag)
            is_checked = code in self._selected_sh4
            item.setCheckState(checked_state if is_checked else unchecked_state)
            if query and query not in label.lower():
                item.setHidden(True)

        self._updating_prods_list = False
        self._update_selected_label()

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
        pais = self._resolve_combo_code(self.cmb_pais)
        fld, kind, default_pal = self.cmb_var.currentData()
        pal = self.cmb_palette.currentData() if self.cmb_palette.isEnabled() else default_pal

        modo = self.cmb_filtro_modo.currentData()
        sh_prefixes = None
        fat_agreg = None
        if modo == "sh":
            if self._selected_sh4:
                sh_prefixes = sorted(self._selected_sh4)
            elif self.cmb_setor.currentData():
                sh_prefixes = [self.cmb_setor.currentData()]
        else:
            fat_agreg = self.cmb_fat_agreg.currentData() or None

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
            sh_prefixes=sh_prefixes, fat_agreg=fat_agreg,
            countries={pais} if pais else None,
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
        if res.query.sh_prefixes:
            if len(res.query.sh_prefixes) == 1:
                name += f"_SH{res.query.sh_prefixes[0]}"
            elif len(res.query.sh_prefixes) <= 3:
                name += f"_SH{'_'.join(res.query.sh_prefixes)}"
            else:
                name += f"_SH_{len(res.query.sh_prefixes)}prods"
        elif getattr(res.query, "fat_agreg", None):
            fat_tags = {"01": "Basicos", "02": "Semimanuf", "03": "Manuf", "04": "Especiais"}
            name += f"_FAT_{fat_tags.get(res.query.fat_agreg, res.query.fat_agreg)}"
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
            GeoComexLayerBuilder.apply_proportional_circles(pt_layer, fld, params["palette"])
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
