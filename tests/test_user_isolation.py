"""Authorization: each user can only see and query their own documents.

Uses the real QdrantVectorStoreService on an in-memory Qdrant instance, so the
user_id / file_id payload filtering is exercised for real.
"""

import uuid

import pytest
from conftest import login, upload

from rag_backend.database.repositories import DocumentMetadataRepository

DOC_A = b"Document A: the foundation uses concrete mix ratio 1:2:4 with 28 day curing."
DOC_B = b"Document B: the roof steel trusses are spaced 1.2 m apart on the east wing."


@pytest.fixture
async def two_users(client, users):
    """User A (alice) uploads Document A; User B (bob) uploads Document B."""
    alice = await login(client, "alice")
    bob = await login(client, "bob")

    response_a = await upload(client, alice, "document-a.txt", DOC_A)
    response_b = await upload(client, bob, "document-b.txt", DOC_B)
    assert response_a.status_code == 200, response_a.text
    assert response_b.status_code == 200, response_b.text

    return {
        "alice": alice,
        "bob": bob,
        "doc_a": response_a.json()["file_id"],
        "doc_b": response_b.json()["file_id"],
    }


async def ask(client, headers, query="concrete steel foundation roof", file_id=None):
    body = {"query": query}
    if file_id:
        body["file_id"] = file_id
    return await client.post("/api/v1/query", headers=headers, json=body)


async def test_uploads_belong_to_the_authenticated_user(two_users, session_factory, vector_store):
    async with session_factory() as session:
        documents = DocumentMetadataRepository(session)
        assert [d.filename for d in await documents.list_documents("alice")] == ["document-a.txt"]
        assert [d.filename for d in await documents.list_documents("bob")] == ["document-b.txt"]

    points, _ = vector_store.client.scroll(vector_store.collection_name, limit=100)
    owners = {p.payload["file_id"]: p.payload["user_id"] for p in points}
    assert owners == {two_users["doc_a"]: "alice", two_users["doc_b"]: "bob"}


async def test_user_a_can_access_document_a(client, two_users) -> None:
    listed = (await client.get("/api/v1/documents", headers=two_users["alice"])).json()
    assert [d["file_id"] for d in listed] == [two_users["doc_a"]]

    for file_id in (None, two_users["doc_a"]):
        response = await ask(client, two_users["alice"], file_id=file_id)
        assert response.status_code == 200
        assert response.json()["contexts"] == [DOC_A.decode()]


async def test_user_a_cannot_access_document_b(client, two_users) -> None:
    response = await ask(client, two_users["alice"], query="roof steel trusses east wing")
    assert response.status_code == 200
    assert DOC_B.decode() not in response.json()["contexts"]
    assert "trusses" not in response.json()["answer"]

    response = await ask(client, two_users["alice"], file_id=two_users["doc_b"])
    assert response.status_code == 404
    assert response.json()["detail"] == "Document not found."


async def test_user_b_can_access_document_b(client, two_users) -> None:
    listed = (await client.get("/api/v1/documents", headers=two_users["bob"])).json()
    assert [d["file_id"] for d in listed] == [two_users["doc_b"]]

    for file_id in (None, two_users["doc_b"]):
        response = await ask(client, two_users["bob"], file_id=file_id)
        assert response.status_code == 200
        assert response.json()["contexts"] == [DOC_B.decode()]


async def test_user_b_cannot_access_document_a(client, two_users) -> None:
    response = await ask(client, two_users["bob"], query="concrete mix ratio foundation")
    assert response.status_code == 200
    assert DOC_A.decode() not in response.json()["contexts"]
    assert "concrete" not in response.json()["answer"]

    response = await ask(client, two_users["bob"], file_id=two_users["doc_a"])
    assert response.status_code == 404


async def test_client_supplied_user_id_in_query_is_rejected(client, two_users) -> None:
    response = await client.post(
        "/api/v1/query",
        headers=two_users["alice"],
        json={"query": "roof steel", "user_id": "bob"},
    )
    assert response.status_code == 422
    assert response.json()["detail"][0]["loc"] == ["body", "user_id"]


async def test_client_supplied_user_id_in_upload_is_ignored(client, two_users) -> None:
    response = await upload(
        client, two_users["alice"], "sneaky.txt", b"alice private notes", data={"user_id": "bob"}
    )
    assert response.status_code == 200
    assert response.json()["user_id"] == "alice"

    bob_files = [d["filename"] for d in (await client.get("/api/v1/documents", headers=two_users["bob"])).json()]
    assert "sneaky.txt" not in bob_files


async def test_unknown_document_id_returns_404(client, two_users) -> None:
    response = await ask(client, two_users["alice"], file_id=str(uuid.uuid4()))
    assert response.status_code == 404
