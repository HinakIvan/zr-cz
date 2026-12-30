from abc import ABC, abstractmethod
from collections.abc import Iterator

from zr_cz.models import Entrepreneur


class RegisterSource(ABC):
    @abstractmethod
    def search_individuals(self, *, limit: int) -> Iterator[Entrepreneur]:
        """Yield validated individual entrepreneur records."""
