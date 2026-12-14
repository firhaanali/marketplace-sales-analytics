from dataclasses import dataclass, field
from typing import Callable


@dataclass
class PipelineResult:
    success: bool
    steps: list[dict] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    summary: dict = field(default_factory=dict)
    on_step: Callable[[dict], None] | None = None

    def add_step(
        self,
        nama: str,
        status: str,
        detail: str = "",
        progress: int | None = None,
    ):
        step = {
            "nama": nama,
            "status": status,
            "detail": detail,
        }

        if progress is not None:
            step["progress"] = max(0, min(100, int(progress)))

        self.steps.append(step)

        if self.on_step:
            self.on_step(step)