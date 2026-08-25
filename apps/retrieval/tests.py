from unittest.mock import Mock, patch
from io import StringIO
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.core.management import call_command
from django.test import SimpleTestCase, TestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from apps.retrieval.hybrid_search import HybridSearchEngine
from apps.retrieval.semantic_search import SemanticSearchEngine
from apps.analytics.models import Feedback, UserSearchQuota
from apps.core.cache_utils import (
    CACHE_KEY_VERSION,
    SEARCH_STATS_HITS_KEY,
    SEARCH_STATS_MISSES_KEY,
    build_search_response_cache_key,
    compress_json_payload,
    decompress_json_payload,
    get_search_response_cache_ttl,
)
from apps.core.rate_limits import (
    get_llm_token_usage,
    increment_llm_token_usage,
    seconds_until_next_midnight_utc,
)
from apps.retrieval.models import SearchLog
from apps.retrieval.tasks import cleanup_old_searches_task


class SemanticSearchFilterTests(SimpleTestCase):
    def test_qdrant_filter_supports_file_type_and_exclude_file_type(self):
        engine = SemanticSearchEngine.__new__(SemanticSearchEngine)
        qdrant_filter = engine._build_qdrant_filter(
            {
                "source_type": "github",
                "file_type": "code",
                "exclude_file_type": "config",
            }
        )

        self.assertIsNotNone(qdrant_filter)
        must_keys = [condition.key for condition in qdrant_filter.must]
        must_not_keys = [condition.key for condition in qdrant_filter.must_not]
        self.assertIn("source_type", must_keys)
        self.assertIn("file_type", must_keys)
        self.assertIn("file_type", must_not_keys)


class HybridSearchRegressionTests(SimpleTestCase):
    def build_engine(self):
        engine = HybridSearchEngine.__new__(HybridSearchEngine)
        engine.semantic_engine = Mock()
        engine.bm25_engine = Mock()
        engine.code_engine = Mock()
        engine.code_engine.structure_search.return_value = []
        engine.code_engine.file_search.return_value = []
        engine.code_engine.definition_search.return_value = []
        return engine

    def test_search_with_file_type_code_preserves_code_only_results(self):
        engine = self.build_engine()
        code_result = {
            "qdrant_point_id": "code-1",
            "chunk_text": "Python function authenticate...",
            "source_type": "github",
            "file_type": "code",
            "semantic_score": 0.9,
        }
        engine.semantic_engine.search.return_value = [code_result]
        engine.bm25_engine.search.return_value = []

        with patch("apps.retrieval.hybrid_search.classify_query", return_value={"type": "mixed", "confidence": 0.5, "code_hints": []}):
            results = engine.search(
                "find auth code",
                filters={"source_type": "github", "file_type": "code"},
                top_k=5,
            )

        self.assertEqual(len(results), 1)
        self.assertEqual(results[0]["file_type"], "code")
        engine.semantic_engine.search.assert_called_once()
        passed_filters = engine.semantic_engine.search.call_args.kwargs["filters"]
        self.assertEqual(passed_filters["source_type"], "github")
        self.assertEqual(passed_filters["file_type"], "code")

    def test_search_without_file_type_can_return_pdf_and_github_results_together(self):
        engine = self.build_engine()
        engine.semantic_engine.search.return_value = [
            {
                "qdrant_point_id": "pdf-1",
                "chunk_text": "Rollback procedure",
                "source_type": "pdf",
                "semantic_score": 0.8,
            },
            {
                "qdrant_point_id": "gh-1",
                "chunk_text": "README deployment guide",
                "source_type": "github",
                "file_type": "readme",
                "semantic_score": 0.7,
            },
        ]
        engine.bm25_engine.search.return_value = []

        with patch("apps.retrieval.hybrid_search.classify_query", return_value={"type": "mixed", "confidence": 0.5, "code_hints": []}):
            results = engine.search("deployment guide", filters={}, top_k=5)

        source_types = {result["source_type"] for result in results}
        self.assertIn("pdf", source_types)
        self.assertIn("github", source_types)


class DailyLlmTokenHelperTests(SimpleTestCase):
    def tearDown(self):
        cache.clear()

    def test_increment_creates_counter_with_midnight_reset_semantics(self):
        self.assertEqual(get_llm_token_usage(), 0)

        increment_llm_token_usage(125)

        self.assertEqual(get_llm_token_usage(), 125)
        ttl_seconds = seconds_until_next_midnight_utc()
        self.assertGreater(ttl_seconds, 0)
        self.assertLessEqual(ttl_seconds, 24 * 60 * 60)


class SearchRateLimitTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        cache.clear()
        self.viewer = get_user_model().objects.create_user(
            username='viewer-user',
            password='secret123',
            role='viewer',
            team='Platform',
        )
        self.editor = get_user_model().objects.create_user(
            username='editor-user',
            password='secret123',
            role='editor',
            team='Platform',
        )

    def tearDown(self):
        cache.clear()

    @staticmethod
    def _mock_result():
        return {
            "answer": "Here is the answer.",
            "citations": {},
            "sources": [{"document_title": "Runbook.pdf"}],
            "chunks": [{"chunk_id": "chunk-1"}],
            "confidence": 0.9,
            "confidence_level": "high",
            "retrieval_confidence": 0.9,
            "retrieval_level": "high",
            "faithfulness_score": 0.8,
            "faithfulness_level": "high",
            "faithfulness_flag": False,
            "warning_phrases": [],
            "overall_reliability": 0.87,
            "overall_level": "high",
            "is_fallback": False,
            "top_reranker_score": 3.5,
        }

    @override_settings(
        SEARCH_RATE_LIMIT_PER_MINUTE='1/m',
        SEARCH_RATE_LIMIT_PER_HOUR='100/h',
        SEARCH_RATE_LIMIT_PER_DAY='500/d',
        MAX_DAILY_LLM_TOKENS=500000,
    )
    @patch("apps.retrieval.views.AnswerGenerator")
    def test_minute_ip_rate_limit_returns_json_429(self, generator_cls):
        generator_cls.return_value.answer.return_value = self._mock_result()
        self.client.force_authenticate(user=self.viewer)

        response_one = self.client.post("/api/search/", {"query": "deploy"}, format="json")
        response_two = self.client.post("/api/search/", {"query": "deploy"}, format="json")

        self.assertEqual(response_one.status_code, 200)
        self.assertEqual(response_two.status_code, 429)
        self.assertIn("Too many requests", response_two.data["error"])

    @override_settings(
        SEARCH_RATE_LIMIT_PER_MINUTE='100/m',
        SEARCH_RATE_LIMIT_PER_HOUR='100/h',
        SEARCH_RATE_LIMIT_PER_DAY='500/d',
        USER_DAILY_SEARCH_LIMIT=1,
        MAX_DAILY_LLM_TOKENS=500000,
    )
    @patch("apps.retrieval.views.AnswerGenerator")
    def test_authenticated_user_daily_quota_returns_429(self, generator_cls):
        generator_cls.return_value.answer.return_value = self._mock_result()
        user = get_user_model().objects.create_user(
            username="rate-user",
            password="secret",
            role='viewer',
            team='Platform',
        )
        self.client.force_authenticate(user=user)

        response_one = self.client.post("/api/search/", {"query": "deploy"}, format="json")
        response_two = self.client.post("/api/search/", {"query": "deploy"}, format="json")

        self.assertEqual(response_one.status_code, 200)
        self.assertEqual(response_two.status_code, 429)
        self.assertEqual(response_two.data["error"], "Daily search limit reached")
        self.assertEqual(response_two.data["limit"], 1)
        quota = UserSearchQuota.objects.get(user=user)
        self.assertEqual(quota.search_count, 1)

    @override_settings(
        SEARCH_RATE_LIMIT_PER_MINUTE='100/m',
        SEARCH_RATE_LIMIT_PER_HOUR='100/h',
        SEARCH_RATE_LIMIT_PER_DAY='500/d',
        MAX_DAILY_LLM_TOKENS=10,
    )
    @patch("apps.retrieval.views.AnswerGenerator")
    def test_daily_llm_usage_limit_returns_503(self, generator_cls):
        generator_cls.return_value.answer.return_value = self._mock_result()
        self.client.force_authenticate(user=self.viewer)
        increment_llm_token_usage(10)

        response = self.client.post("/api/search/", {"query": "deploy"}, format="json")

        self.assertEqual(response.status_code, 503)
        self.assertIn("daily LLM usage limit", response.data["error"])
        self.assertEqual(response.data["limit"], 10)

    @override_settings(
        SEARCH_RATE_LIMIT_PER_MINUTE='100/m',
        SEARCH_RATE_LIMIT_PER_HOUR='100/h',
        SEARCH_RATE_LIMIT_PER_DAY='500/d',
        MAX_DAILY_LLM_TOKENS=500000,
    )
    @patch("apps.retrieval.views.AnswerGenerator")
    def test_successful_search_shape_is_preserved(self, generator_cls):
        generator_cls.return_value.answer.return_value = self._mock_result()
        self.client.force_authenticate(user=self.viewer)

        response = self.client.post("/api/search/", {"query": "deploy"}, format="json")

        self.assertEqual(response.status_code, 200)
        self.assertIn("answer", response.data)
        self.assertIn("confidence", response.data)
        self.assertIn("retrieval_confidence", response.data)
        self.assertIn("overall_reliability", response.data)
        self.assertIn("cache_hit", response.data)


