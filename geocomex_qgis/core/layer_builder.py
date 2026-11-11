# -*- coding: utf-8 -*-
"""
Construtor de camadas e simbologias temáticas do GeoComex (QGIS 3 / QGIS 4).
"""

import colorsys
import logging
import os
from typing import Dict, List, Optional

from qgis.core import (
    QgsCategorizedSymbolRenderer,
    QgsFeature,
    QgsFeatureRequest,
    QgsField,
    QgsFields,
    QgsFillSymbol,
    QgsGraduatedSymbolRenderer,
    QgsMarkerSymbol,
    QgsRendererCategory,
    QgsRendererRange,
    QgsSimpleFillSymbolLayer,
    QgsSingleSymbolRenderer,
    QgsVectorLayer,
)
from qgis.PyQt.QtGui import QColor

try:
    from qgis.PyQt.QtCore import QMetaType
    _HAS_QMETATYPE = hasattr(QMetaType, "Type")
except ImportError:
    _HAS_QMETATYPE = False
from qgis.PyQt.QtCore import QVariant

from .comex_client import ComexResult
from .ibge_api import IbgeMalhasClient
from .municipality_mapper import MunicipalityMapper

LOGGER = logging.getLogger("GeoComex")

PALETTES = {
    "blue": ["#eff6ff", "#bfdbfe", "#60a5fa", "#2563eb", "#1e3a8a"],
    "green": ["#edf8e9", "#bae4b3", "#74c476", "#31a354", "#006d2c"],
    "amber": ["#fffbeb", "#fde68a", "#f59e0b", "#d97706", "#92400e"],
    "ruby": ["#fee5d9", "#fcae91", "#fb6a4a", "#de2d26", "#a50f15"],
    "purple": ["#f5f3ff", "#ddd6fe", "#a78bfa", "#7c3aed", "#4c1d95"],
    "teal": ["#e0f2fe", "#7dd3fc", "#0284c7", "#0369a1", "#082f49"],
    "coral": ["#ffffb2", "#fecc5c", "#fd8d3c", "#f03b20", "#bd0026"],
    "gray": ["#f8fafc", "#cbd5e1", "#94a3b8", "#475569", "#0f172a"],
}

CIRCLE_PALETTES = {
    "blue": ["37,99,235,160", "29,78,216,180", "30,64,175,200", "30,58,138,220", "15,23,42,235"],
    "green": ["22,163,74,160", "21,128,61,180", "22,101,52,200", "20,83,45,220", "6,78,59,235"],
    "amber": ["245,158,11,165", "217,119,6,185", "180,83,9,205", "146,64,14,225", "120,53,15,240"],
    "ruby": ["239,68,68,160", "220,38,38,180", "185,28,28,200", "153,27,27,220", "127,29,29,235"],
    "purple": ["147,51,234,160", "126,34,206,180", "107,33,168,200", "88,28,135,220", "59,7,100,235"],
    "teal": ["14,165,233,160", "2,132,199,180", "3,105,161,200", "7,89,133,220", "8,47,73,235"],
    "coral": ["245,158,11,160", "234,88,12,180", "225,29,72,200", "190,18,60,220", "136,19,55,235"],
    "gray": ["100,116,139,160", "71,85,105,180", "51,65,85,200", "30,41,59,220", "15,23,42,235"],
}


def _qgs_field(name: str, ftype: str) -> QgsField:
    if _HAS_QMETATYPE:
        t = {"int": QMetaType.Type.LongLong, "float": QMetaType.Type.Double}.get(ftype, QMetaType.Type.QString)
    else:
        t = {"int": QVariant.LongLong, "float": QVariant.Double}.get(ftype, QVariant.String)
    return QgsField(name, t)


def _fmt_usd(v: float) -> str:
    a = abs(v)
    if a >= 1e9:
        s = f"US$ {v / 1e9:,.2f} bi"
    elif a >= 1e6:
        s = f"US$ {v / 1e6:,.1f} mi"
    elif a >= 1e3:
        s = f"US$ {v / 1e3:,.0f} mil"
    else:
        s = f"US$ {v:,.0f}"
    return s.replace(",", "X").replace(".", ",").replace("X", ".")


