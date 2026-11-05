"""Persistent, project-independent UER review state contracts."""

from .model import ReviewState, StateError
from .repository import ReviewStateRepository, Recovery, UnknownWriteOutcome
from .gitlab import GitLabStateBackend, GitLabStateWriter, IdentityPolicy, ApprovalRequired, PersistResult
from .mcp_gateway import GitLabMcpGateway, McpTrustedContext
from .storage import FileNoteBackend, MemoryNoteBackend, Note
from .local import SQLiteStateBackend, LocalStateWriter, LocalPersistResult

__all__ = ["ReviewState", "StateError", "ReviewStateRepository", "Recovery", "UnknownWriteOutcome", "FileNoteBackend", "MemoryNoteBackend", "Note", "GitLabStateBackend", "GitLabStateWriter", "IdentityPolicy", "ApprovalRequired", "PersistResult", "GitLabMcpGateway", "McpTrustedContext", "SQLiteStateBackend", "LocalStateWriter", "LocalPersistResult"]
