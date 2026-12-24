"""Software engineering agent: repository understanding, multi-file repair, test generation, isolated delivery.

    from kinora_operator.software import SoftwareEngineer, markdown
    report = SoftwareEngineer().engineer("/path/to/project", "fix the failing invoice tests")

Model-free and standard-library only. See docs/SOFTWARE_ENGINEERING.md."""
from .adapters import ADAPTERS, Adapter, Edit, Failure, Run, register
from .agent import SoftwareEngineer, markdown, objective, understand
from .model import Repo
from .repair import Repairer, repair

__all__ = ["ADAPTERS", "Adapter", "Edit", "Failure", "Run", "register", "SoftwareEngineer", "markdown", "objective",
           "understand", "Repo", "Repairer", "repair"]
