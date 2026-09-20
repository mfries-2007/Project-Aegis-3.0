"""Pipeline contract (qanat check idea, AEGIS rules).

Each research step declares from/to tables. ctx.read() refuses any
table not declared, so missing dependencies error instead of
producing success-shaped numbers (Rules.md: backtests must fail
explicitly).
"""


class ContractViolation(ValueError):
    pass


class StepContext:
    def __init__(self, declared_from, tables):
        self._allowed = set(declared_from or [])
        self._tables = dict(tables or {})

    def read(self, name):
        if name not in self._allowed:
            raise ContractViolation(f"undeclared table read: {name}")
        if name not in self._tables:
            raise ContractViolation(f"missing table: {name}")
        return self._tables[name]


class Step:
    def __init__(self, step_id, from_tables, to_table):
        self.id = step_id
        self.from_tables = list(from_tables or [])
        self.to_table = to_table

    def ctx(self, tables):
        return StepContext(self.from_tables, tables)


def check_step(step, tables):
    ctx = step.ctx(tables)
    for name in step.from_tables:
        ctx.read(name)
    return True
