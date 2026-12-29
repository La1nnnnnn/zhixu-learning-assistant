from _support import TEMP
import time
import unittest
from unittest.mock import patch
from reranking import LocalReranker


class RerankingTests(unittest.TestCase):
    def setUp(self):
        self.ranker = LocalReranker(directory=TEMP / "absent-model", settings_path=TEMP / "rank-settings.json")
        self.rows = [{"id": str(index), "text": "Synthetic " + str(index), "metadata": {"document_id": "demo", "location": str(index)}, "distance": .2} for index in range(3)]

    def test_disabled_keeps_dense_order(self):
        result, diagnostic = self.ranker.rank("query", self.rows, use_rerank=False)
        self.assertEqual(result, self.rows)
        self.assertEqual(diagnostic["reason"], "disabled")

    def test_missing_model_falls_back(self):
        result, diagnostic = self.ranker.rank("query", self.rows)
        self.assertEqual(result, self.rows)
        self.assertEqual(diagnostic["reason"], "model_missing")

    def test_scores_stay_attached_to_correct_candidate(self):
        with patch.object(self.ranker, "available", return_value=True), patch.object(self.ranker, "score", return_value=[.1, .9, .5]):
            result, diagnostic = self.ranker.rank("query", self.rows)
        self.assertEqual([row["id"] for row in result], ["1", "2", "0"])
        self.assertTrue(diagnostic["used"])
        self.assertNotIn("rerank_score", self.rows[0])

    def test_timeout_falls_back_and_cools_down(self):
        with patch.object(self.ranker, "available", return_value=True), patch.object(self.ranker, "score", side_effect=TimeoutError):
            result, diagnostic = self.ranker.rank("query", self.rows)
        self.assertEqual(result, self.rows)
        self.assertEqual(diagnostic["reason"], "timeout")
        self.assertGreater(self.ranker.retry_after, time.monotonic())
        with patch.object(self.ranker, "available", return_value=True):
            result, diagnostic = self.ranker.rank("query", self.rows)
        self.assertEqual(diagnostic["reason"], "temporarily_unavailable")

    def test_thirty_pair_budget_is_preserved(self):
        rows = [{"id": str(index), "text": str(index)} for index in range(31)]
        with patch.object(self.ranker, "available", return_value=True), patch.object(self.ranker, "score", return_value=list(range(30))) as score:
            result, diagnostic = self.ranker.rank("query", rows)
        self.assertEqual(len(score.call_args.args[1]), 30)
        self.assertEqual(diagnostic["candidate_count"], 30)
        self.assertEqual(result[-1]["id"], "30")
