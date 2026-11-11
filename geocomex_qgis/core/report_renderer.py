# -*- coding: utf-8 -*-
"""
Renderizador de Tabelas Acadêmicas e Gráficos de Alta Resolução (300 DPI)
para o plugin GeoComex (MDIC / Comex Stat).
Gera imagens PNG com padrão visual de publicação científica, tabelas CSV
e relatórios autônomos em HTML.
"""

from __future__ import annotations

import base64
import csv
import html
import os
from typing import Any, Dict, List, Optional, Tuple

from .analytics_engine import AnalyticsReportBundle, StyledTableSpec, fmt_float_br, fmt_fob_br, fmt_int_br


def _load_plotting() -> Tuple[Any, Any, Any]:
    """Importa Matplotlib (modo orientado a objetos Agg, thread-safe) e NumPy sob demanda."""
    try:
        from matplotlib.backends.backend_agg import FigureCanvasAgg
        from matplotlib.figure import Figure
        import numpy as np
    except ImportError as exc:
        raise RuntimeError(
            "Os pacotes 'matplotlib' e 'numpy' são necessários para gerar tabelas e gráficos em PNG. "
            "Instale-os no ambiente Python do QGIS ou utilize a exportação CSV na aba de mapa."
        ) from exc
    return Figure, FigureCanvasAgg, np


THEME_COLORS = {
    "navy": "#0f2c59",
    "wine": "#7a1c1c",
    "green": "#14532d",
    "amber": "#b45309",
    "teal": "#0e7490",
}

SERIES_PALETTE = [
    "#0f2c59",
    "#7a1c1c",
    "#14532d",
    "#b45309",
    "#5b21b6",
    "#0e7490",
    "#d97706",
    "#475569",
    "#2563eb",
    "#dc2626",
]


def fmt_metric(val: float, unit: str = "FOB_MI") -> str:
    """Formata valores numéricos para gráficos conforme a unidade."""
    if unit == "FOB_MI":
        return f"US$ {fmt_float_br(val, 1)} mi"
    if unit == "TONS":
        return f"{fmt_float_br(val, 1)} t"
    if unit == "PCT":
        return f"{fmt_float_br(val, 1)}%"
    if unit == "INT":
        return fmt_int_br(val)
    return fmt_float_br(val, 1)


