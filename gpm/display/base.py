"""Modelo de dados dos monitores e a interface dos backends. Sem Gtk."""
from dataclasses import dataclass, field, replace
from typing import Callable, List, Optional, Protocol


class DisplayError(Exception):
    """Erro legível para o usuário."""


@dataclass
class Mode:
    id: str
    width: int
    height: int
    refresh: float
    preferred: bool = False
    current: bool = False
    scales: List[float] = field(default_factory=lambda: [1.0])


@dataclass
class Monitor:
    connector: str
    vendor: str = ""
    product: str = ""
    serial: str = ""
    display_name: str = ""
    enabled: bool = True
    primary: bool = False
    x: int = 0
    y: int = 0
    scale: float = 1.0
    transform: int = 0
    modes: List[Mode] = field(default_factory=list)
    current_mode: Optional[Mode] = None

    @property
    def key(self) -> str:
        return f"{self.connector}|{self.serial}"

    def copy(self) -> "Monitor":
        return replace(self, modes=list(self.modes))

    def size(self, layout_mode: int = 2, mode: Optional[Mode] = None):
        """Tamanho (w, h) no layout global. layout_mode 1 = lógico (divide pela escala), 2 = físico."""
        mode = mode or self.current_mode or (self.modes[0] if self.modes else None)
        if mode is None:
            return (0, 0)
        w, h = mode.width, mode.height
        if self.transform in (1, 3, 5, 7):
            w, h = h, w
        if layout_mode == 1 and self.scale:
            w, h = round(w / self.scale), round(h / self.scale)
        return (w, h)


@dataclass
class DisplayState:
    serial: int
    layout_mode: int
    can_change_layout_mode: bool
    monitors: List[Monitor]


class DisplayBackend(Protocol):
    name: str

    def list_monitors(self) -> List[Monitor]: ...

    def apply(self, layout: List[Monitor], persistent: bool) -> None: ...  # levanta DisplayError

    def subscribe_changes(self, callback: Callable[[], None]) -> None: ...
