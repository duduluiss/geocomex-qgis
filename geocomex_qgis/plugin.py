# -*- coding: utf-8 -*-
"""
Classe principal do plugin GeoComex - Espacializador de Comércio Exterior (Comex Stat / MDIC).
Autor: Luís Eduardo Araújo de Souza
"""

import os
from qgis.PyQt.QtGui import QIcon

try:
    from qgis.PyQt.QtGui import QAction
except ImportError:
    from qgis.PyQt.QtWidgets import QAction

from . import _reload_submodules


class GeoComexPlugin:
    def __init__(self, iface):
        self.iface = iface
        self.plugin_dir = os.path.dirname(os.path.abspath(__file__))
        self.action = None
        self.dialog = None
        self.menu_name = "&GeoComex - Comex Stat"

    def initGui(self) -> None:
        self.action = QAction(
            QIcon(os.path.join(self.plugin_dir, "icon.svg")),
            "GeoComex - Espacializador de Comércio Exterior (Comex Stat)...",
            self.iface.mainWindow(),
        )
        self.action.setToolTip("Exportações, importações e balança comercial por município (MDIC/Comex Stat)")
        self.action.triggered.connect(self.run)
        self.iface.addToolBarIcon(self.action)
        self.iface.addPluginToVectorMenu(self.menu_name, self.action)

    def unload(self) -> None:
        if self.action is not None:
            self.iface.removePluginVectorMenu(self.menu_name, self.action)
            self.iface.removeToolBarIcon(self.action)
            self.action = None

    def run(self) -> None:
        _reload_submodules()
        from .gui.main_dialog import GeoComexDialog
        self.dialog = GeoComexDialog(self.iface)
        self.dialog.exec()