def render_styled_table_png(table_spec: StyledTableSpec, out_path: str, dpi: int = 240) -> str:
    """
    Renderiza uma StyledTableSpec como imagem PNG de alta resolução:
    - Faixa institucional com o título da tabela;
    - Cabeçalho escuro (#2b3a4a) com texto branco em negrito;
    - Linhas zebradas (#ffffff / #f3f5f8);
    - Colunas de Variação ou Saldo destacadas em verde (+/superávit) e vermelho (-/déficit);
    - Linhas de Subtotal e Total destacadas no rodapé (#dce3ec);
    - Nota de rodapé em itálico.
    """
    n_rows = max(1, len(table_spec.rows))
    n_cols = max(1, len(table_spec.headers))

    fig_w = max(8.8, min(14.5, 2.6 + n_cols * 1.55))
    fig_h = max(3.2, 1.55 + (n_rows + 1) * 0.44)

    Figure, FigureCanvasAgg, _np = _load_plotting()
    fig = Figure(figsize=(fig_w, fig_h), dpi=dpi)
    FigureCanvasAgg(fig)
    ax = fig.add_subplot(111)
    ax.axis("off")
    fig.patch.set_facecolor("#ffffff")

    primary_hex = THEME_COLORS.get(table_spec.theme, "#0f2c59")

    col_widths = []
    for c_idx, h in enumerate(table_spec.headers):
        h_low = h.lower()
        if c_idx == 0 and ("classif" in h_low or h_low == "#"):
            col_widths.append(0.09)
        elif any(k in h_low for k in ("município", "descrição", "país", "produto", "parceiro", "setor", "fator")):
            col_widths.append(0.36)
        else:
            col_widths.append(0.16)

    tot_w = sum(col_widths)
    col_widths = [w / tot_w * 0.96 for w in col_widths]

    fig.text(
        0.5,
        0.93,
        table_spec.title,
        ha="center",
        va="center",
        fontsize=10.2,
        fontweight="bold",
        color="#ffffff",
        bbox=dict(boxstyle="round,pad=0.45", facecolor=primary_hex, edgecolor="none"),
    )

    tbl = ax.table(
        cellText=table_spec.rows,
        colLabels=table_spec.headers,
        colWidths=col_widths,
        loc="center",
        cellLoc="center",
        bbox=[0.02, 0.10, 0.96, 0.76],
    )
    tbl.auto_set_font_size(False)
    tbl.set_fontsize(9.0)

    footer_set = set(table_spec.footer_row_indices)
    var_col_set = set(table_spec.var_col_indices)

    for (r_idx, c_idx), cell in tbl.get_celld().items():
        cell.set_edgecolor("#d1d5db")
        cell.set_linewidth(0.6)

        if r_idx == 0:
            cell.set_facecolor("#2b3a4a")
            cell.get_text().set_color("#ffffff")
            cell.get_text().set_weight("bold")
            cell.get_text().set_fontsize(9.2)
        else:
            data_row_idx = r_idx - 1
            is_footer = data_row_idx in footer_set
            txt_val = table_spec.rows[data_row_idx][c_idx] if c_idx < len(table_spec.rows[data_row_idx]) else ""

            if is_footer:
                cell.set_facecolor("#dce3ec")
                cell.get_text().set_weight("bold")
                cell.get_text().set_color("#111827")
            else:
                cell.set_facecolor("#ffffff" if data_row_idx % 2 == 0 else "#f3f5f8")
                cell.get_text().set_color("#1f2937")

            if (c_idx == 1 and "classif" in table_spec.headers[0].lower()) or (
                c_idx == 0 and "classif" not in table_spec.headers[0].lower()
            ):
                cell.get_text().set_ha("left")
                cell.PAD = 0.04

            if c_idx in var_col_set:
                cell.get_text().set_weight("bold")
                if txt_val.startswith("+") or "superávit" in txt_val.lower() or (txt_val.startswith("US$") and not txt_val.startswith("US$ -")):
                    cell.get_text().set_color("#15803d")
                elif txt_val.startswith("-") or "déficit" in txt_val.lower() or txt_val.startswith("US$ -"):
                    cell.get_text().set_color("#b91c1c")

    if table_spec.footnote:
        fig.text(
            0.03,
            0.03,
            table_spec.footnote,
            ha="left",
            va="center",
            fontsize=8.0,
            style="italic",
            color="#4b5563",
        )

    fig.tight_layout(rect=[0, 0.04, 1, 0.94])
    os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
    fig.savefig(out_path, dpi=dpi, bbox_inches="tight", facecolor="#ffffff")
    fig.clear()
    return out_path


