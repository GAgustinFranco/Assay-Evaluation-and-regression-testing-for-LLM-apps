"""ORM models. Importing this package registers every table on `Base.metadata` (for Alembic)."""

from app.models.api_key import ApiKey
from app.models.dataset import Dataset, DatasetCase, DatasetVersion, Split
from app.models.label import HumanLabel, HumanLabelValue
from app.models.organization import Membership, Organization, Role
from app.models.preference import CasePreference, PreferenceChoice
from app.models.project import Project
from app.models.prompt import Prompt, PromptVersion
from app.models.rag import RagChunk, RagCollection, RagDocument, RagQuery, RagTraceStep
from app.models.rubric import Rubric, RubricVersion
from app.models.run import ResultStatus, Run, RunResult, RunStatus, RunTarget
from app.models.user import User

__all__ = [
    "ApiKey",
    "CasePreference",
    "Dataset",
    "DatasetCase",
    "DatasetVersion",
    "HumanLabel",
    "HumanLabelValue",
    "Membership",
    "Organization",
    "PreferenceChoice",
    "Project",
    "Prompt",
    "PromptVersion",
    "RagChunk",
    "RagCollection",
    "RagDocument",
    "RagQuery",
    "RagTraceStep",
    "ResultStatus",
    "Role",
    "Rubric",
    "RubricVersion",
    "Run",
    "RunResult",
    "RunStatus",
    "RunTarget",
    "Split",
    "User",
]
