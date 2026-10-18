from PySide6.QtWidgets import QFrame, QLabel, QProgressBar, QVBoxLayout


class FundingGoalWidget(QFrame):
    def __init__(self):
        super().__init__()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 6, 8, 6)
        layout.setSpacing(3)
        self.title = QLabel("FUNDING GOAL")
        self.progress = QProgressBar()
        self.progress.setRange(0, 100)
        self.progress.setTextVisible(False)
        self.summary = QLabel("--")
        self.next_rung = QLabel("")
        self.next_rung.setWordWrap(True)
        layout.addWidget(self.title)
        layout.addWidget(self.progress)
        layout.addWidget(self.summary)
        layout.addWidget(self.next_rung)
        self.setVisible(False)

    @staticmethod
    def _rung_text(rung):
        """One line naming the rung being funded and how far along it is.

        Every field is optional on purpose: the ladder comes from an
        editable JSON file, and a hand-edited rung must not take the
        terminal down.
        """
        if not rung:
            return ""
        parts = [f"NEXT {rung.get('n', '?')}: {rung.get('item', 'rung')}"]
        cost = rung.get("cost")
        if cost is not None:
            parts.append(f"${float(cost):,.2f}")
        cumulative = rung.get("cumulative")
        percentage = rung.get("progress_percentage")
        if cumulative is not None and percentage is not None:
            parts.append(
                f"({float(percentage):.1f}% of ${float(cumulative):,.2f})"
            )
        return " ".join(parts)

    def update_goal(self, progress):
        self.setVisible(progress is not None)
        if progress is None:
            return
        self.title.setText(progress["label"])
        self.progress.setValue(round(progress["percentage"]))
        self.summary.setText(
            f"${progress['collected']:,.2f} / ${progress['target']:,.2f} "
            f"({progress['percentage']:.1f}%)"
        )
        text = self._rung_text(progress.get("next_rung"))
        self.next_rung.setText(text)
        self.next_rung.setVisible(bool(text))
