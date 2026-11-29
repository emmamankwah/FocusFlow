import sys
import time
from pathlib import Path
from unittest import mock

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from main import app

from app.ai import response_cache as cache_module
from app.ai.response_cache import ResponseCache, response_cache
from app.ai.rag import pipeline
from app.authentication.security.current_user import get_current_user_id


@pytest.fixture(autouse=True)
def isolated_cache():
    response_cache.clear()
    yield
    response_cache.clear()


class TestResponseCache:
    def test_set_get_and_stats(self):
        response_cache.set('key', {'reply': 'value'})
        assert response_cache.get('key') == {'reply': 'value'}
        assert response_cache.stats()['hits'] == 1
        assert response_cache.stats()['misses'] == 0

    def test_expired_entry_is_removed(self):
        response_cache.set('key', 'value', ttl=1)
        assert response_cache.get('key') == 'value'
        time.sleep(1.05)
        assert response_cache.get('key') is None
        assert response_cache.stats()['misses'] == 1

    def test_normalisation_and_user_scoping(self):
        assert cache_module.normalize('  What Should I  Focus? ') == 'what should i focus?'
        first = cache_module.make_key(1, 'planner', 'question', 'context')
        second = cache_module.make_key(2, 'planner', 'question', 'context')
        assert first != second

    def test_least_recently_used_eviction(self):
        cache = ResponseCache(max_entries=2)
        cache.set('a', 1)
        cache.set('b', 2)
        assert cache.get('a') == 1
        cache.set('c', 3)
        assert cache.get('b') is None
        assert cache.get('a') == 1
        assert cache.get('c') == 3

    def test_cached_dict_is_copied(self):
        response_cache.set('key', {'reply': 'value'})
        value = response_cache.get('key')
        value['reply'] = 'changed'
        assert response_cache.get('key')['reply'] == 'value'


class TestChatCache:
    def _post(self, client, message, user_id):
        app.dependency_overrides[get_current_user_id] = lambda: user_id
        try:
            with (
                mock.patch(
                    'app.ai.planner.service.build_context', return_value='planner data'
                ),
                mock.patch(
                    'app.ai.chatbot.app.chat_service.get_reply', return_value='answer'
                ) as reply,
            ):
                first = client.post(
                    '/ai/chat',
                    json={
                        'messages': [{'role': 'user', 'content': message}],
                        'context': None,
                    },
                )
                second = client.post(
                    '/ai/chat',
                    json={
                        'messages': [{'role': 'user', 'content': message}],
                        'context': None,
                    },
                )
            return first, second, reply.call_count
        finally:
            app.dependency_overrides.pop(get_current_user_id, None)

    def test_repeated_question_skips_model(self):
        client = TestClient(app)
        first, second, calls = self._post(client, 'What should I focus on?', 1)
        assert first.status_code == 200
        assert second.status_code == 200
        assert first.json()['reply'] == 'answer'
        assert second.json()['reply'] == 'answer'
        assert calls == 1

    def test_case_and_whitespace_variants_share_cache(self):
        client = TestClient(app)
        app.dependency_overrides[get_current_user_id] = lambda: 1
        try:
            with (
                mock.patch(
                    'app.ai.planner.service.build_context', return_value='planner data'
                ),
                mock.patch(
                    'app.ai.chatbot.app.chat_service.get_reply', return_value='answer'
                ) as reply,
            ):
                for message in (
                    'What should I focus on?',
                    '  what   should i focus on?  ',
                ):
                    response = client.post(
                        '/ai/chat',
                        json={
                            'messages': [{'role': 'user', 'content': message}],
                            'context': None,
                        },
                    )
                    assert response.status_code == 200
                    assert response.json()['reply'] == 'answer'
            assert reply.call_count == 1
        finally:
            app.dependency_overrides.pop(get_current_user_id, None)

    def test_different_question_is_not_reused(self):
        client = TestClient(app)
        app.dependency_overrides[get_current_user_id] = lambda: 1
        try:
            with (
                mock.patch(
                    'app.ai.planner.service.build_context', return_value='planner data'
                ),
                mock.patch(
                    'app.ai.chatbot.app.chat_service.get_reply', return_value='answer'
                ) as reply,
            ):
                for message in ('First question', 'Second question'):
                    assert client.post(
                        '/ai/chat',
                        json={
                            'messages': [{'role': 'user', 'content': message}],
                            'context': None,
                        },
                    ).status_code == 200
            assert reply.call_count == 2
        finally:
            app.dependency_overrides.pop(get_current_user_id, None)

    def test_answers_are_not_shared_between_users(self):
        client = TestClient(app)
        _, _, first_calls = self._post(client, 'Same question', 1)
        _, _, second_calls = self._post(client, 'Same question', 2)
        assert first_calls == 1
        assert second_calls == 1


class TestRagCache:
    def test_repeated_query_skips_retrieval_and_model(self):
        chunks = [
            {
                'documentId': 7,
                'title': 'Notes',
                'chunkIndex': 0,
                'content': 'The marker is alpha.',
                'score': 0.9,
            }
        ]
        with (
            mock.patch(
                'app.ai.rag.vector_store.document_fingerprint', return_value='fp-1'
            ) as fingerprint,
            mock.patch(
                'app.ai.rag.retriever.retrieve', return_value=chunks
            ) as retrieve,
            mock.patch(
                'app.ai.chatbot.chat_service.get_reply', return_value='grounded answer'
            ) as llm,
        ):
            first = pipeline.answer(1, 'What is the marker?')
            second = pipeline.answer(1, 'what is the marker?')
            assert first == second == {'reply': 'grounded answer', 'sources': first['sources']}
            assert len(first['sources']) == 1
            assert retrieve.call_count == 1
            assert llm.call_count == 1

            fingerprint.return_value = 'fp-2'
            pipeline.answer(1, 'What is the marker?')
            assert retrieve.call_count == 2
            assert llm.call_count == 2

    def test_fingerprint_is_cached_until_invalidated(self):
        from app.ai.rag import vector_store

        calls = []

        class Cursor:
            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def execute(self, *args):
                calls.append(args)

            def fetchall(self):
                return []

        class Connection:
            def cursor(self):
                return Cursor()

            def close(self):
                pass

        user_id = 4242
        vector_store.invalidate_document_fingerprint(user_id)
        with mock.patch.object(vector_store, '_connect', return_value=Connection()):
            first = vector_store.document_fingerprint(user_id)
            second = vector_store.document_fingerprint(user_id)
            assert first == second == '[]'
            assert len(calls) == 1

            vector_store.invalidate_document_fingerprint(user_id)
            vector_store.document_fingerprint(user_id)
            assert len(calls) == 2
        vector_store.invalidate_document_fingerprint(user_id)
