"""Run the unit tests that need no GPU model stack, local model files or local data: what CI runs.

    pip install -r configs/env/requirements-ci.txt
    python -X utf8 -B scripts/run_ci_tests.py

Discovers tests/ as `python -m unittest discover -s tests -t .` does, adds the pipeline_h tests, and skips only the
tests listed in NEEDS, each with what it needs that CI does not have. Every other test must pass. Tests that need
PostgreSQL skip themselves when no database is reachable. The full suite still runs locally with `uv sync`.
"""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PIPELINE_H = ['pipelines.pipeline_h.test_policy', 'pipelines.pipeline_h.test_batch', 'pipelines.pipeline_h.test_html_source']

RERANKER = 'loads the local BGE reranker (torch and model weights)'
OLLAMA = 'reads a local Ollama model manifest'
GUIDELINES = 'opens the guideline snapshot, whose source files (data/raw, data/parsed) are not in git'
NEEDS = {
    'tests.ra.test_ra_research.PipelineTests.test_default_pipeline_uses_bound_spans_and_selected_review_in_three_calls': RERANKER,
    'tests.ra.test_ra_research.PipelineTests.test_reads_and_synthesizes_instead_of_invoking_numeric_selector': RERANKER,
    'tests.llm.test_local_chat.LocalGeneration.test_length_error_preserves_usage_finish_reason_and_partial_text': OLLAMA,
    'tests.llm.test_local_chat.LocalGeneration.test_input_budget_stops_before_generation': OLLAMA,
    'tests.ra.test_ra_guideline_topic_retrieval.GuidelineTopicRetrieval.test_requested_ces_topic_reaches_actual_conditional_guideline_paragraph': GUIDELINES,
    'tests.service.test_ra_today_service.TodayServiceTests.test_guideline_withdrawal_and_stored_draft_never_enter_search': GUIDELINES,
}


def tests_in(suite):
    for item in suite:
        if isinstance(item, unittest.TestSuite):
            yield from tests_in(item)
        else:
            yield item


def main():
    sys.path.insert(0, str(ROOT))
    loader = unittest.TestLoader()
    suite = unittest.TestSuite([loader.discover(str(ROOT / 'tests'), top_level_dir=str(ROOT)),
                                loader.loadTestsFromNames(PIPELINE_H)])
    found = set()
    for test in tests_in(suite):
        reason = NEEDS.get(test.id())
        if reason:
            found.add(test.id())
            name = test._testMethodName
            setattr(test, name, unittest.skip(f'CI: {reason}')(getattr(test, name)))
    missing = sorted(set(NEEDS) - found)
    if missing:
        print('Tests listed in NEEDS no longer exist; update scripts/run_ci_tests.py:', *missing, sep='\n  ')
        return 1
    result = unittest.TextTestRunner(verbosity=1).run(suite)
    return 0 if result.wasSuccessful() else 1


if __name__ == '__main__':
    sys.exit(main())
