"""Library API commands change membership metadata without mutating stored file bytes."""

from typing import Literal
from uuid import UUID

from pydantic import Field, field_validator, model_validator
from wingman_wire.models import Actor, Attachment, WireModel


class LibraryView(WireModel):
    id: UUID
    project_id: UUID | None
    index_name: Literal["INDEX.md"] = "INDEX.md"
    revision: int
    documents_url: str


class IndexView(WireModel):
    revision: int
    filename: Literal["INDEX.md"] = "INDEX.md"
    markdown: str


class DocumentView(WireModel):
    id: UUID
    revision: int
    title: str
    attachment: Attachment


class DocumentItem(WireModel):
    id: UUID
    title: str
    filename: str
    hash: str
    revision: int


class LibraryCommand(WireModel):
    actor: Actor

    @model_validator(mode="after")
    def participant(self):
        if self.actor.kind == "system":
            raise ValueError("A Commander or agent edits the Library")
        return self


class AddDocument(LibraryCommand):
    title: str = Field(min_length=1, max_length=200)
    attachment: Attachment

    @field_validator("title")
    @classmethod
    def meaningful_title(cls, value):
        if not value.strip():
            raise ValueError("Document title cannot be blank")
        return value


class DocumentChanges(WireModel):
    title: str | None = Field(default=None, min_length=1, max_length=200)
    attachment: Attachment | None = None

    @model_validator(mode="after")
    def meaningful_changes(self):
        if self.title is None and self.attachment is None:
            raise ValueError("Supply a title or attachment change")
        if self.title is not None and not self.title.strip():
            raise ValueError("Document title cannot be blank")
        return self


class EditDocument(LibraryCommand):
    changes: DocumentChanges


class DocumentWritten(WireModel):
    library_id: UUID
    revision: int
    document_id: UUID
    attachment: Attachment


class DocumentRemoved(WireModel):
    library_id: UUID
    revision: int
    removed_id: UUID