def render_single_chart_payload(payload: Dict[str, Any], out_path: str, dpi: int = 240) -> str:
    """Renderiza qualquer payload analítico em imagem PNG de alta resolução."""
    Figure, FigureCanvasAgg, np = _load_plotting()
    ctype = payload.get("type", "")
    title = payload.get("title", "Gráfico")
    subtitle = payload.get("subtitle", "")
    footnote = payload.get("footnote", "")

    n_items = len(payload.get("items", payload.get("categories", payload.get("labels", []))))
    n_years = len(payload.get("years", []))

    fig_h = 5.2
    if ctype == "ranking_horizontal_bars":
        fig_h = max(4.8, min(10.5, 1.8 + n_items * 0.44))
    elif ctype == "diverging_bars":
        fig_h = max(4.6, min(9.0, 1.8 + n_items * 0.40))
    elif ctype == "donut_chart":
        fig_h = 5.8

    fig = Figure(figsize=(9.6, fig_h), dpi=dpi)
    FigureCanvasAgg(fig)
    ax = fig.add_subplot(111)
    fig.patch.set_facecolor("#ffffff")

    # 1. Balança Comercial Temporal (EXP, IMP e Linha do Saldo)
    if ctype == "trade_balance_evolution":
        years = payload.get("years", [])
        exp_vals = payload.get("exp_vals", [])
        imp_vals = payload.get("imp_vals", [])
        saldo_vals = payload.get("saldo_vals", [])
        x = np.arange(len(years))
        w = 0.36

        bars_exp = ax.bar(x - w / 2, exp_vals, w, label="Exportações (US$ Mi)", color="#0f2c59", alpha=0.92)
        bars_imp = ax.bar(x + w / 2, imp_vals, w, label="Importações (US$ Mi)", color="#7a1c1c", alpha=0.92)
        ax.plot(x, saldo_vals, color="#15803d", marker="o", linewidth=2.4, markersize=7, label="Saldo Comercial (US$ Mi)", zorder=5)

        ax.axhline(0, color="#64748b", linestyle="--", linewidth=1.0, alpha=0.7)
        ax.set_xticks(x)
        ax.set_xticklabels(years, fontsize=9.5, fontweight="bold")
        ax.set_ylabel("US$ Milhões (FOB)", fontsize=9.5, fontweight="bold")

        max_v = max(max(exp_vals, default=10), max(imp_vals, default=10))
        min_v = min(min(saldo_vals, default=0), 0)
        ax.set_ylim(min_v * 1.25 if min_v < 0 else 0, max_v * 1.25)
        ax.legend(fontsize=8.5, loc="upper right")

        for b in bars_exp:
            h = b.get_height()
            if h > 0:
                ax.annotate(fmt_float_br(h, 1), (b.get_x() + b.get_width() / 2, h), xytext=(0, 4), textcoords="offset points", ha="center", fontsize=7.8, fontweight="bold", color="#0f2c59")
        for b in bars_imp:
            h = b.get_height()
            if h > 0:
                ax.annotate(fmt_float_br(h, 1), (b.get_x() + b.get_width() / 2, h), xytext=(0, 4), textcoords="offset points", ha="center", fontsize=7.8, fontweight="bold", color="#7a1c1c")
        for xi, sv in zip(x, saldo_vals):
            col_s = "#15803d" if sv >= 0 else "#b91c1c"
            ax.annotate(f"{sv:+.1f}", (xi, sv), xytext=(0, 6 if sv >= 0 else -12), textcoords="offset points", ha="center", fontsize=8.0, fontweight="bold", color=col_s)

    # 2. Ranking Horizontal de Barras (ou Linhas Multi-Ano)
    elif ctype == "ranking_horizontal_bars":
        raw_items = payload.get("items", [])
        years = payload.get("years", [])
        bar_color = payload.get("color", "#0f2c59")
        unit = payload.get("unit", "FOB_MI")
        xlabel = payload.get("xlabel", "Valor")
        rank_style = payload.get("rank_style", "bars")

        if len(years) >= 2 and rank_style == "lines":
            x = np.arange(len(years))
            max_v = 1.0
            for idx_it, it in enumerate(raw_items[:8]):
                y_series = [float(it.get("by_year", {}).get(yr, 0.0)) for yr in years]
                max_v = max(max_v, max(y_series, default=0.0))
                col_line = SERIES_PALETTE[idx_it % len(SERIES_PALETTE)]
                ax.plot(x, y_series, marker="o", linewidth=2.2, markersize=5.5, label=it["name"], color=col_line)
                if y_series:
                    ax.annotate(fmt_metric(y_series[-1], unit), (x[-1], y_series[-1]), xytext=(5, 0), textcoords="offset points", va="center", fontsize=7.8, fontweight="bold", color=col_line)
            ax.set_xticks(x)
            ax.set_xticklabels(years, fontsize=9.5, fontweight="bold")
            ax.set_ylabel(xlabel, fontsize=9.5)
            ax.set_ylim(0, max_v * 1.25)
            ax.legend(fontsize=8.0, loc="upper left", bbox_to_anchor=(1.01, 1.0))
        else:
            items = list(reversed(raw_items))
            names = [it["name"] for it in items]
            vals = [float(it["val"]) for it in items]
            pcts = [float(it.get("pct", 0.0)) for it in items]

            y_pos = np.arange(len(names))
            bars = ax.barh(y_pos, vals, height=0.62, color=bar_color, alpha=0.90)
            ax.set_yticks(y_pos)
            ax.set_yticklabels(names, fontsize=8.6, fontweight="bold")
            ax.set_xlabel(xlabel, fontsize=9.5)
            max_x = max(vals, default=10.0)
            ax.set_xlim(0, max_x * 1.28)

            for b, v, p in zip(bars, vals, pcts):
                w_bar = b.get_width()
                lbl = f"{fmt_metric(v, unit)} ({fmt_float_br(p, 1)}%)" if p > 0 else fmt_metric(v, unit)
                ax.annotate(
                    lbl,
                    (w_bar, b.get_y() + b.get_height() / 2),
                    xytext=(5, 0),
                    textcoords="offset points",
                    ha="left",
                    va="center",
                    fontsize=8.0,
                    fontweight="bold",
                    color=bar_color,
                )

    # 3. Barras Divergentes (Superávit / Déficit)
    elif ctype == "diverging_bars":
        raw_cats = payload.get("categories", [])
        raw_vals = [float(v) for v in payload.get("values", [])]
        cats = list(reversed(raw_cats))
        vals = list(reversed(raw_vals))
        y_pos = np.arange(len(cats))
        colors = ["#15803d" if v >= 0 else "#b91c1c" for v in vals]

        bars = ax.barh(y_pos, vals, height=0.60, color=colors, alpha=0.90)
        ax.axvline(0, color="#1e293b", linewidth=1.2)
        ax.set_yticks(y_pos)
        ax.set_yticklabels(cats, fontsize=8.5, fontweight="bold")
        ax.set_xlabel(payload.get("xlabel", "US$ Milhões"), fontsize=9.5)

        max_abs = max([abs(v) for v in vals] + [10.0])
        ax.set_xlim(-max_abs * 1.30, max_abs * 1.30)

        for b, v in zip(bars, vals):
            w_bar = b.get_width()
            col = "#15803d" if v >= 0 else "#b91c1c"
            sign = "+" if v >= 0 else ""
            lbl = f"{sign}{fmt_float_br(v, 1)} mi"
            x_ann = w_bar + (max_abs * 0.02 if v >= 0 else -max_abs * 0.02)
            ha = "left" if v >= 0 else "right"
            ax.annotate(
                lbl,
                (x_ann, b.get_y() + b.get_height() / 2),
                ha=ha,
                va="center",
                fontsize=8.0,
                fontweight="bold",
                color=col,
            )

    # 4. Gráfico de Rosca (Donut Chart)
    elif ctype == "donut_chart":
        labels = payload.get("labels", [])
        vals = [float(v) for v in payload.get("values", [])]
        tot = sum(vals)
        if tot <= 0:
            ax.axis("off")
            ax.text(0.5, 0.5, "Sem valores positivos para o período selecionado.", ha="center", va="center", fontsize=10.0, color="#64748b")
        else:
            colors = SERIES_PALETTE[:len(labels)]

            wedges, _texts, autotexts = ax.pie(
                vals,
                labels=None,
                autopct=lambda pct: f"{pct:.1f}%" if pct >= 3.5 else "",
                pctdistance=0.75,
                startangle=140,
                colors=colors,
                wedgeprops=dict(width=0.45, edgecolor="#ffffff", linewidth=2),
            )
            for at in autotexts:
                at.set_fontsize(8.2)
                at.set_weight("bold")
                at.set_color("#ffffff")

            center_text = payload.get("center_text", "")
            if center_text:
                ax.text(
                    0,
                    0,
                    f"Total\n{center_text}",
                    ha="center",
                    va="center",
                    fontsize=11.0,
                    fontweight="bold",
                    color="#0f2c59",
                )

            leg_labels = [f"{lbl} ({fmt_metric(v, payload.get('unit', 'FOB_MI'))})" for lbl, v in zip(labels, vals)]
            ax.legend(
                wedges,
                leg_labels,
                title="Categorias",
                loc="center left",
                bbox_to_anchor=(1.02, 0.5),
                fontsize=8.3,
                frameon=False,
            )

    # 5. Série Temporal de Barras Única com Variação Passo a Passo
    elif ctype == "temporal_series_bars":
        years = payload.get("years", [])
        vals = [float(v) for v in payload.get("values", [])]
        step_pcts = payload.get("step_pcts", [])
        bar_color = payload.get("color", "#0f2c59")
        unit = payload.get("unit", "FOB_MI")
        ylabel = payload.get("ylabel", "Valor (US$ Mi)")

        x = np.arange(len(years))
        w = 0.44 if len(years) > 1 else 0.30
        bars = ax.bar(x, vals, width=w, color=bar_color, alpha=0.90)
        if len(years) >= 2:
            ax.plot(x, vals, color="#7a1c1c", marker="o", linewidth=2.2, markersize=6.5, zorder=4)
        ax.set_xticks(x)
        ax.set_xticklabels(years, fontsize=9.8, fontweight="bold")
        ax.set_ylabel(ylabel, fontsize=9.5, fontweight="bold")
        ax.set_ylim(0, max(vals, default=10.0) * 1.26)

        for i, (b, v) in enumerate(zip(bars, vals)):
            lbl = fmt_metric(v, unit)
            if i < len(step_pcts) and step_pcts[i]:
                lbl += f"\n({step_pcts[i]})"
            ax.annotate(
                lbl,
                (b.get_x() + b.get_width() / 2, v),
                xytext=(0, 6),
                textcoords="offset points",
                ha="center",
                va="bottom",
                fontsize=8.5,
                fontweight="bold",
                color=bar_color,
            )

    # 6. Barras Agrupadas por Categoria (EXP vs IMP Bilateral ou Volume)
    elif ctype == "category_grouped_bars":
        cats = payload.get("categories", [])
        a_vals = [float(v) for v in payload.get("series_a_vals", [])]
        b_vals = [float(v) for v in payload.get("series_b_vals", [])]
        a_lbl = payload.get("series_a_label", "Série A")
        b_lbl = payload.get("series_b_label", "Série B")
        a_col = payload.get("series_a_color", "#0f2c59")
        b_col = payload.get("series_b_color", "#7a1c1c")
        unit = payload.get("unit", "FOB_MI")
        ylabel = payload.get("ylabel", "Valor")

        x = np.arange(len(cats))
        w = 0.38
        r1 = ax.bar(x - w / 2, a_vals, w, label=a_lbl, color=a_col, alpha=0.92)
        r2 = ax.bar(x + w / 2, b_vals, w, label=b_lbl, color=b_col, alpha=0.92)
        ax.set_xticks(x)
        rot = 22 if len(cats) >= 5 else 0
        ax.set_xticklabels(cats, rotation=rot, ha="right" if rot else "center", fontsize=8.4, fontweight="bold")
        ax.set_ylabel(ylabel, fontsize=9.5)
        max_y = max(max(a_vals, default=10), max(b_vals, default=10))
        ax.set_ylim(0, max_y * 1.25)
        ax.legend(fontsize=8.5)

        for r in r1:
            h = r.get_height()
            if h > 0:
                ax.annotate(fmt_metric(h, unit), (r.get_x() + r.get_width() / 2, h), xytext=(0, 3), textcoords="offset points", ha="center", fontsize=7.6, fontweight="bold", color=a_col)
        for r in r2:
            h = r.get_height()
            if h > 0:
                ax.annotate(fmt_metric(h, unit), (r.get_x() + r.get_width() / 2, h), xytext=(0, 3), textcoords="offset points", ha="center", fontsize=7.6, fontweight="bold", color=b_col)

    ax.set_title(f"{title}\n{subtitle}" if subtitle else title, fontsize=10.4, fontweight="bold", pad=10)
    if ctype != "donut_chart":
        if ctype not in ("diverging_bars", "ranking_horizontal_bars"):
            ax.grid(axis="y", linestyle=":", alpha=0.5)
        ax.spines["top"].set_visible(False)
        ax.spines["right"].set_visible(False)

    if footnote:
        fig.text(0.02, 0.01, footnote, ha="left", va="bottom", fontsize=7.8, style="italic", color="#4b5563")

    fig.tight_layout(rect=[0, 0.03 if footnote else 0, 1, 1])
    os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
    fig.savefig(out_path, dpi=dpi, bbox_inches="tight", facecolor="#ffffff")
    fig.clear()
    return out_path


