"""The approved-trading amount: what the autopilot is allowed to size with.

Displayed beside the funding goal because it is the same kind of thing --
operator POLICY, not a live reading. It is set from the tray menu
("Trading allocation...") and enforced in
app/services/always_on_scanner.py, which hands the decision path this
number instead of the real balance, so the amount shown here is the
amount the engine actually sizes against.

Showing it matters more than setting it: the rail applies a 25% default
when unconfigured, and an operator who cannot see the cap will read a
small position size as an engine fault.
"""

from PySide6.QtWidgets import QFrame, QLabel, QVBoxLayout


class ActiveWalletWidget(QFrame):
    def __init__(self):
        super().__init__()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 6, 8, 6)
        layout.setSpacing(3)
        self.title = QLabel("APPROVED TO TRADE")
        self.amount = QLabel("--")
        self.detail = QLabel("")
        layout.addWidget(self.title)
        layout.addWidget(self.amount)
        layout.addWidget(self.detail)
        self.setVisible(False)

    def update_wallet(self, wallet):
        self.setVisible(wallet is not None)
        if wallet is None:
            return

        self.title.setText(str(wallet.get("label") or "APPROVED TO TRADE"))

        total = wallet.get("total_balance")
        active = wallet.get("active_balance")
        if active is None or total is None:
            self.amount.setText("--")
        else:
            self.amount.setText(f"${active:,.2f}")

        # Say HOW the cap was arrived at. "not set" has to be visible:
        # the safe default is a real cap, and an invisible cap is
        # indistinguishable from a broken engine.
        parts = []
        if wallet.get("configured"):
            if wallet.get("amount") is not None:
                parts.append(f"approved ${float(wallet['amount']):,.2f}")
            if wallet.get("fraction") is not None:
                parts.append(
                    f"{float(wallet['fraction']) * 100:.0f}% of balance"
                )
        else:
            parts.append("not set - safe default 25% of balance")
        if total is not None:
            parts.append(f"balance ${float(total):,.2f}")
        self.detail.setText(" | ".join(parts))