def _fmt_weight(v: float) -> str:
    """Formata peso líquido (em kg ou toneladas)."""
    a = abs(v)
    if a >= 1e9:
        s = f"{v / 1e9:,.2f} mi t"
    elif a >= 1e6:
        s = f"{v / 1e6:,.1f} mil t"
    elif a >= 1e3:
        s = f"{v / 1e3:,.1f} t"
    else:
        s = f"{v:,.0f} kg"
    s = s.replace(".0 ", " ")
    return s.replace(",", "X").replace(".", ",").replace("X", ".")


def _fmt_value(v: float, field_name: str = "") -> str:
    """Formata valor com a unidade apropriada (US$ ou peso em kg/t)."""
    if "KG" in field_name.upper():
        return _fmt_weight(v)
    return _fmt_usd(v)


def _quantile_breaks(vals: List[float], k: int) -> List[float]:
    vals = sorted(vals)
    lo, hi = vals[0], vals[-1]
    if hi <= lo:
        hi = lo + 1.0
    breaks = [lo]
    for i in range(1, k):
        b = vals[int(round(i / k * (len(vals) - 1)))]
        if b <= breaks[-1]:
            b = breaks[-1] + (hi - lo) / k
        breaks.append(min(hi, b))
    breaks.append(hi)
    return breaks


def _field_values(layer: QgsVectorLayer, field_name: str, positive_only: bool = False) -> List[float]:
    idx = layer.fields().indexFromName(field_name)
    out: List[float] = []
    if idx < 0:
        return out
    for feat in layer.getFeatures():
        v = feat[idx]
        if v is None:
            continue
        try:
            fv = float(v)
        except (TypeError, ValueError):
            continue
        if positive_only and fv <= 0:
            continue
        out.append(fv)
    return out