def export_full_report_bundle(
    bundle: AnalyticsReportBundle,
    output_dir: str,
    include_tables: bool = True,
    include_charts: bool = True,
    include_html: bool = False,
) -> Dict[str, Any]:
    """
    Exporta na pasta output_dir os itens solicitados:
    - Tabelas em .PNG e .CSV
    - Gráficos em .PNG
    - Relatório .HTML opcional
    """
    os.makedirs(output_dir, exist_ok=True)
    table_pngs: List[Tuple[str, str]] = []
    csv_files: List[str] = []
    chart_pngs: List[Tuple[str, str]] = []

    if include_tables:
        for tspec in bundle.tables:
            png_path = os.path.join(output_dir, f"{tspec.table_id}.png")
            render_styled_table_png(tspec, png_path)
            table_pngs.append((tspec.subtitle or tspec.title, png_path))

            csv_path = os.path.join(output_dir, f"{tspec.table_id}.csv")
            with open(csv_path, "w", encoding="utf-8-sig", newline="") as cf:
                writer = csv.writer(cf, delimiter=";")
                writer.writerow([tspec.title])
                writer.writerow(tspec.headers)
                for row in tspec.rows:
                    writer.writerow(row)
                if tspec.footnote:
                    writer.writerow([tspec.footnote])
            csv_files.append(csv_path)

    if include_charts:
        for cpayload in bundle.chart_payloads:
            cpath = os.path.join(output_dir, f"{cpayload['chart_id']}.png")
            render_single_chart_payload(cpayload, cpath)
            chart_pngs.append((cpayload.get("title", cpayload["chart_id"]), cpath))

    html_path: Optional[str] = None
    html_str = ""
    if include_html:
        y_tag = bundle.years_asc[0] if len(bundle.years_asc) == 1 else f"{bundle.years_asc[0]}_{bundle.years_asc[-1]}"
        html_path = os.path.join(output_dir, f"Relatorio_GeoComex_{bundle.uf}_{y_tag}.html")
        html_str = build_html_report(bundle, table_pngs, chart_pngs)
        with open(html_path, "w", encoding="utf-8") as hf:
            hf.write(html_str)

    return {
        "output_dir": output_dir,
        "table_pngs": table_pngs,
        "chart_pngs": chart_pngs,
        "csv_files": csv_files,
        "html_path": html_path,
        "html_content": html_str,
    }