class SearchCacheUtilityTests(SimpleTestCase):
    def test_versioned_sha256_cache_key_changes_with_filters(self):
        key_one = build_search_response_cache_key("deploy", {"team_owner": "Platform"})
        key_two = build_search_response_cache_key("deploy", {"team_owner": "Payments"})

        self.assertTrue(key_one.startswith(f"{CACHE_KEY_VERSION}:search:response:"))
        self.assertNotEqual(key_one, key_two)
        self.assertEqual(len(key_one.rsplit(":", 1)[-1]), 64)

    def test_time_sensitive_queries_get_shorter_ttl(self):
        self.assertEqual(get_search_response_cache_ttl("latest deploy status"), 15 * 60)
        self.assertEqual(get_search_response_cache_ttl("deploy runbook"), 60 * 60)

    def test_compressed_payload_round_trips_losslessly(self):
        payload = {
            "query_expanded": "deploy",
            "result": {"answer": "Use rollout restart", "sources": [{"document_id": "doc-1"}]},
        }

        compressed = compress_json_payload(payload)
        restored = decompress_json_payload(compressed)

        self.assertIsInstance(compressed, bytes)
        self.assertEqual(restored, payload)


@override_settings(
    SEARCH_RATE_LIMIT_PER_MINUTE='100/m',
    SEARCH_RATE_LIMIT_PER_HOUR='100/h',
    SEARCH_RATE_LIMIT_PER_DAY='500/d',
    USER_DAILY_SEARCH_LIMIT=10,
    MAX_DAILY_LLM_TOKENS=500000,
)
class SearchResponseCacheTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        cache.clear()
        self.user = get_user_model().objects.create_user(
            username='cache-viewer',
            password='secret123',
            role='viewer',
            team='Payments',
        )
        self.client.force_authenticate(user=self.user)

    def tearDown(self):
        cache.clear()

    @staticmethod
    def _success_result():
        return {
            "answer": "Use kubectl rollout undo.",
            "citations": {
                "1": {
                    "document_id": "doc-1",
                    "document_title": "Runbook",
                }
            },
            "sources": [{"document_id": "doc-1", "document_title": "Runbook"}],
            "chunks": [{"chunk_id": "chunk-1", "document_id": "doc-1"}],
            "confidence": 0.91,
            "confidence_level": "high",
            "retrieval_confidence": 0.9,
            "retrieval_level": "high",
            "faithfulness_score": 0.88,
            "faithfulness_level": "high",
            "faithfulness_flag": False,
            "warning_phrases": [],
            "overall_reliability": 0.89,
            "overall_level": "high",
            "is_fallback": False,
            "top_reranker_score": 2.5,
        }

    @staticmethod
    def _fallback_result():
        return {
            "answer": "I don't have enough information to answer that confidently.",
            "citations": {},
            "sources": [],
            "chunks": [],
            "confidence": 0.1,
            "confidence_level": "low",
            "retrieval_confidence": 0.1,
            "retrieval_level": "low",
            "faithfulness_score": 0.0,
            "faithfulness_level": "low",
            "faithfulness_flag": False,
            "warning_phrases": [],
            "overall_reliability": 0.07,
            "overall_level": "low",
            "is_fallback": True,
            "top_reranker_score": -2.0,
        }

    @patch("apps.retrieval.views.AnswerGenerator")
    def test_second_identical_request_hits_cache_and_still_logs_and_counts_quota(self, generator_cls):
        generator_cls.return_value.answer.return_value = self._success_result()

        first = self.client.post("/api/search/", {"query": "deploy"}, format="json")
        second = self.client.post("/api/search/", {"query": "deploy"}, format="json")

        self.assertEqual(first.status_code, 200)
        self.assertEqual(second.status_code, 200)
        self.assertFalse(first.data["cache_hit"])
        self.assertTrue(second.data["cache_hit"])
        self.assertEqual(generator_cls.return_value.answer.call_count, 1)
        self.assertEqual(SearchLog.objects.count(), 2)
        self.assertEqual(SearchLog.objects.filter(cache_hit=False).count(), 1)
        self.assertEqual(SearchLog.objects.filter(cache_hit=True).count(), 1)
        quota = UserSearchQuota.objects.get(user=self.user)
        self.assertEqual(quota.search_count, 2)
        self.assertEqual(cache.get(SEARCH_STATS_HITS_KEY), 1)
        self.assertEqual(cache.get(SEARCH_STATS_MISSES_KEY), 1)

    @patch("apps.retrieval.views.AnswerGenerator")
    def test_viewer_team_enforcement_is_part_of_cache_key(self, generator_cls):
        generator_cls.return_value.answer.return_value = self._success_result()

        first = self.client.post(
            "/api/search/",
            {"query": "deploy", "filters": {"team_owner": "Platform"}},
            format="json",
        )
        second = self.client.post(
            "/api/search/",
            {"query": "deploy", "filters": {"team_owner": "AnotherTeam"}},
            format="json",
        )

        self.assertEqual(first.status_code, 200)
        self.assertEqual(second.status_code, 200)
        self.assertTrue(second.data["cache_hit"])
        self.assertEqual(generator_cls.return_value.answer.call_count, 1)

    @patch("apps.retrieval.views.AnswerGenerator")
    def test_fallback_responses_are_not_cached(self, generator_cls):
        generator_cls.return_value.answer.return_value = self._fallback_result()

        first = self.client.post("/api/search/", {"query": "unknown thing"}, format="json")
        second = self.client.post("/api/search/", {"query": "unknown thing"}, format="json")

        self.assertEqual(first.status_code, 200)
        self.assertEqual(second.status_code, 200)
        self.assertFalse(first.data["cache_hit"])
        self.assertFalse(second.data["cache_hit"])
        self.assertEqual(generator_cls.return_value.answer.call_count, 2)

    @patch("apps.retrieval.views.AnswerGenerator")
    def test_cached_payload_is_stored_compressed(self, generator_cls):
        generator_cls.return_value.answer.return_value = self._success_result()
        response = self.client.post("/api/search/", {"query": "deploy"}, format="json")

        self.assertEqual(response.status_code, 200)
        cache_key = build_search_response_cache_key("deploy", {"team_owner": "Payments"})
        cached_payload = cache.get(cache_key)
        restored = decompress_json_payload(cached_payload)

        self.assertIsInstance(cached_payload, bytes)
        self.assertEqual(restored["result"]["answer"], "Use kubectl rollout undo.")

    @patch("apps.retrieval.views.AnswerGenerator")
    def test_cache_stats_command_prints_counters(self, generator_cls):
        generator_cls.return_value.answer.return_value = self._success_result()
        self.client.post("/api/search/", {"query": "deploy"}, format="json")
        self.client.post("/api/search/", {"query": "deploy"}, format="json")

        stdout = StringIO()
        call_command("cache_stats", stdout=stdout)
        output = stdout.getvalue()
        self.assertIn("hits: 1", output)
        self.assertIn("misses: 1", output)


class CleanupOldSearchesTaskTests(TestCase):
    def test_cleanup_deletes_only_old_searches_and_related_feedback(self):
        old_log = SearchLog.objects.create(
            query_text='old query',
            response_text='old answer',
            confidence_score=0.5,
            response_time_ms=100,
        )
        SearchLog.objects.filter(id=old_log.id).update(created_at=timezone.now() - timedelta(days=91))
        old_log.refresh_from_db()
        Feedback.objects.create(search_log=old_log, rating=Feedback.Rating.HELPFUL)

        recent_log = SearchLog.objects.create(
            query_text='recent query',
            response_text='recent answer',
            confidence_score=0.8,
            response_time_ms=90,
        )

        result = cleanup_old_searches_task()

        self.assertEqual(result['searches_deleted'], 1)
        self.assertEqual(result['feedback_deleted'], 1)
        self.assertFalse(SearchLog.objects.filter(id=old_log.id).exists())
        self.assertFalse(Feedback.objects.filter(search_log_id=old_log.id).exists())
        self.assertTrue(SearchLog.objects.filter(id=recent_log.id).exists())
