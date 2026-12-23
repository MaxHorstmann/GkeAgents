"""Hard credit budget for a single run. Sumble's REST API has no confirmation gate, so we add one."""
from dataclasses import dataclass


class BudgetExceeded(Exception):
    pass


@dataclass
class CreditBudget:
    limit: int
    spent: int = 0

    @property
    def remaining(self) -> int:
        return self.limit - self.spent

    def check(self, estimated: int, what: str) -> None:
        """Refuse before spending. `estimated` is an upper bound (unmatched inputs are free)."""
        if estimated > self.remaining:
            raise BudgetExceeded(
                f"{what} would cost up to {estimated} credits but only {self.remaining} of "
                f"{self.limit} remain in this run's budget"
            )

    def record(self, used: int) -> None:
        self.spent += used