def _img_to_base64_uri(img_path: str) -> str:
    if not os.path.exists(img_path):
        return ""
    with open(img_path, "rb") as f:
        b64 = base64.b64encode(f.read()).decode("ascii")
    return f"data:image/png;base64,{b64}"


def _esc(val: Any) -> str:
    return html.escape(str(val or ""), quote=True)


def build_html_report(
    bundle: AnalyticsReportBundle,
    table_pngs: List[Tuple[str, str]],
    chart_pngs: List[Tuple[str, str]],
) -> str:
    """Gera documento HTML autônomo e responsivo com KPIs, tabelas e gráficos integrados."""
    kpi_cards_html = ""
    if bundle.kpis:
        cards = ""
        for k in bundle.kpis:
            k_color = _esc(k.get("color", "#0f2c59"))
            cards += f"""
            <div style="flex:1; min-width:200px; background:#ffffff; border-top:5px solid {k_color}; border-radius:6px; padding:12px 14px; box-shadow:0 1px 4px rgba(0,0,0,0.1);">
                <div style="font-size:22px; font-weight:bold; color:{k_color};">{_esc(k.get("value", ""))}</div>
                <div style="font-size:12px; font-weight:bold; color:#111827; margin-top:4px;">{_esc(k.get("title", ""))}</div>
                <div style="font-size:11px; color:#4b5563; margin-top:4px;">{_esc(k.get("sub", ""))}</div>
            </div>
            """
        kpi_cards_html = f"<div style='display:flex; gap:12px; flex-wrap:wrap; margin-bottom:20px;'>{cards}</div>"

    tables_html = ""
    if table_pngs or bundle.tables:
        for tspec in bundle.tables:
            primary_hex = THEME_COLORS.get(tspec.theme, "#0f2c59")
            ths = "".join(
                f"<th style='background:#2b3a4a; color:#ffffff; padding:8px 10px; font-size:12px; border:1px solid #cbd5e1;'>{_esc(h)}</th>"
                for h in tspec.headers
            )
            trs = ""
            footer_set = set(tspec.footer_row_indices)
            var_set = set(tspec.var_col_indices)
            for r_idx, row in enumerate(tspec.rows):
                bg = "#dce3ec" if r_idx in footer_set else ("#ffffff" if r_idx % 2 == 0 else "#f8fafc")
                fw = "bold" if r_idx in footer_set else "normal"
                tds = ""
                for c_idx, val in enumerate(row):
                    val_str = str(val)
                    color = "#111827"
                    cell_fw = fw
                    if c_idx in var_set:
                        cell_fw = "bold"
                        if val_str.startswith("+") or "superávit" in val_str.lower() or (val_str.startswith("US$") and not val_str.startswith("US$ -")):
                            color = "#15803d"
                        elif val_str.startswith("-") or "déficit" in val_str.lower() or val_str.startswith("US$ -"):
                            color = "#b91c1c"
                    align = "left" if c_idx in (0, 1) and not val_str.endswith("%") else "center"
                    tds += f"<td style='background:{bg}; color:{color}; font-weight:{cell_fw}; text-align:{align}; padding:6px 10px; font-size:12px; border:1px solid #e2e8f0;'>{_esc(val_str)}</td>"
                trs += f"<tr>{tds}</tr>"

            fn_html = f"<div style='font-size:11px; color:#4b5563; font-style:italic; margin-top:5px;'>{_esc(tspec.footnote)}</div>" if tspec.footnote else ""
            tables_html += f"""
            <div style="margin-bottom:24px; background:#ffffff; padding:14px; border-radius:6px; box-shadow:0 1px 3px rgba(0,0,0,0.08);">
                <div style="background:{primary_hex}; color:#ffffff; font-weight:bold; font-size:13px; padding:8px 12px; border-radius:4px; text-align:center;">
                    {_esc(tspec.title)}
                </div>
                <table style="width:100%; border-collapse:collapse; margin-top:6px;">
                    <thead><tr>{ths}</tr></thead>
                    <tbody>{trs}</tbody>
                </table>
                {fn_html}
            </div>
            """

    charts_html = ""
    for ctitle, cpath in chart_pngs:
        uri = _img_to_base64_uri(cpath)
        if uri:
            charts_html += f"""
            <div style="margin-bottom:24px; background:#ffffff; padding:14px; border-radius:6px; box-shadow:0 1px 3px rgba(0,0,0,0.08); text-align:center;">
                <div style="font-weight:bold; font-size:13px; color:#0f2c59; margin-bottom:8px;">{_esc(ctitle)}</div>
                <img src="{uri}" style="max-width:100%; height:auto; border:1px solid #e5e7eb; border-radius:4px;" />
            </div>
            """

    period_lbl = bundle.years_asc[0] if len(bundle.years_asc) == 1 else f"{bundle.years_asc[0]} a {bundle.years_asc[-1]}"
    return f"""<!DOCTYPE html>
<html lang="pt-BR">
<head>
<meta charset="utf-8" />
<title>Relatório GeoComex — {_esc(bundle.uf_name)} ({_esc(period_lbl)})</title>
</head>
<body style="font-family:Segoe UI, Arial, sans-serif; background:#f1f5f9; color:#1f2937; margin:0; padding:18px;">
    <div style="background:#0f2c59; color:#ffffff; padding:16px 20px; border-radius:8px; margin-bottom:18px;">
        <h2 style="margin:0; font-size:18px;">RELATÓRIO GEOCOMEX — {_esc(bundle.uf_name.upper())} ({_esc(period_lbl)})</h2>
        <div style="font-size:13px; color:#dbeafe; margin-top:4px;">
            Filtro de Pauta: <b>{_esc(bundle.filter_label)}</b> | Fonte: MDIC / SECEX — Comex Stat
        </div>
    </div>
    {kpi_cards_html}
    {tables_html}
    {charts_html}
</body>
</html>
"""
