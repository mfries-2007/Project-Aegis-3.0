from PySide6.QtWidgets import QWidget
from PySide6.QtWidgets import QVBoxLayout

from app.widgets.dashboard_grid import DashboardGrid


class DashboardPage(QWidget):

    def __init__(self):

        super().__init__()

        layout = QVBoxLayout(self)

        layout.setContentsMargins(
            25,
            25,
            25,
            25,
        )

        self.grid = DashboardGrid()

        layout.addWidget(self.grid)

    def closeEvent(self, event):

        self.grid.close()

        super().closeEvent(event)
