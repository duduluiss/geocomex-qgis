# -*- coding: utf-8 -*-
"""
GeoComex - Espacializador de Comércio Exterior (Comex Stat / MDIC) para QGIS 4 / QGIS 3
Autor: Luís Eduardo Araújo de Souza
"""

import importlib
import logging
import sys

LOGGER = logging.getLogger("GeoComex")


def _reload_submodules() -> None:
    order = [
        "geocomex_qgis.core.municipality_mapper",
        "geocomex_qgis.core.ibge_api",
        "geocomex_qgis.core.comex_client",
        "geocomex_qgis.core.layer_builder",
        "geocomex_qgis.core.background_job",
        "geocomex_qgis.core.analytics_engine",
        "geocomex_qgis.core.report_renderer",
        "geocomex_qgis.gui.main_dialog",
        "geocomex_qgis.plugin",
    ]
    for mod_name in order:
        mod_obj = sys.modules.get(mod_name)
        if mod_obj is not None:
            try:
                importlib.reload(mod_obj)
            except ImportError as exc:
                LOGGER.debug("Submódulo não recarregado (%s): %s", mod_name, exc)


def classFactory(iface):
    _reload_submodules()
    from .plugin import GeoComexPlugin
    return GeoComexPlugin(iface)
