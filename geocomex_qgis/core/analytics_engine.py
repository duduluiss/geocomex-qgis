# -*- coding: utf-8 -*-
"""
Motor de Análise e Relatórios de Comércio Exterior do GeoComex (Comex Stat / MDIC).
Gera tabelas acadêmicas estruturadas e payloads gráficos de alta resolução para:
  1. Balança Comercial Temporal (EXP, IMP, SALDO, Corrente, Toneladas)
  2. Rankings Municipais (Exportadores, Importadores, Saldos Divergentes, Corrente)
  3. Pauta de Produtos (Top SH4, Capítulos SH2, Fator Agregado)
  4. Parceiros Comerciais (Mercados Destino / Origem, Balança Bilateral)
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional, Set, Tuple

from .comex_client import ComexQuery, ComexResult, ComexStatClient, ProgressFn, _noop
from .municipality_mapper import MunicipalityMapper


def fmt_int_br(val: float | int) -> str:
    """Formata inteiro no padrão brasileiro: 1.234.567."""
    v = int(round(float(val or 0)))
    return f"{v:,}".replace(",", ".")


def fmt_float_br(val: float, decimals: int = 1) -> str:
    """Formata decimal no padrão brasileiro: 128,9."""
    s = f"{float(val or 0.0):,.{decimals}f}"
    return s.replace(",", "X").replace(".", ",").replace("X", ".")


def fmt_fob_br(val: float, compact: bool = False) -> str:
    """Formata valores em US$ FOB, opcionalmente em milhões/bilhões abreviados."""
    v = float(val or 0.0)
    if compact:
        av = abs(v)
        sign = "-" if v < 0 else ""
        if av >= 1e9:
            return f"{sign}US$ {fmt_float_br(av / 1e9, 2)} bi"
        if av >= 1e6:
            return f"{sign}US$ {fmt_float_br(av / 1e6, 1)} mi"
        if av >= 1e3:
            return f"{sign}US$ {fmt_float_br(av / 1e3, 1)} mil"
        return f"{sign}US$ {fmt_float_br(av, 2)}"
    return f"US$ {fmt_float_br(v, 2)}"


def fmt_tons_br(kg_val: float) -> str:
    """Converte kg para toneladas métricas formatadas: 1.250,5 t."""
    tons = float(kg_val or 0.0) / 1000.0
    return f"{fmt_float_br(tons, 1)} t"


def calc_var_pct(v_old: float, v_new: float) -> Optional[float]:
    """Calcula a variação percentual entre v_old e v_new."""
    if v_old is None or abs(v_old) < 1e-9:
        if v_new and abs(v_new) > 1e-9:
            return None
        return 0.0
    return ((float(v_new) - float(v_old)) / float(v_old)) * 100.0


def fmt_var_pct_br(v_old: float, v_new: float) -> str:
    """Formata variação percentual com sinal (+82,4% ou -16,5%)."""
    pct = calc_var_pct(v_old, v_new)
    if pct is None:
        return "Novo"
    sign = "+" if pct > 0 else ""
    return f"{sign}{fmt_float_br(pct, 1)}%"


FAT_AGREG_NAMES = {
    "01": "Produtos Básicos",
    "02": "Produtos Semimanufaturados",
    "03": "Produtos Manufaturados",
    "04": "Operações Especiais e Outros",
    "NA": "Não Classificado",
}

UF_NAMES = {
    "AC": "Acre", "AL": "Alagoas", "AP": "Amapá", "AM": "Amazonas", "BA": "Bahia",
    "CE": "Ceará", "DF": "Distrito Federal", "ES": "Espírito Santo", "GO": "Goiás",
    "MA": "Maranhão", "MT": "Mato Grosso", "MS": "Mato Grosso do Sul", "MG": "Minas Gerais",
    "PA": "Pará", "PB": "Paraíba", "PR": "Paraná", "PE": "Pernambuco", "PI": "Piauí",
    "RJ": "Rio de Janeiro", "RN": "Rio Grande do Norte", "RS": "Rio Grande do Sul",
    "RO": "Rondônia", "RR": "Roraima", "SC": "Santa Catarina", "SP": "São Paulo",
    "SE": "Sergipe", "TO": "Tocantins", "BR": "Brasil (Todas as UFs)",
}


@dataclass
class StyledTableSpec:
    """Especificação estruturada de uma tabela analítica para exportação PNG, CSV e HTML."""
    table_id: str
    title: str
    subtitle: str
    headers: List[str]
    rows: List[List[str]]
    footer_row_indices: List[int] = field(default_factory=list)
    var_col_indices: List[int] = field(default_factory=list)
    theme: str = "navy"
    footnote: str = ""
    highlights: List[str] = field(default_factory=list)


@dataclass
class AnalyticsReportBundle:
    """Pacote de saída contendo tabelas e gráficos prontos para renderização."""
    uf: str
    uf_name: str
    years_asc: List[str]
    filter_label: str
    kpis: List[Dict[str, str]] = field(default_factory=list)
    tables: List[StyledTableSpec] = field(default_factory=list)
    chart_payloads: List[Dict[str, Any]] = field(default_factory=list)


REPORT_CATEGORIES: List[Tuple[str, List[Tuple[str, str, Dict[str, Any]]]]] = [
    (
        "Balança Comercial Temporal",
        [
            (
                "balanca_evolucao",
                "Balança Comercial (Exportações, Importações e Saldo)",
                {
                    "desc": "Evolução temporal de Exportações (FOB), Importações (FOB) e Saldo Comercial.",
                    "default_out": "both",
                    "has_chart_style": False,
                },
            ),
            (
                "balanca_saldo_divergente",
                "Evolução do Saldo Comercial (Superávit / Déficit)",
                {
                    "desc": "Gráfico de barras divergentes do Saldo Comercial anual.",
                    "default_out": "chart",
                },
            ),
            (
                "balanca_corrente",
                "Corrente de Comércio e Abertura Comercial (EXP + IMP)",
                {
                    "desc": "Volume total transacionado (corrente de comércio) com taxa de variação anual.",
                    "default_out": "both",
                },
            ),
            (
                "balanca_volume_fisico",
                "Volume Físico Transacionado (Toneladas Métricas)",
                {
                    "desc": "Evolução do peso líquido (toneladas) de exportações e importações.",
                    "default_out": "both",
                },
            ),
        ],
    ),
    (
        "Rankings Municipais",
        [
            (
                "rank_exp_mun",
                "Top Municípios Exportadores (US$ FOB)",
                {
                    "desc": "Ranking dos principais municípios exportadores com participação e pauta principal.",
                    "default_out": "both",
                    "has_topn": True,
                    "has_rank_style": True,
                },
            ),
            (
                "rank_imp_mun",
                "Top Municípios Importadores (US$ FOB)",
                {
                    "desc": "Ranking dos principais municípios importadores com participação e fornecedor principal.",
                    "default_out": "both",
                    "has_topn": True,
                    "has_rank_style": True,
                },
            ),
            (
                "rank_saldo_mun",
                "Saldos Comerciais Municipais (Superávits e Déficits)",
                {
                    "desc": "Comparativo dos municípios com maiores saldos comerciais positivos e negativos.",
                    "default_out": "both",
                    "has_topn": True,
                },
            ),
            (
                "rank_corrente_mun",
                "Top Municípios por Corrente de Comércio (EXP + IMP)",
                {
                    "desc": "Municípios com maior volume internacional total movimentado.",
                    "default_out": "both",
                    "has_topn": True,
                },
            ),
            (
                "rank_volume_mun",
                "Top Municípios por Volume Físico (Toneladas)",
                {
                    "desc": "Ranking municipal por peso líquido exportado em toneladas métricas.",
                    "default_out": "both",
                    "has_topn": True,
                },
            ),
        ],
    ),
    (
        "Pauta de Produtos (NCM / SH)",
        [
            (
                "pauta_top_sh4_exp",
                "Principais Produtos Exportados (Top NCM/SH4)",
                {
                    "desc": "Ranking dos produtos mais exportados (código SH4 e denominação oficial MDIC).",
                    "default_out": "both",
                    "has_topn": True,
                    "has_chart_style": True,
                },
            ),
            (
                "pauta_top_sh4_imp",
                "Principais Produtos Importados (Top NCM/SH4)",
                {
                    "desc": "Ranking dos insumos e produtos mais importados.",
                    "default_out": "both",
                    "has_topn": True,
                    "has_chart_style": True,
                },
            ),
            (
                "pauta_setores_sh2",
                "Distribuição por Capítulos / Grandes Cadeias (SH2)",
                {
                    "desc": "Participação dos capítulos do Sistema Harmonizado no comércio exterior.",
                    "default_out": "both",
                    "has_topn": True,
                    "has_chart_style": True,
                },
            ),
            (
                "fator_agregado_exp",
                "Perfil da Pauta por Fator Agregado (Básicos, Semimanuf., Manuf.)",
                {
                    "desc": "Composição das exportações segundo o nível de agregação industrial (MDIC).",
                    "default_out": "both",
                    "has_chart_style": True,
                },
            ),
        ],
    ),
    (
        "Parceiros Comerciais (Mercados)",
        [
            (
                "mercados_top_dest_exp",
                "Principais Países de Destino das Exportações",
                {
                    "desc": "Ranking dos principais parceiros comerciais compradores.",
                    "default_out": "both",
                    "has_topn": True,
                    "has_chart_style": True,
                },
            ),
            (
                "mercados_top_orig_imp",
                "Principais Países de Origem das Importações",
                {
                    "desc": "Ranking dos principais países vendedores de produtos e insumos.",
                    "default_out": "both",
                    "has_topn": True,
                    "has_chart_style": True,
                },
            ),
            (
                "mercados_balanca_parceiros",
                "Balança Comercial com os Principais Parceiros",
                {
                    "desc": "Comparativo bilateral (Exportações vs. Importações) com os maiores parceiros.",
                    "default_out": "both",
                    "has_topn": True,
                },
            ),
        ],
    ),
]


class AnalyticsEngine:
    """Motor de cálculo analítico e geração de pacotes de relatórios do GeoComex."""

    def __init__(self, client: ComexStatClient):
        self.client = client
        self._cached_query_key: Optional[Tuple] = None
        self._cached_result: Optional[ComexResult] = None

    def get_or_run_query(
        self,
        years: List[int],
        ufs: Optional[Set[str]],
        sh_prefixes: Optional[List[str]] = None,
        fat_agreg: Optional[str] = None,
        countries: Optional[Set[str]] = None,
        month_start: int = 1,
        month_end: int = 12,
        prog_cb: ProgressFn = _noop,
    ) -> ComexResult:
        """Obtém ou executa a agregação Comex Stat com reaproveitamento de resultado em memória."""
        q_key = (
            tuple(sorted(years)),
            tuple(sorted(ufs)) if ufs else None,
            tuple(sorted(sh_prefixes)) if sh_prefixes else None,
            fat_agreg,
            tuple(sorted(countries)) if countries else None,
            month_start,
            month_end,
        )
        if self._cached_query_key == q_key and self._cached_result is not None:
            return self._cached_result

        query = ComexQuery(
            years=years,
            flows=("EXP", "IMP"),
            ufs=ufs,
            sh_prefixes=sh_prefixes,
            fat_agreg=fat_agreg,
            countries=countries,
            month_start=month_start,
            month_end=month_end,
        )
        result = self.client.aggregate(query, report=prog_cb)
        self._cached_query_key = q_key
        self._cached_result = result
        return result

    def run_specific_report(
        self,
        report_key: str,
        uf: str = "SC",
        years: Optional[List[str]] = None,
        sh_prefixes: Optional[List[str]] = None,
        fat_agreg: Optional[str] = None,
        country: Optional[str] = None,
        top_n: int = 10,
        chart_style: str = "bars",
        rank_chart_style: str = "bars",
        custom_title: Optional[str] = None,
        custom_subtitle: Optional[str] = None,
        prog_cb: ProgressFn = _noop,
    ) -> AnalyticsReportBundle:
        """Processa e gera um relatório específico ou gráfico estruturado."""
        sel_years = sorted([int(y) for y in (years or ["2025"])])
        years_asc_str = [str(y) for y in sel_years]
        ufs_set = {uf} if uf and uf != "BR" else None
        countries_set = {country} if country and country != "" else None

        res = self.get_or_run_query(
            years=sel_years,
            ufs=ufs_set,
            sh_prefixes=sh_prefixes,
            fat_agreg=fat_agreg,
            countries=countries_set,
            prog_cb=prog_cb,
        )

        uf_name = UF_NAMES.get(uf, uf)
        country_names = self.client.countries(report=_noop)
        sh_prods = self.client.products(report=_noop)

        period_label = (
            str(sel_years[0])
            if len(sel_years) == 1
            else f"{sel_years[0]} a {sel_years[-1]}"
        )
        filter_label = res.filter_label or "Pauta Completa"

        # KPIs Institucionais Globais da Consulta
        tot_exp = sum(res.yearly_totals.get(y, {}).get("EXP", 0.0) for y in sel_years)
        tot_imp = sum(res.yearly_totals.get(y, {}).get("IMP", 0.0) for y in sel_years)
        saldo_global = tot_exp - tot_imp
        corrente_global = tot_exp + tot_imp

        kpis = [
            {
                "title": "Exportações Consolidadas",
                "value": fmt_fob_br(tot_exp, compact=True),
                "sub": f"{uf_name} ({period_label})",
                "color": "#0f2c59",
            },
            {
                "title": "Importações Consolidadas",
                "value": fmt_fob_br(tot_imp, compact=True),
                "sub": f"{uf_name} ({period_label})",
                "color": "#7a1c1c",
            },
            {
                "title": "Saldo da Balança Comercial",
                "value": fmt_fob_br(saldo_global, compact=True),
                "sub": "Superávit Comercial" if saldo_global >= 0 else "Déficit Comercial",
                "color": "#15803d" if saldo_global >= 0 else "#b91c1c",
            },
            {
                "title": "Corrente de Comércio",
                "value": fmt_fob_br(corrente_global, compact=True),
                "sub": "Volume Transacionado (EXP + IMP)",
                "color": "#475569",
            },
        ]

        bundle = AnalyticsReportBundle(
            uf=uf,
            uf_name=uf_name,
            years_asc=years_asc_str,
            filter_label=filter_label,
            kpis=kpis,
        )

        # -------------------------------------------------------------
        # 1. BALANÇA COMERCIAL TEMPORAL
        # -------------------------------------------------------------
        if report_key == "balanca_evolucao":
            headers = ["Ano", "Exportações (US$ FOB)", "Importações (US$ FOB)", "Saldo Comercial (US$ FOB)", "Corrente (US$ FOB)"]
            rows = []
            exp_vals_mi: List[float] = []
            imp_vals_mi: List[float] = []
            saldo_vals_mi: List[float] = []

            for yr in sel_years:
                yt = res.yearly_totals.get(yr, {"EXP": 0.0, "IMP": 0.0})
                e_fob, i_fob = yt["EXP"], yt["IMP"]
                s_fob = e_fob - i_fob
                c_fob = e_fob + i_fob
                rows.append([
                    str(yr),
                    fmt_fob_br(e_fob),
                    fmt_fob_br(i_fob),
                    fmt_fob_br(s_fob),
                    fmt_fob_br(c_fob),
                ])
                exp_vals_mi.append(round(e_fob / 1e6, 2))
                imp_vals_mi.append(round(i_fob / 1e6, 2))
                saldo_vals_mi.append(round(s_fob / 1e6, 2))

            footer_rows = []
            if len(sel_years) > 1:
                rows.append([
                    "Total Consolidado",
                    fmt_fob_br(tot_exp),
                    fmt_fob_br(tot_imp),
                    fmt_fob_br(saldo_global),
                    fmt_fob_br(corrente_global),
                ])
                footer_rows.append(len(rows) - 1)

            tspec = StyledTableSpec(
                table_id=f"tab_balanca_{uf}_{period_label.replace(' ', '_')}",
                title=f"BALANÇA COMERCIAL — {uf_name.upper()} ({period_label})",
                subtitle="Evolução Anual das Exportações, Importações e Saldo Comercial",
                headers=headers,
                rows=rows,
                footer_row_indices=footer_rows,
                var_col_indices=[3],
                theme="navy",
                footnote="Fonte: Comex Stat / MDIC — Agregado pelo GeoComex. Valores em US$ FOB.",
            )
            bundle.tables.append(tspec)

            cpayload = {
                "chart_id": f"chart_balanca_{uf}_{period_label.replace(' ', '_')}",
                "type": "trade_balance_evolution",
                "title": f"Balança Comercial — {uf_name} ({period_label})",
                "subtitle": "Exportações (FOB), Importações (FOB) e Saldo Comercial (US$ Mi)",
                "years": years_asc_str,
                "exp_vals": exp_vals_mi,
                "imp_vals": imp_vals_mi,
                "saldo_vals": saldo_vals_mi,
                "footnote": "Fonte: Comex Stat / MDIC — GeoComex QGIS.",
            }
            bundle.chart_payloads.append(cpayload)

        elif report_key == "balanca_saldo_divergente":
            headers = ["Ano", "Exportações (US$)", "Importações (US$)", "Saldo Comercial (US$)", "Situação Comercial"]
            rows = []
            saldo_vals_mi = []
            labels = []

            for yr in sel_years:
                yt = res.yearly_totals.get(yr, {"EXP": 0.0, "IMP": 0.0})
                s_fob = yt["EXP"] - yt["IMP"]
                sit = "Superávit (+)" if s_fob >= 0 else "Déficit (-)"
                rows.append([
                    str(yr),
                    fmt_fob_br(yt["EXP"]),
                    fmt_fob_br(yt["IMP"]),
                    fmt_fob_br(s_fob),
                    sit,
                ])
                saldo_vals_mi.append(round(s_fob / 1e6, 2))
                labels.append(f"{yr}: {fmt_fob_br(s_fob, compact=True)}")

            tspec = StyledTableSpec(
                table_id=f"tab_saldo_div_{uf}_{period_label.replace(' ', '_')}",
                title=f"SALDO DA BALANÇA COMERCIAL — {uf_name.upper()} ({period_label})",
                subtitle="Comportamento do Superávit ou Déficit Comercial Anual",
                headers=headers,
                rows=rows,
                var_col_indices=[3, 4],
                theme="wine" if saldo_global < 0 else "green",
                footnote="Fonte: Comex Stat / MDIC — GeoComex QGIS. Valores em US$ FOB.",
            )
            bundle.tables.append(tspec)

            cpayload = {
                "chart_id": f"chart_saldo_div_{uf}_{period_label.replace(' ', '_')}",
                "type": "diverging_bars",
                "title": f"Saldo Comercial Anual — {uf_name} ({period_label})",
                "subtitle": "Valores em US$ Milhões (Superávit em Verde, Déficit em Vermelho)",
                "categories": years_asc_str,
                "values": saldo_vals_mi,
                "labels": labels,
                "xlabel": "Saldo Comercial (US$ Mi)",
                "footnote": "Fonte: Comex Stat / MDIC — GeoComex QGIS.",
            }
            bundle.chart_payloads.append(cpayload)

        elif report_key == "balanca_corrente":
            headers = ["Ano", "Corrente de Comércio (US$ FOB)", "Variação Anual (%)", "Exportações (%)", "Importações (%)"]
            rows = []
            corrente_vals_mi = []
            step_pcts: List[str] = []
            prev_corrente: Optional[float] = None

            for yr in sel_years:
                yt = res.yearly_totals.get(yr, {"EXP": 0.0, "IMP": 0.0})
                c_fob = yt["EXP"] + yt["IMP"]
                var_str = fmt_var_pct_br(prev_corrente, c_fob) if prev_corrente is not None else "-"
                pct_exp = (yt["EXP"] / c_fob * 100.0) if c_fob > 0 else 0.0
                pct_imp = (yt["IMP"] / c_fob * 100.0) if c_fob > 0 else 0.0
                rows.append([
                    str(yr),
                    fmt_fob_br(c_fob),
                    var_str,
                    f"{fmt_float_br(pct_exp, 1)}%",
                    f"{fmt_float_br(pct_imp, 1)}%",
                ])
                corrente_vals_mi.append(round(c_fob / 1e6, 2))
                step_pcts.append(var_str if var_str != "-" else "")
                prev_corrente = c_fob

            tspec = StyledTableSpec(
                table_id=f"tab_corrente_{uf}_{period_label.replace(' ', '_')}",
                title=f"CORRENTE DE COMÉRCIO — {uf_name.upper()} ({period_label})",
                subtitle="Fluxo Comercial Total (Exportações + Importações) e Taxas de Variação",
                headers=headers,
                rows=rows,
                var_col_indices=[2],
                theme="navy",
                footnote="Fonte: Comex Stat / MDIC — GeoComex QGIS.",
            )
            bundle.tables.append(tspec)

            cpayload = {
                "chart_id": f"chart_corrente_{uf}_{period_label.replace(' ', '_')}",
                "type": "temporal_series_bars",
                "title": f"Corrente de Comércio Internacional — {uf_name}",
                "subtitle": "Evolução em US$ Milhões (FOB) e Taxa de Crescimento",
                "years": years_asc_str,
                "values": corrente_vals_mi,
                "step_pcts": step_pcts,
                "unit": "FOB_MI",
                "color": "#0f2c59",
                "ylabel": "Corrente de Comércio (US$ Mi)",
                "footnote": "Fonte: Comex Stat / MDIC — GeoComex QGIS.",
            }
            bundle.chart_payloads.append(cpayload)

        elif report_key == "balanca_volume_fisico":
            headers = ["Ano", "Exportações (t)", "Importações (t)", "Total Movimentado (t)", "Saldo Físico (t)"]
            rows = []
            exp_t_vals = []
            imp_t_vals = []

            for yr in sel_years:
                ykg = res.yearly_kg.get(yr, {"EXP": 0.0, "IMP": 0.0})
                exp_t = ykg["EXP"] / 1000.0
                imp_t = ykg["IMP"] / 1000.0
                tot_t = exp_t + imp_t
                dif_t = exp_t - imp_t
                rows.append([
                    str(yr),
                    fmt_float_br(exp_t, 1),
                    fmt_float_br(imp_t, 1),
                    fmt_float_br(tot_t, 1),
                    fmt_float_br(dif_t, 1),
                ])
                exp_t_vals.append(round(exp_t, 1))
                imp_t_vals.append(round(imp_t, 1))

            tspec = StyledTableSpec(
                table_id=f"tab_volume_{uf}_{period_label.replace(' ', '_')}",
                title=f"VOLUME FÍSICO TRANSACIONADO — {uf_name.upper()} ({period_label})",
                subtitle="Peso Líquido Comercializado em Toneladas Métricas (t)",
                headers=headers,
                rows=rows,
                var_col_indices=[4],
                theme="green",
                footnote="Fonte: Comex Stat / MDIC — GeoComex QGIS.",
            )
            bundle.tables.append(tspec)

            cpayload = {
                "chart_id": f"chart_volume_{uf}_{period_label.replace(' ', '_')}",
                "type": "category_grouped_bars",
                "title": f"Movimentação Física — {uf_name} ({period_label})",
                "subtitle": "Peso Líquido em Toneladas Métricas (t)",
                "categories": years_asc_str,
                "series_a_label": "Exportações (t)",
                "series_a_vals": exp_t_vals,
                "series_a_color": "#14532d",
                "series_b_label": "Importações (t)",
                "series_b_vals": imp_t_vals,
                "series_b_color": "#b45309",
                "ylabel": "Toneladas Métricas (t)",
                "unit": "TONS",
                "footnote": "Fonte: Comex Stat / MDIC — GeoComex QGIS.",
            }
            bundle.chart_payloads.append(cpayload)

        # -------------------------------------------------------------
        # 2. RANKINGS MUNICIPAIS
        # -------------------------------------------------------------
        elif report_key == "rank_exp_mun":
            sorted_recs = sorted(res.records, key=lambda r: r.get("EXP_FOB", 0.0), reverse=True)
            top_recs = sorted_recs[:top_n]
            subtot_exp = sum(r.get("EXP_FOB", 0.0) for r in top_recs)

            headers = ["Classif.", "Município", "Exportações (US$ FOB)", "Part. Estado (%)", "Volume (t)", "Produto Principal"]
            rows = []
            items_for_chart = []

            for idx, r in enumerate(top_recs, start=1):
                fob = r.get("EXP_FOB", 0.0)
                pct = (fob / tot_exp * 100.0) if tot_exp > 0 else 0.0
                prod_p = r.get("PROD_PRINC", "-")
                if len(prod_p) > 34:
                    prod_p = prod_p[:32] + "..."
                rows.append([
                    f"{idx}º",
                    r.get("NM_MUN", "Município"),
                    fmt_fob_br(fob),
                    f"{fmt_float_br(pct, 2)}%",
                    fmt_float_br(r.get("EXP_KG", 0.0) / 1000.0, 1),
                    prod_p,
                ])
                by_year_dict = {}
                for yr in sel_years:
                    ibge = r.get("CD_MUN_IBGE", "")
                    by_year_dict[str(yr)] = round(res.yearly_by_mun.get(yr, {}).get(ibge, {}).get("EXP_FOB", 0.0) / 1e6, 2)
                items_for_chart.append({
                    "name": r.get("NM_MUN", "Município"),
                    "val": round(fob / 1e6, 2),
                    "pct": pct,
                    "by_year": by_year_dict,
                })

            pct_sub = (subtot_exp / tot_exp * 100.0) if tot_exp > 0 else 0.0
            rows.append([
                "-",
                f"Subtotal (Top {len(top_recs)} Municípios)",
                fmt_fob_br(subtot_exp),
                f"{fmt_float_br(pct_sub, 1)}%",
                "-",
                "-",
            ])
            rows.append([
                "-",
                f"Total Geral ({uf_name})",
                fmt_fob_br(tot_exp),
                "100,0%",
                "-",
                "-",
            ])

            tspec = StyledTableSpec(
                table_id=f"tab_rank_exp_{uf}_top{top_n}",
                title=f"TOP {top_n} MUNICÍPIOS EXPORTADORES — {uf_name.upper()} ({period_label})",
                subtitle="Valores Consolidados em US$ FOB e Participação no Total Estadual",
                headers=headers,
                rows=rows,
                footer_row_indices=[len(rows) - 2, len(rows) - 1],
                theme="navy",
                footnote="Fonte: Comex Stat / MDIC — Agregado pelo GeoComex.",
            )
            bundle.tables.append(tspec)

            cpayload = {
                "chart_id": f"chart_rank_exp_{uf}_top{top_n}",
                "type": "ranking_horizontal_bars",
                "title": f"Top {top_n} Municípios Exportadores — {uf_name} ({period_label})",
                "subtitle": "Valores em US$ Milhões (FOB) e Participação Estadual (%)",
                "items": items_for_chart,
                "years": years_asc_str,
                "rank_style": rank_chart_style if len(sel_years) >= 2 else "bars",
                "color": "#0f2c59",
                "xlabel": "Exportações (US$ Mi FOB)",
                "unit": "FOB_MI",
                "footnote": "Fonte: Comex Stat / MDIC — GeoComex QGIS.",
            }
            bundle.chart_payloads.append(cpayload)

        elif report_key == "rank_imp_mun":
            sorted_recs = sorted(res.records, key=lambda r: r.get("IMP_FOB", 0.0), reverse=True)
            top_recs = sorted_recs[:top_n]
            subtot_imp = sum(r.get("IMP_FOB", 0.0) for r in top_recs)

            headers = ["Classif.", "Município", "Importações (US$ FOB)", "Part. Estado (%)", "Volume (t)", "País Fornecedor Principal"]
            rows = []
            items_for_chart = []

            for idx, r in enumerate(top_recs, start=1):
                fob = r.get("IMP_FOB", 0.0)
                pct = (fob / tot_imp * 100.0) if tot_imp > 0 else 0.0
                orig = r.get("ORIG_PRINC", "-")
                rows.append([
                    f"{idx}º",
                    r.get("NM_MUN", "Município"),
                    fmt_fob_br(fob),
                    f"{fmt_float_br(pct, 2)}%",
                    fmt_float_br(r.get("IMP_KG", 0.0) / 1000.0, 1),
                    orig,
                ])
                by_year_dict = {}
                for yr in sel_years:
                    ibge = r.get("CD_MUN_IBGE", "")
                    by_year_dict[str(yr)] = round(res.yearly_by_mun.get(yr, {}).get(ibge, {}).get("IMP_FOB", 0.0) / 1e6, 2)
                items_for_chart.append({
                    "name": r.get("NM_MUN", "Município"),
                    "val": round(fob / 1e6, 2),
                    "pct": pct,
                    "by_year": by_year_dict,
                })

            pct_sub = (subtot_imp / tot_imp * 100.0) if tot_imp > 0 else 0.0
            rows.append([
                "-",
                f"Subtotal (Top {len(top_recs)} Municípios)",
                fmt_fob_br(subtot_imp),
                f"{fmt_float_br(pct_sub, 1)}%",
                "-",
                "-",
            ])
            rows.append([
                "-",
                f"Total Geral ({uf_name})",
                fmt_fob_br(tot_imp),
                "100,0%",
                "-",
                "-",
            ])

            tspec = StyledTableSpec(
                table_id=f"tab_rank_imp_{uf}_top{top_n}",
                title=f"TOP {top_n} MUNICÍPIOS IMPORTADORES — {uf_name.upper()} ({period_label})",
                subtitle="Valores Consolidados em US$ FOB e Participação no Total Estadual",
                headers=headers,
                rows=rows,
                footer_row_indices=[len(rows) - 2, len(rows) - 1],
                theme="wine",
                footnote="Fonte: Comex Stat / MDIC — Agregado pelo GeoComex.",
            )
            bundle.tables.append(tspec)

            cpayload = {
                "chart_id": f"chart_rank_imp_{uf}_top{top_n}",
                "type": "ranking_horizontal_bars",
                "title": f"Top {top_n} Municípios Importadores — {uf_name} ({period_label})",
                "subtitle": "Valores em US$ Milhões (FOB) e Participação Estadual (%)",
                "items": items_for_chart,
                "years": years_asc_str,
                "rank_style": rank_chart_style if len(sel_years) >= 2 else "bars",
                "color": "#7a1c1c",
                "xlabel": "Importações (US$ Mi FOB)",
                "unit": "FOB_MI",
                "footnote": "Fonte: Comex Stat / MDIC — GeoComex QGIS.",
            }
            bundle.chart_payloads.append(cpayload)

        elif report_key == "rank_saldo_mun":
            sorted_saldo = sorted(res.records, key=lambda r: r.get("SALDO_FOB", 0.0), reverse=True)
            half = max(3, top_n // 2)
            top_pos = sorted_saldo[:half]
            top_neg = sorted_saldo[-half:][::-1]
            combined = top_pos + top_neg

            headers = ["Município", "Saldo Comercial (US$)", "Exportações (US$)", "Importações (US$)", "Situação"]
            rows = []
            categories = []
            values = []
            labels = []

            for r in combined:
                s_fob = r.get("SALDO_FOB", 0.0)
                sit = "Superávit (+)" if s_fob >= 0 else "Déficit (-)"
                rows.append([
                    r.get("NM_MUN", "Município"),
                    fmt_fob_br(s_fob),
                    fmt_fob_br(r.get("EXP_FOB", 0.0)),
                    fmt_fob_br(r.get("IMP_FOB", 0.0)),
                    sit,
                ])
                val_mi = round(s_fob / 1e6, 2)
                categories.append(r.get("NM_MUN", "Município"))
                values.append(val_mi)
                labels.append(f"{val_mi:+.1f} mi")

            tspec = StyledTableSpec(
                table_id=f"tab_saldo_mun_{uf}_top{top_n}",
                title=f"SALDOS COMERCIAIS MUNICIPAIS — {uf_name.upper()} ({period_label})",
                subtitle="Municípios com Maiores Saldos Comerciais Positivos (Superávits) e Negativos (Déficits)",
                headers=headers,
                rows=rows,
                var_col_indices=[1, 4],
                theme="navy",
                footnote="Fonte: Comex Stat / MDIC — GeoComex QGIS.",
            )
            bundle.tables.append(tspec)

            cpayload = {
                "chart_id": f"chart_saldo_mun_{uf}_top{top_n}",
                "type": "diverging_bars",
                "title": f"Maiores Saldos Municipais — {uf_name} ({period_label})",
                "subtitle": "Superávits (+) e Déficits (-) em US$ Milhões",
                "categories": categories,
                "values": values,
                "labels": labels,
                "xlabel": "Saldo Comercial (US$ Mi)",
                "footnote": "Fonte: Comex Stat / MDIC — GeoComex QGIS.",
            }
            bundle.chart_payloads.append(cpayload)

        elif report_key == "rank_corrente_mun":
            sorted_corr = sorted(res.records, key=lambda r: r.get("CORRENTE", 0.0), reverse=True)
            top_recs = sorted_corr[:top_n]
            headers = ["Classif.", "Município", "Corrente (US$ FOB)", "Part. Total (%)", "Exportações (%)", "Importações (%)"]
            rows = []
            items_for_chart = []

            for idx, r in enumerate(top_recs, start=1):
                c_fob = r.get("CORRENTE", 0.0)
                pct_tot = (c_fob / corrente_global * 100.0) if corrente_global > 0 else 0.0
                pct_e = (r.get("EXP_FOB", 0.0) / c_fob * 100.0) if c_fob > 0 else 0.0
                pct_i = (r.get("IMP_FOB", 0.0) / c_fob * 100.0) if c_fob > 0 else 0.0
                rows.append([
                    f"{idx}º",
                    r.get("NM_MUN", "Município"),
                    fmt_fob_br(c_fob),
                    f"{fmt_float_br(pct_tot, 2)}%",
                    f"{fmt_float_br(pct_e, 1)}%",
                    f"{fmt_float_br(pct_i, 1)}%",
                ])
                items_for_chart.append({
                    "name": r.get("NM_MUN", "Município"),
                    "val": round(c_fob / 1e6, 2),
                    "pct": pct_tot,
                })

            tspec = StyledTableSpec(
                table_id=f"tab_rank_corr_{uf}_top{top_n}",
                title=f"TOP {top_n} MUNICÍPIOS POR CORRENTE DE COMÉRCIO — {uf_name.upper()} ({period_label})",
                subtitle="Fluxo Internacional Consolidado (Exportações + Importações)",
                headers=headers,
                rows=rows,
                theme="navy",
                footnote="Fonte: Comex Stat / MDIC — GeoComex QGIS.",
            )
            bundle.tables.append(tspec)

            cpayload = {
                "chart_id": f"chart_rank_corr_{uf}_top{top_n}",
                "type": "ranking_horizontal_bars",
                "title": f"Top {top_n} Municípios por Corrente Comercial — {uf_name}",
                "subtitle": "Volume Transacionado (EXP + IMP) em US$ Mi",
                "items": items_for_chart,
                "color": "#1e3a8a",
                "xlabel": "Corrente de Comércio (US$ Mi FOB)",
                "unit": "FOB_MI",
                "footnote": "Fonte: Comex Stat / MDIC — GeoComex QGIS.",
            }
            bundle.chart_payloads.append(cpayload)

        elif report_key == "rank_volume_mun":
            sorted_vol = sorted(res.records, key=lambda r: r.get("EXP_KG", 0.0), reverse=True)
            top_recs = sorted_vol[:top_n]
            headers = ["Classif.", "Município", "Volume Exportado (t)", "Part. (%)", "Valor FOB (US$)", "Produto Principal"]
            rows = []
            items_for_chart = []
            tot_exp_t = sum(r.get("EXP_KG", 0.0) for r in res.records) / 1000.0

            for idx, r in enumerate(top_recs, start=1):
                t_val = r.get("EXP_KG", 0.0) / 1000.0
                pct = (t_val / tot_exp_t * 100.0) if tot_exp_t > 0 else 0.0
                prod_p = r.get("PROD_PRINC", "-")
                if len(prod_p) > 30:
                    prod_p = prod_p[:28] + "..."
                rows.append([
                    f"{idx}º",
                    r.get("NM_MUN", "Município"),
                    fmt_float_br(t_val, 1),
                    f"{fmt_float_br(pct, 2)}%",
                    fmt_fob_br(r.get("EXP_FOB", 0.0), compact=True),
                    prod_p,
                ])
                items_for_chart.append({
                    "name": r.get("NM_MUN", "Município"),
                    "val": round(t_val, 1),
                    "pct": pct,
                })

            tspec = StyledTableSpec(
                table_id=f"tab_rank_vol_{uf}_top{top_n}",
                title=f"TOP {top_n} MUNICÍPIOS POR VOLUME FÍSICO — {uf_name.upper()} ({period_label})",
                subtitle="Peso Líquido Exportado em Toneladas Métricas (t)",
                headers=headers,
                rows=rows,
                theme="green",
                footnote="Fonte: Comex Stat / MDIC — GeoComex QGIS.",
            )
            bundle.tables.append(tspec)

            cpayload = {
                "chart_id": f"chart_rank_vol_{uf}_top{top_n}",
                "type": "ranking_horizontal_bars",
                "title": f"Top {top_n} Municípios por Volume Físico — {uf_name}",
                "subtitle": "Toneladas Métricas Exportadas (t)",
                "items": items_for_chart,
                "color": "#14532d",
                "xlabel": "Volume Exportado (t)",
                "unit": "TONS",
                "footnote": "Fonte: Comex Stat / MDIC — GeoComex QGIS.",
            }
            bundle.chart_payloads.append(cpayload)

        # -------------------------------------------------------------
        # 3. PAUTA DE PRODUTOS (NCM / SH)
        # -------------------------------------------------------------
        elif report_key == "pauta_top_sh4_exp":
            sorted_prods = sorted(res.total_prod_exp.items(), key=lambda kv: kv[1], reverse=True)
            top_prods = sorted_prods[:top_n]
            subtot_p = sum(v for _, v in top_prods)

            headers = ["Classif.", "Código SH4", "Descrição Oficial do Produto (MDIC)", "Exportações (US$ FOB)", "Part. Pauta (%)"]
            rows = []
            chart_items = []

            for idx, (sh4, fob) in enumerate(top_prods, start=1):
                name = self.client.product_name(sh4)
                short_name = name if len(name) <= 42 else name[:40] + "..."
                pct = (fob / tot_exp * 100.0) if tot_exp > 0 else 0.0
                rows.append([
                    f"{idx}º",
                    sh4,
                    short_name,
                    fmt_fob_br(fob),
                    f"{fmt_float_br(pct, 2)}%",
                ])
                chart_items.append({
                    "name": f"{sh4} - {short_name}",
                    "val": round(fob / 1e6, 2),
                    "pct": pct,
                })

            pct_sub = (subtot_p / tot_exp * 100.0) if tot_exp > 0 else 0.0
            rows.append([
                "-",
                "-",
                f"Subtotal (Top {len(top_prods)} Produtos)",
                fmt_fob_br(subtot_p),
                f"{fmt_float_br(pct_sub, 1)}%",
            ])
            rows.append([
                "-",
                "-",
                f"Total Exportado ({uf_name})",
                fmt_fob_br(tot_exp),
                "100,0%",
            ])

            tspec = StyledTableSpec(
                table_id=f"tab_pauta_sh4_exp_{uf}_top{top_n}",
                title=f"PRINCIPAIS PRODUTOS EXPORTADOS — {uf_name.upper()} ({period_label})",
                subtitle="Top Produtos da Nomenclatura Comum do Mercosul (SH4 / NCM)",
                headers=headers,
                rows=rows,
                footer_row_indices=[len(rows) - 2, len(rows) - 1],
                theme="navy",
                footnote="Fonte: Comex Stat / MDIC — Agregado pelo GeoComex.",
            )
            bundle.tables.append(tspec)

            if chart_style == "donut":
                donut_labels = [it["name"][:22] for it in chart_items[:6]]
                donut_vals = [it["val"] for it in chart_items[:6]]
                outros = round(max(0.0, (tot_exp - sum(it["val"] * 1e6 for it in chart_items[:6])) / 1e6), 2)
                if outros > 0:
                    donut_labels.append("Outros Produtos")
                    donut_vals.append(outros)

                cpayload = {
                    "chart_id": f"chart_pauta_sh4_exp_{uf}_top{top_n}",
                    "type": "donut_chart",
                    "title": f"Concentração da Pauta Exportadora — {uf_name}",
                    "subtitle": "Participação dos Principais Produtos (SH4)",
                    "labels": donut_labels,
                    "values": donut_vals,
                    "center_text": fmt_fob_br(tot_exp, compact=True),
                    "unit": "FOB_MI",
                    "footnote": "Fonte: Comex Stat / MDIC — GeoComex QGIS.",
                }
            else:
                cpayload = {
                    "chart_id": f"chart_pauta_sh4_exp_{uf}_top{top_n}",
                    "type": "ranking_horizontal_bars",
                    "title": f"Top {top_n} Produtos Exportados — {uf_name} ({period_label})",
                    "subtitle": "Valores em US$ Milhões (FOB) e Participação na Pauta (%)",
                    "items": chart_items,
                    "color": "#0f2c59",
                    "xlabel": "Exportações (US$ Mi FOB)",
                    "unit": "FOB_MI",
                    "footnote": "Fonte: Comex Stat / MDIC — GeoComex QGIS.",
                }
            bundle.chart_payloads.append(cpayload)

        elif report_key == "pauta_top_sh4_imp":
            sorted_prods = sorted(res.total_prod_imp.items(), key=lambda kv: kv[1], reverse=True)
            top_prods = sorted_prods[:top_n]
            subtot_p = sum(v for _, v in top_prods)

            headers = ["Classif.", "Código SH4", "Descrição Oficial do Produto (MDIC)", "Importações (US$ FOB)", "Part. Pauta (%)"]
            rows = []
            chart_items = []

            for idx, (sh4, fob) in enumerate(top_prods, start=1):
                name = self.client.product_name(sh4)
                short_name = name if len(name) <= 42 else name[:40] + "..."
                pct = (fob / tot_imp * 100.0) if tot_imp > 0 else 0.0
                rows.append([
                    f"{idx}º",
                    sh4,
                    short_name,
                    fmt_fob_br(fob),
                    f"{fmt_float_br(pct, 2)}%",
                ])
                chart_items.append({
                    "name": f"{sh4} - {short_name}",
                    "val": round(fob / 1e6, 2),
                    "pct": pct,
                })

            pct_sub = (subtot_p / tot_imp * 100.0) if tot_imp > 0 else 0.0
            rows.append([
                "-",
                "-",
                f"Subtotal (Top {len(top_prods)} Produtos)",
                fmt_fob_br(subtot_p),
                f"{fmt_float_br(pct_sub, 1)}%",
            ])
            rows.append([
                "-",
                "-",
                f"Total Importado ({uf_name})",
                fmt_fob_br(tot_imp),
                "100,0%",
            ])

            tspec = StyledTableSpec(
                table_id=f"tab_pauta_sh4_imp_{uf}_top{top_n}",
                title=f"PRINCIPAIS PRODUTOS IMPORTADOS — {uf_name.upper()} ({period_label})",
                subtitle="Top Bens e Insumos da Nomenclatura Comum do Mercosul (SH4 / NCM)",
                headers=headers,
                rows=rows,
                footer_row_indices=[len(rows) - 2, len(rows) - 1],
                theme="wine",
                footnote="Fonte: Comex Stat / MDIC — Agregado pelo GeoComex.",
            )
            bundle.tables.append(tspec)

            cpayload = {
                "chart_id": f"chart_pauta_sh4_imp_{uf}_top{top_n}",
                "type": "ranking_horizontal_bars",
                "title": f"Top {top_n} Produtos Importados — {uf_name} ({period_label})",
                "subtitle": "Valores em US$ Milhões (FOB) e Participação (%)",
                "items": chart_items,
                "color": "#7a1c1c",
                "xlabel": "Importações (US$ Mi FOB)",
                "unit": "FOB_MI",
                "footnote": "Fonte: Comex Stat / MDIC — GeoComex QGIS.",
            }
            bundle.chart_payloads.append(cpayload)

        elif report_key == "pauta_setores_sh2":
            sh2_totals: Dict[str, float] = {}
            for sh4, fob in res.total_prod_exp.items():
                sh2 = sh4[:2]
                sh2_totals[sh2] = sh2_totals.get(sh2, 0.0) + fob

            sorted_sh2 = sorted(sh2_totals.items(), key=lambda kv: kv[1], reverse=True)[:top_n]
            headers = ["Classif.", "Capítulo SH2", "Denominação Setorial (MDIC)", "Exportações (US$ FOB)", "Part. Pauta (%)"]
            rows = []
            chart_items = []

            for idx, (sh2, fob) in enumerate(sorted_sh2, start=1):
                name = sh_prods["sh2"].get(sh2, f"Capítulo {sh2}")
                short_name = name if len(name) <= 45 else name[:43] + "..."
                pct = (fob / tot_exp * 100.0) if tot_exp > 0 else 0.0
                rows.append([
                    f"{idx}º",
                    f"Cap. {sh2}",
                    short_name,
                    fmt_fob_br(fob),
                    f"{fmt_float_br(pct, 2)}%",
                ])
                chart_items.append({
                    "name": f"Cap. {sh2} - {short_name}",
                    "val": round(fob / 1e6, 2),
                    "pct": pct,
                })

            tspec = StyledTableSpec(
                table_id=f"tab_setores_sh2_{uf}_top{top_n}",
                title=f"GRANDES SETORES DA PAUTA (SH2) — {uf_name.upper()} ({period_label})",
                subtitle="Capítulos do Sistema Harmonizado com Maior Faturamento de Exportação",
                headers=headers,
                rows=rows,
                theme="navy",
                footnote="Fonte: Comex Stat / MDIC — GeoComex QGIS.",
            )
            bundle.tables.append(tspec)

            cpayload = {
                "chart_id": f"chart_setores_sh2_{uf}_top{top_n}",
                "type": "ranking_horizontal_bars",
                "title": f"Principais Capítulos (SH2) — {uf_name}",
                "subtitle": "Exportações por Setor em US$ Milhões (FOB)",
                "items": chart_items,
                "color": "#1e3a8a",
                "xlabel": "Exportações (US$ Mi FOB)",
                "unit": "FOB_MI",
                "footnote": "Fonte: Comex Stat / MDIC — GeoComex QGIS.",
            }
            bundle.chart_payloads.append(cpayload)

        elif report_key == "fator_agregado_exp":
            headers = ["Fator Agregado (MDIC)", "Exportações (US$ FOB)", "Participação na Pauta (%)"]
            rows = []
            donut_labels = []
            donut_vals = []
            fat_order = ["01", "02", "03", "04"]

            for code in fat_order:
                fob = res.total_fat_exp.get(code, 0.0)
                name = FAT_AGREG_NAMES.get(code, "Outros")
                pct = (fob / tot_exp * 100.0) if tot_exp > 0 else 0.0
                rows.append([
                    name,
                    fmt_fob_br(fob),
                    f"{fmt_float_br(pct, 2)}%",
                ])
                if fob > 0:
                    donut_labels.append(name)
                    donut_vals.append(round(fob / 1e6, 2))

            rows.append([
                "Total Geral Exportado",
                fmt_fob_br(tot_exp),
                "100,0%",
            ])

            tspec = StyledTableSpec(
                table_id=f"tab_fator_agreg_{uf}",
                title=f"PERFIL DA PAUTA POR FATOR AGREGADO — {uf_name.upper()} ({period_label})",
                subtitle="Classificação segundo o Grau de Transformação Industrial (SECEX/MDIC)",
                headers=headers,
                rows=rows,
                footer_row_indices=[len(rows) - 1],
                theme="navy",
                footnote="Fonte: MDIC / SECEX — Agregado pelo GeoComex QGIS.",
            )
            bundle.tables.append(tspec)

            cpayload = {
                "chart_id": f"chart_fator_agreg_{uf}",
                "type": "donut_chart",
                "title": f"Perfil da Pauta por Fator Agregado — {uf_name}",
                "subtitle": "Básicos, Semimanufaturados e Manufaturados (US$ Mi)",
                "labels": donut_labels,
                "values": donut_vals,
                "center_text": fmt_fob_br(tot_exp, compact=True),
                "unit": "FOB_MI",
                "footnote": "Fonte: Comex Stat / MDIC — GeoComex QGIS.",
            }
            bundle.chart_payloads.append(cpayload)

        # -------------------------------------------------------------
        # 4. PARCEIROS COMERCIAIS (MERCADOS)
        # -------------------------------------------------------------
        elif report_key == "mercados_top_dest_exp":
            sorted_dest = sorted(res.total_dest_exp.items(), key=lambda kv: kv[1], reverse=True)
            top_dest = sorted_dest[:top_n]
            subtot_d = sum(v for _, v in top_dest)

            headers = ["Classif.", "País de Destino", "Exportações (US$ FOB)", "Participação (%)"]
            rows = []
            chart_items = []

            for idx, (p_code, fob) in enumerate(top_dest, start=1):
                p_name = country_names.get(p_code, f"País {p_code}")
                pct = (fob / tot_exp * 100.0) if tot_exp > 0 else 0.0
                rows.append([
                    f"{idx}º",
                    p_name,
                    fmt_fob_br(fob),
                    f"{fmt_float_br(pct, 2)}%",
                ])
                chart_items.append({
                    "name": p_name,
                    "val": round(fob / 1e6, 2),
                    "pct": pct,
                })

            pct_sub = (subtot_d / tot_exp * 100.0) if tot_exp > 0 else 0.0
            rows.append([
                "-",
                f"Subtotal (Top {len(top_dest)} Parceiros)",
                fmt_fob_br(subtot_d),
                f"{fmt_float_br(pct_sub, 1)}%",
            ])
            rows.append([
                "-",
                f"Total Exportado ({uf_name})",
                fmt_fob_br(tot_exp),
                "100,0%",
            ])

            tspec = StyledTableSpec(
                table_id=f"tab_dest_exp_{uf}_top{top_n}",
                title=f"PRINCIPAIS PARCEIROS DE DESTINO — {uf_name.upper()} ({period_label})",
                subtitle="Maiores Mercados Compradores das Exportações",
                headers=headers,
                rows=rows,
                footer_row_indices=[len(rows) - 2, len(rows) - 1],
                theme="navy",
                footnote="Fonte: Comex Stat / MDIC — GeoComex QGIS.",
            )
            bundle.tables.append(tspec)

            if chart_style == "donut":
                donut_labels = [it["name"] for it in chart_items[:6]]
                donut_vals = [it["val"] for it in chart_items[:6]]
                outros = round(max(0.0, (tot_exp - sum(it["val"] * 1e6 for it in chart_items[:6])) / 1e6), 2)
                if outros > 0:
                    donut_labels.append("Demais Países")
                    donut_vals.append(outros)

                cpayload = {
                    "chart_id": f"chart_dest_exp_{uf}_top{top_n}",
                    "type": "donut_chart",
                    "title": f"Destino das Exportações — {uf_name}",
                    "subtitle": "Participação dos Principais Mercados Compradores",
                    "labels": donut_labels,
                    "values": donut_vals,
                    "center_text": fmt_fob_br(tot_exp, compact=True),
                    "unit": "FOB_MI",
                    "footnote": "Fonte: Comex Stat / MDIC — GeoComex QGIS.",
                }
            else:
                cpayload = {
                    "chart_id": f"chart_dest_exp_{uf}_top{top_n}",
                    "type": "ranking_horizontal_bars",
                    "title": f"Top {top_n} Mercados de Destino — {uf_name} ({period_label})",
                    "subtitle": "Valores em US$ Milhões (FOB) e Participação (%)",
                    "items": chart_items,
                    "color": "#0f2c59",
                    "xlabel": "Exportações (US$ Mi FOB)",
                    "unit": "FOB_MI",
                    "footnote": "Fonte: Comex Stat / MDIC — GeoComex QGIS.",
                }
            bundle.chart_payloads.append(cpayload)

        elif report_key == "mercados_top_orig_imp":
            sorted_orig = sorted(res.total_orig_imp.items(), key=lambda kv: kv[1], reverse=True)
            top_orig = sorted_orig[:top_n]
            subtot_o = sum(v for _, v in top_orig)

            headers = ["Classif.", "País de Origem", "Importações (US$ FOB)", "Participação (%)"]
            rows = []
            chart_items = []

            for idx, (p_code, fob) in enumerate(top_orig, start=1):
                p_name = country_names.get(p_code, f"País {p_code}")
                pct = (fob / tot_imp * 100.0) if tot_imp > 0 else 0.0
                rows.append([
                    f"{idx}º",
                    p_name,
                    fmt_fob_br(fob),
                    f"{fmt_float_br(pct, 2)}%",
                ])
                chart_items.append({
                    "name": p_name,
                    "val": round(fob / 1e6, 2),
                    "pct": pct,
                })

            pct_sub = (subtot_o / tot_imp * 100.0) if tot_imp > 0 else 0.0
            rows.append([
                "-",
                f"Subtotal (Top {len(top_orig)} Países)",
                fmt_fob_br(subtot_o),
                f"{fmt_float_br(pct_sub, 1)}%",
            ])
            rows.append([
                "-",
                f"Total Importado ({uf_name})",
                fmt_fob_br(tot_imp),
                "100,0%",
            ])

            tspec = StyledTableSpec(
                table_id=f"tab_orig_imp_{uf}_top{top_n}",
                title=f"PRINCIPAIS PAÍSES FORNECEDORES — {uf_name.upper()} ({period_label})",
                subtitle="Maiores Mercados de Origem das Importações",
                headers=headers,
                rows=rows,
                footer_row_indices=[len(rows) - 2, len(rows) - 1],
                theme="wine",
                footnote="Fonte: Comex Stat / MDIC — GeoComex QGIS.",
            )
            bundle.tables.append(tspec)

            cpayload = {
                "chart_id": f"chart_orig_imp_{uf}_top{top_n}",
                "type": "ranking_horizontal_bars",
                "title": f"Top {top_n} Mercados de Origem — {uf_name} ({period_label})",
                "subtitle": "Importações em US$ Milhões (FOB)",
                "items": chart_items,
                "color": "#7a1c1c",
                "xlabel": "Importações (US$ Mi FOB)",
                "unit": "FOB_MI",
                "footnote": "Fonte: Comex Stat / MDIC — GeoComex QGIS.",
            }
            bundle.chart_payloads.append(cpayload)

        elif report_key == "mercados_balanca_parceiros":
            # Consolida parceiros que têm ou exportação ou importação
            all_partners = set(res.total_dest_exp.keys()) | set(res.total_orig_imp.keys())
            partner_trade = []
            for p in all_partners:
                e = res.total_dest_exp.get(p, 0.0)
                i = res.total_orig_imp.get(p, 0.0)
                partner_trade.append((p, e, i, e - i, e + i))

            sorted_pt = sorted(partner_trade, key=lambda x: x[4], reverse=True)[:top_n]
            headers = ["País Parceiro", "Exportações (US$)", "Importações (US$)", "Saldo Bilateral (US$)", "Corrente Bilateral (US$)"]
            rows = []
            categories = []
            exp_series = []
            imp_series = []

            for p_code, e, i, s, c in sorted_pt:
                p_name = country_names.get(p_code, f"País {p_code}")
                rows.append([
                    p_name,
                    fmt_fob_br(e),
                    fmt_fob_br(i),
                    fmt_fob_br(s),
                    fmt_fob_br(c),
                ])
                categories.append(p_name)
                exp_series.append(round(e / 1e6, 2))
                imp_series.append(round(i / 1e6, 2))

            tspec = StyledTableSpec(
                table_id=f"tab_balanca_parceiros_{uf}_top{top_n}",
                title=f"BALANÇA COMERCIAL BILATERAL COM PRINCIPAIS PARCEIROS — {uf_name.upper()}",
                subtitle=f"Comércio Internacional com os Top {top_n} Parceiros ({period_label})",
                headers=headers,
                rows=rows,
                var_col_indices=[3],
                theme="navy",
                footnote="Fonte: Comex Stat / MDIC — GeoComex QGIS.",
            )
            bundle.tables.append(tspec)

            cpayload = {
                "chart_id": f"chart_balanca_parceiros_{uf}_top{top_n}",
                "type": "category_grouped_bars",
                "title": f"Balança Bilateral — {uf_name} ({period_label})",
                "subtitle": "Exportações vs. Importações por Parceiro Comercial (US$ Mi)",
                "categories": categories,
                "series_a_label": "Exportações (US$ Mi)",
                "series_a_vals": exp_series,
                "series_a_color": "#0f2c59",
                "series_b_label": "Importações (US$ Mi)",
                "series_b_vals": imp_series,
                "series_b_color": "#7a1c1c",
                "ylabel": "US$ Milhões (FOB)",
                "unit": "FOB_MI",
                "footnote": "Fonte: Comex Stat / MDIC — GeoComex QGIS.",
            }
            bundle.chart_payloads.append(cpayload)

        if custom_title:
            for t in bundle.tables:
                t.title = custom_title.upper()
            for c in bundle.chart_payloads:
                c["title"] = custom_title
        if custom_subtitle:
            for t in bundle.tables:
                t.subtitle = custom_subtitle
            for c in bundle.chart_payloads:
                c["subtitle"] = custom_subtitle

        return bundle
