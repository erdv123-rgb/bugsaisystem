from conftest import FakeEmbeddingService, FakeLLM, FakeReranker, login

from rag_backend.services.rag_service import NO_DOCUMENTS_MESSAGE, DocumentRAGService


async def test_empty_query_is_rejected(client, users) -> None:
    headers = await login(client, "alice")
    for query in ("", "    "):
        response = await client.post("/api/v1/query", headers=headers, json={"query": query})
        assert response.status_code == 422
        assert response.json()["detail"][0]["loc"] == ["body", "query"]


async def test_overlong_query_is_rejected(client, users) -> None:
    headers = await login(client, "alice")
    response = await client.post("/api/v1/query", headers=headers, json={"query": "x" * 4001})
    assert response.status_code == 422


async def test_malformed_file_id_is_rejected(client, users) -> None:
    headers = await login(client, "alice")
    response = await client.post(
        "/api/v1/query", headers=headers, json={"query": "hello", "file_id": "../../etc"}
    )
    assert response.status_code == 422


async def test_query_with_no_uploaded_documents(client, users, vector_store) -> None:
    headers = await login(client, "alice")
    assert not vector_store.collection_exists()

    response = await client.post("/api/v1/query", headers=headers, json={"query": "anything?"})
    assert response.status_code == 200
    assert response.json() == {"answer": NO_DOCUMENTS_MESSAGE, "contexts": []}


async def test_rag_service_handles_missing_collection_without_error(vector_store) -> None:
    """Even if called directly, a missing Qdrant collection is not an error."""
    service = DocumentRAGService(
        embedding_service=FakeEmbeddingService(),
        vector_store_service=vector_store,
        rerank_service=FakeReranker(),
        llm_service=FakeLLM(),
    )
    result = await service.query("anything", user_id="alice")
    assert result.answer == NO_DOCUMENTS_MESSAGE
    assert result.contexts == []
    assert vector_store.similarity_search([0.0] * 64, user_id="alice") == []
    vector_store.delete_file("missing")  # cleanup on a missing collection must not fail
