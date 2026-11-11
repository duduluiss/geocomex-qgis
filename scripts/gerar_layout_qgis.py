# -*- coding: utf-8 -*-
"""
Script de Automação de Layouts Temáticos para o Console Python do QGIS.

Como usar no QGIS:
  1. No QGIS, selecione a camada que deseja mapear (ex: GeoComex_SC_EXP_FOB_2024).
  2. Abra o Console Python pressionando: Ctrl + Alt + P
  3. Cole este código e pressione Enter (ou abra este arquivo no editor do console e clique no Play).
  4. O compositor de impressão se abrirá imediatamente com o mapa, legenda, escala e norte configurados!
"""

from qgis.core import (
    QgsProject,
    QgsPrintLayout,
    QgsLayoutItemMap,
    QgsLayoutItemLegend,
    QgsLayoutItemScaleBar,
    QgsLayoutItemPicture,
    QgsLayoutItemLabel,
    QgsLayoutSize,
    QgsLayoutPoint,
    QgsUnitTypes,
)
from qgis.utils import iface

# ---------------------------------------------------------------------------
# CONFIGURAÇÃO: escolha "horizontal" ou "vertical"
# ---------------------------------------------------------------------------
ORIENTACAO = "horizontal"  # ou "vertical"


def criar_layout_automatico(orientacao="horizontal"):
    layer = iface.activeLayer()
    if not layer:
        iface.messageBar().pushWarning("GeoComex Layout", "Por favor, selecione uma camada no painel antes de gerar o layout.")
        return

    project = QgsProject.instance()
    layout_name = f"Mapa_{layer.name()}"

    # Remove layout anterior com o mesmo nome se existir
    manager = project.layoutManager()
    existente = manager.layoutByName(layout_name)
    if existente:
        manager.removeLayout(existente)

    layout = QgsPrintLayout(project)
    layout.initializeDefaults()
    layout.setName(layout_name)

    is_landscape = orientacao.lower() == "horizontal"
    page_w, page_h = (297, 210) if is_landscape else (210, 297)

    layout_mm = getattr(getattr(QgsUnitTypes, "LayoutUnit", QgsUnitTypes), "LayoutMillimeters")
    dist_km = getattr(getattr(QgsUnitTypes, "DistanceUnit", QgsUnitTypes), "DistanceKilometers")

    page = layout.pageCollection().page(0)
    page.setPageSize(QgsLayoutSize(page_w, page_h, layout_mm))

    # Extensão com respiro de 6%
    ext = layer.extent()
    ext.scale(1.06)

    # Identifica título e subtítulo amigáveis a partir do nome da camada
    partes = layer.name().split("_")
    uf = partes[1] if len(partes) > 1 and len(partes[1]) == 2 else "Brasil"
    variavel = partes[2] if len(partes) > 2 else "Comércio Exterior"
    ano = partes[3] if len(partes) > 3 and partes[3].isdigit() else ""
    extra = " | ".join(partes[4:]) if len(partes) > 4 else ""

    var_labels = {
        "EXP_FOB": "Exportações (US$ FOB)",
        "IMP_FOB": "Importações (US$ FOB)",
        "CORRENTE": "Corrente de Comércio (US$ FOB)",
        "SALDO_FOB": "Saldo da Balança Comercial (US$ FOB)",
        "EXP_KG": "Exportações em Peso (kg líquido)",
        "IMP_KG": "Importações em Peso (kg líquido)",
        "PROD_PRINC": "Produto Principal Exportado (SH4)",
        "DEST_PRINC": "Principal País de Destino",
        "ORIG_PRINC": "Principal País de Origem",
    }
    var_nome = var_labels.get(variavel, variavel)
    sub = f"Recorte: {uf} | Período: {ano}" if ano else f"Recorte: {uf}"
    if extra:
        sub += f" | {extra}"

    if is_landscape:
        # 1. Mapa Principal
        map_item = QgsLayoutItemMap(layout)
        map_item.attemptMove(QgsLayoutPoint(8, 22, layout_mm))
        map_item.attemptResize(QgsLayoutSize(200, 172, layout_mm))
        map_item.setExtent(ext)
        map_item.setFrameEnabled(True)
        layout.addLayoutItem(map_item)

        # 2. Cabeçalho / Título
        title = QgsLayoutItemLabel(layout)
        title.setText(f"{var_nome.upper()}\n{sub}")
        title.attemptMove(QgsLayoutPoint(8, 6, layout_mm))
        title.attemptResize(QgsLayoutSize(200, 14, layout_mm))
        layout.addLayoutItem(title)

        # 3. Legenda (com filtro do mapa ativo)
        leg = QgsLayoutItemLegend(layout)
        leg.setTitle("LEGENDA")
        leg.setLinkedMap(map_item)
        leg.setLegendFilterByMapEnabled(True)
        leg.attemptMove(QgsLayoutPoint(212, 22, layout_mm))
        leg.attemptResize(QgsLayoutSize(77, 108, layout_mm))
        leg.setFrameEnabled(True)
        layout.addLayoutItem(leg)

        # 4. Barra de Escala
        scale = QgsLayoutItemScaleBar(layout)
        scale.setStyle("Single Box")
        scale.setUnits(dist_km)
        scale.setNumberOfSegments(2)
        scale.setNumberOfSegmentsLeft(0)
        scale.setLinkedMap(map_item)
        scale.applyDefaultSize()
        scale.attemptMove(QgsLayoutPoint(212, 134, layout_mm))
        layout.addLayoutItem(scale)

        # 5. Seta Norte
        north = QgsLayoutItemPicture(layout)
        north.setPicturePath("arrows/NorthArrow_02.svg")
        north.attemptMove(QgsLayoutPoint(238, 146, layout_mm))
        north.attemptResize(QgsLayoutSize(18, 18, layout_mm))
        layout.addLayoutItem(north)

        # 6. Rodapé / Metadados
        meta = QgsLayoutItemLabel(layout)
        meta.setText(
            "Fonte dos Dados: MDIC / SECEX - Base Comex Stat\n"
            "Malha Territorial: IBGE | Datum: SIRGAS 2000\n"
            "Elaboração: GeoComex (QGIS)"
        )
        meta.attemptMove(QgsLayoutPoint(212, 168, layout_mm))
        meta.attemptResize(QgsLayoutSize(77, 26, layout_mm))
        meta.setFrameEnabled(True)
        layout.addLayoutItem(meta)

    else:
        # Layout Vertical
        title = QgsLayoutItemLabel(layout)
        title.setText(f"{var_nome.upper()}\n{sub}")
        title.attemptMove(QgsLayoutPoint(8, 6, layout_mm))
        title.attemptResize(QgsLayoutSize(194, 15, layout_mm))
        layout.addLayoutItem(title)

        map_item = QgsLayoutItemMap(layout)
        map_item.attemptMove(QgsLayoutPoint(8, 23, layout_mm))
        map_item.attemptResize(QgsLayoutSize(194, 195, layout_mm))
        map_item.setExtent(ext)
        map_item.setFrameEnabled(True)
        layout.addLayoutItem(map_item)

        leg = QgsLayoutItemLegend(layout)
        leg.setTitle("LEGENDA")
        leg.setLinkedMap(map_item)
        leg.setLegendFilterByMapEnabled(True)
        leg.attemptMove(QgsLayoutPoint(8, 222, layout_mm))
        leg.attemptResize(QgsLayoutSize(92, 67, layout_mm))
        leg.setFrameEnabled(True)
        layout.addLayoutItem(leg)

        scale = QgsLayoutItemScaleBar(layout)
        scale.setStyle("Single Box")
        scale.setUnits(dist_km)
        scale.setNumberOfSegments(2)
        scale.setNumberOfSegmentsLeft(0)
        scale.setLinkedMap(map_item)
        scale.applyDefaultSize()
        scale.attemptMove(QgsLayoutPoint(105, 222, layout_mm))
        layout.addLayoutItem(scale)

        north = QgsLayoutItemPicture(layout)
        north.setPicturePath("arrows/NorthArrow_02.svg")
        north.attemptMove(QgsLayoutPoint(175, 230, layout_mm))
        north.attemptResize(QgsLayoutSize(18, 18, layout_mm))
        layout.addLayoutItem(north)

        meta = QgsLayoutItemLabel(layout)
        meta.setText(
            "Fonte dos Dados: MDIC / SECEX - Base Comex Stat\n"
            "Malha Territorial: IBGE | Datum: SIRGAS 2000\n"
            "Elaboração: GeoComex (QGIS)"
        )
        meta.attemptMove(QgsLayoutPoint(105, 256, layout_mm))
        meta.attemptResize(QgsLayoutSize(97, 33, layout_mm))
        meta.setFrameEnabled(True)
        layout.addLayoutItem(meta)

    # Adiciona ao projeto e abre o compositor na tela
    manager.addLayout(layout)
    iface.openLayoutDesigner(layout)
    iface.messageBar().pushSuccess("GeoComex Layout", f"Layout '{layout_name}' criado e aberto com sucesso!")


# Executa
criar_layout_automatico(ORIENTACAO)