class GeoComexLayerBuilder:
    """Constrói camadas municipais a partir do resultado agregado do Comex Stat."""

    @classmethod
    def build_layer(
        cls,
        result: ComexResult,
        layer_name: str,
        geojson_path: Optional[str] = None,
        source_layer: Optional[QgsVectorLayer] = None,
        ibge_field: str = "codarea",
    ) -> QgsVectorLayer:
        if source_layer is None:
            if not geojson_path:
                geojson_path = IbgeMalhasClient().fetch_geojson_for_ufs(result.detected_ufs)
            source_layer = QgsVectorLayer(geojson_path, "ibge_malha_temp", "ogr")
            if not source_layer.isValid():
                try:
                    os.remove(geojson_path)
                except OSError as exc:
                    LOGGER.debug("Não foi possível remover cache inválido %s: %s", geojson_path, exc)
                raise RuntimeError("Falha ao carregar a malha do IBGE (cache inválido removido). Execute novamente.")
            ibge_field = "codarea"

        crs = source_layer.crs().authid() or "EPSG:4674"
        mem = QgsVectorLayer(f"MultiPolygon?crs={crs}", layer_name, "memory")
        prov = mem.dataProvider()
        fields = QgsFields()
        for name, ftype in result.field_specs:
            fields.append(_qgs_field(name, ftype))
        prov.addAttributes(fields.toList())
        mem.updateFields()

        mapper = MunicipalityMapper.instance()
        by_code = {r["CD_MUN_IBGE"]: r for r in result.records}
        ufs = set(result.query.ufs) if result.query.ufs else None
        feats: List[QgsFeature] = []
        for src in source_layer.getFeatures():
            code = mapper.format_ibge_code(src[ibge_field])
            info = mapper.by_ibge.get(code, {})
            if ufs is not None and info.get("uf") and info.get("uf") not in ufs:
                continue
            rec = by_code.get(code)
            attrs = []
            for name, ftype in result.field_specs:
                if rec is not None:
                    attrs.append(rec.get(name))
                elif name == "CD_MUN_IBGE":
                    attrs.append(code)
                elif name == "NM_MUN":
                    attrs.append(info.get("nome", ""))
                elif name == "SG_UF":
                    attrs.append(info.get("uf", ""))
                elif ftype in ("float", "int"):
                    attrs.append(0)
                else:
                    attrs.append("")
            f = QgsFeature(mem.fields())
            f.setGeometry(src.geometry())
            f.setAttributes(attrs)
            feats.append(f)
        prov.addFeatures(feats)
        mem.updateExtents()
        return mem

    # ------------------------------------------------------------------ simbologias
    @classmethod
    def apply_graduated(cls, layer: QgsVectorLayer, field_name: str, scheme: str = "blue") -> None:
        vals = _field_values(layer, field_name, positive_only=True)
        colors = PALETTES.get(scheme, PALETTES["blue"])
        ranges: List[QgsRendererRange] = []
        zero_sym = QgsFillSymbol.createSimple({"color": "#f1f5f9", "outline_color": "#94a3b8", "outline_width": "0.15"})
        ranges.append(QgsRendererRange(-1e18, 0.0, zero_sym, "Sem registro"))
        if vals:
            k = min(5, len(vals))
            br = _quantile_breaks(vals, k)
            for i in range(k):
                sym = QgsFillSymbol.createSimple({"color": colors[i], "outline_color": "#475569", "outline_width": "0.15"})
                lo = br[i] if i else 1e-9
                ranges.append(QgsRendererRange(lo, br[i + 1], sym, f"{_fmt_value(br[i], field_name)} a {_fmt_value(br[i + 1], field_name)}"))
        layer.setRenderer(QgsGraduatedSymbolRenderer(field_name, ranges))
        layer.triggerRepaint()

    @classmethod
    def apply_balance(cls, layer: QgsVectorLayer, field_name: str = "SALDO_FOB") -> None:
        """Mapa bipolar do saldo comercial: déficit (vermelho) x superávit (verde)."""
        vals = _field_values(layer, field_name)
        neg = sorted(-v for v in vals if v < 0)
        pos = sorted(v for v in vals if v > 0)

        def _mid(seq: List[float]) -> float:
            return seq[len(seq) // 2] if seq else 1.0

        n_mid, p_mid = _mid(neg), _mid(pos)
        steps = [
            (-1e18, -n_mid, "#b91c1c", f"Déficit acima de {_fmt_usd(n_mid)}"),
            (-n_mid, -1e-9, "#fca5a5", f"Déficit até {_fmt_usd(n_mid)}"),
            (-1e-9, 1e-9, "#f1f5f9", "Sem comércio / equilíbrio"),
            (1e-9, p_mid, "#86efac", f"Superávit até {_fmt_usd(p_mid)}"),
            (p_mid, 1e18, "#15803d", f"Superávit acima de {_fmt_usd(p_mid)}"),
        ]
        ranges = [
            QgsRendererRange(lo, hi, QgsFillSymbol.createSimple({"color": c, "outline_color": "#475569", "outline_width": "0.15"}), lbl)
            for lo, hi, c, lbl in steps
        ]
        layer.setRenderer(QgsGraduatedSymbolRenderer(field_name, ranges))
        layer.triggerRepaint()

    @classmethod
    def apply_categorized(cls, layer: QgsVectorLayer, field_name: str, max_classes: int = 12) -> None:
        """Mapa categorizado (produto principal / país principal). Classes raras vão para 'Outros'."""
        idx = layer.fields().indexFromName(field_name)
        counts: Dict[str, int] = {}
        for feat in layer.getFeatures():
            v = str(feat[idx] or "").strip()
            if v:
                counts[v] = counts.get(v, 0) + 1
        ordered = sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))
        cats: List[QgsRendererCategory] = []
        for i, (val, n) in enumerate(ordered[:max_classes]):
            r, g, b = colorsys.hls_to_rgb((i * 0.618033988749895) % 1.0, 0.52, 0.68)
            color = QColor(int(r * 255), int(g * 255), int(b * 255)).name()
            sym = QgsFillSymbol.createSimple({"color": color, "outline_color": "#334155", "outline_width": "0.15"})
            label = val if len(val) <= 60 else val[:57] + "..."
            cats.append(QgsRendererCategory(val, sym, f"{label} ({n} mun.)"))
        rest = sum(n for _, n in ordered[max_classes:])
        # No QGIS, a categoria de valor vazio funciona como "todos os outros valores"
        rest_label = f"Outros ({rest} mun.) / sem registro" if rest else "Sem registro"
        cats.append(QgsRendererCategory("", QgsFillSymbol.createSimple({"color": "#e2e8f0", "outline_color": "#94a3b8", "outline_width": "0.15"}), rest_label))
        layer.setRenderer(QgsCategorizedSymbolRenderer(field_name, cats))
        layer.triggerRepaint()

    @classmethod
    def apply_base_polygon(cls, layer: QgsVectorLayer) -> None:
        sym = QgsFillSymbol()
        bg = QgsSimpleFillSymbolLayer()
        bg.setFillColor(QColor("#f8fafc"))
        bg.setStrokeColor(QColor("#cbd5e1"))
        bg.setStrokeWidth(0.18)
        sym.changeSymbolLayer(0, bg)
        layer.setRenderer(QgsSingleSymbolRenderer(sym))
        layer.triggerRepaint()

    @classmethod
    def build_centroid_points(cls, poly_layer: QgsVectorLayer, field_name: str, layer_name: str) -> QgsVectorLayer:
        """Um ponto por município (maior parte em multipolígonos) apenas onde o valor > 0."""
        crs = poly_layer.crs().authid() or "EPSG:4674"
        pts = QgsVectorLayer(f"Point?crs={crs}", layer_name, "memory")
        prov = pts.dataProvider()
        prov.addAttributes(poly_layer.fields().toList())
        pts.updateFields()
        idx = poly_layer.fields().indexFromName(field_name)
        out: List[QgsFeature] = []
        for feat in poly_layer.getFeatures():
            try:
                if float(feat[idx] or 0) <= 0:
                    continue
            except (TypeError, ValueError):
                continue
            geom = feat.geometry()
            if geom is None or geom.isEmpty():
                continue
            if geom.isMultipart():
                parts = geom.asGeometryCollection()
                geom = max(parts, key=lambda g: g.area()) if parts else geom
            pf = QgsFeature(pts.fields())
            pf.setGeometry(geom.pointOnSurface())
            pf.setAttributes(feat.attributes())
            out.append(pf)
        prov.addFeatures(out)
        pts.updateExtents()
        return pts

    @classmethod
    def apply_proportional_circles(cls, pt_layer: QgsVectorLayer, field_name: str, scheme: str = "blue") -> None:
        vals = _field_values(pt_layer, field_name, positive_only=True)
        if not vals:
            return
        colors = CIRCLE_PALETTES.get(scheme, CIRCLE_PALETTES["blue"])
        sizes = [3.5, 6.5, 10.5, 15.0, 21.0]
        k = min(5, len(vals))
        br = _quantile_breaks(vals, k)
        ranges: List[QgsRendererRange] = []
        for i in range(k):
            sym = QgsMarkerSymbol.createSimple({
                "name": "circle", "color": colors[i], "outline_color": "#ffffff",
                "outline_width": "0.35", "size": str(sizes[i]),
            })
            ranges.append(QgsRendererRange(br[i], br[i + 1], sym, f"{_fmt_value(br[i], field_name)} a {_fmt_value(br[i + 1], field_name)}"))
        renderer = QgsGraduatedSymbolRenderer(field_name, ranges)
        renderer.setOrderBy(QgsFeatureRequest.OrderBy([QgsFeatureRequest.OrderByClause(field_name, False)]))
        renderer.setOrderByEnabled(True)
        pt_layer.setRenderer(renderer)
        pt_layer.triggerRepaint()
