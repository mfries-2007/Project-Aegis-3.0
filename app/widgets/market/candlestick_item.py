"""
Custom Candlestick Graphics Item
"""

import pyqtgraph as pg
from PySide6.QtGui import QColor, QPainter
from PySide6.QtCore import QRectF

class CandlestickItem(pg.GraphicsObject):

    def __init__(self):

        super().__init__()

        self.data = []

        self.picture = None

    def setData(self, data):

        self.data = data

        self.generatePicture()

        self.update()

    def generatePicture(self):

        picture = pg.QtGui.QPicture()

        painter = QPainter(picture)

        width = 0.35

        for candle in self.data:

            t, open_, high, low, close = candle

            color = QColor("#00d26a") if close >= open_ else QColor("#ff5c5c")

            painter.setPen(pg.mkPen(color, width=1))
            painter.setBrush(pg.mkBrush(color))

            # Wick
            painter.drawLine(
                pg.QtCore.QPointF(t, low),
                pg.QtCore.QPointF(t, high),
            )

            # Body
            top = max(open_, close)
            bottom = min(open_, close)

            painter.drawRect(
                pg.QtCore.QRectF(
                    t - width,
                    bottom,
                    width * 2,
                    top - bottom,
                )
            )

        painter.end()

        self.picture = picture

    def paint(self, painter, *args):

        if self.picture:

            painter.drawPicture(0, 0, self.picture)

    def boundingRect(self):

        if self.picture is None:
            return QRectF()

        return self.picture.boundingRect()