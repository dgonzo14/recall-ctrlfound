import pytest

from scripts.evaluate_search import evaluate, report_lines


TOPIC = {
    "id": "map-projection",
    "filename": "notes.pdf",
    "page": 4,
    "questions": {"terms": "What is defining a projection?", "plain": "Why didn't the coordinates change?"},
    "evidence": ["Defining a projection only writes metadata."],
}


@pytest.mark.parametrize("rerank", [False, True])
def test_expected_page_is_not_enough_for_an_answer_hit(rerank):
    page_only = {
        "passage_id": "same-page", "filename": "notes.pdf", "page_number": 4,
        "text": "Web Mercator is used for web basemaps.",
    }
    answer = {
        "passage_id": "answer", "filename": "notes.pdf", "page_number": 4,
        "text": "DEFINING a projection\nonly writes metadata.",
    }
    other_pdf = dict(answer, passage_id="other", filename="other.pdf")
    searches = {
        "semantic": lambda _: [page_only, other_pdf, answer],
        "keyword": lambda _: [page_only],
    }
    answer_ranks = {"semantic": 3, "keyword": None}
    if rerank:
        searches["reranked"] = lambda _: [answer, page_only, other_pdf]
        answer_ranks["reranked"] = 1
    results = evaluate([TOPIC], searches, [page_only, answer, other_pdf])

    assert len(results) == 2 * len(searches)
    for row in results:
        assert len(row["runs"]) == 5
        for run in row["runs"]:
            assert run["page_rank"] == 1
            assert run["answer_rank"] == answer_ranks[row["method"]]


@pytest.mark.parametrize("changed_fields", [{"passage_id": "other"}, {"score": 0.5}])
def test_reranking_comparison_rejects_changed_passages(changed_fields):
    answer = {
        "passage_id": "answer", "filename": "notes.pdf", "page_number": 4,
        "text": TOPIC["evidence"][0], "score": 0.8,
    }
    reranked = dict(answer, **changed_fields)

    with pytest.raises(RuntimeError, match="Reranking changed candidates or passage fields"):
        evaluate([TOPIC], {
            "semantic": lambda _: [answer],
            "reranked": lambda _: [reranked],
        }, [answer, reranked])


def test_methods_take_turns_going_first_and_reverse_each_round():
    answer = {
        "passage_id": "answer", "filename": "notes.pdf", "page_number": 4, "text": TOPIC["evidence"][0],
    }
    calls = []

    def search(method):
        def run(question):
            calls.append((question, method[0]))
            return [answer]
        return run

    evaluate([TOPIC], {method: search(method) for method in ("semantic", "reranked", "keyword")}, [answer])

    # One warm-up round, then five timed rounds whose order reverses each time.
    for wording, rounds in (
        ("terms", ["srk", "srk", "krs", "srk", "krs", "srk"]),
        ("plain", ["krs", "krs", "srk", "krs", "srk", "krs"]),
    ):
        methods = "".join(method for question, method in calls if question == TOPIC["questions"][wording])
        assert methods == "".join(rounds)


def test_rank_changes_leave_out_questions_neither_mode_answered():
    page_only = {"passage_id": "page", "filename": "notes.pdf", "page_number": 4, "text": "Unrelated text."}
    answer = {"passage_id": "answer", "filename": "notes.pdf", "page_number": 4, "text": TOPIC["evidence"][0]}
    answered = TOPIC["questions"]["terms"]

    def semantic(question):
        return [page_only, answer] if question == answered else [page_only]

    def reranked(question):
        return [answer, page_only] if question == answered else [page_only]

    records = evaluate([TOPIC], {"semantic": semantic, "reranked": reranked, "keyword": lambda _: [page_only]},
                       [page_only, answer])
    uploads = [{"filename": "notes.pdf", "page_count": 4, "passage_count": 2, "upload_to_ready_ms": 1000}]
    summary = next(line for line in report_lines("c", "m", uploads, records) if line.startswith("With reranking"))
    assert "higher on 1 questions, lower on 0, and stayed at the same rank on 0." in summary
    assert "Neither mode found a labelled answer for 1." in summary


def test_missing_reference_stops_the_benchmark_before_search():
    wrong_page = {"passage_id": "wrong", "filename": "notes.pdf", "page_number": 3, "text": TOPIC["evidence"][0]}

    def search(_):
        pytest.fail("The benchmark must validate the answer excerpt before searching.")

    with pytest.raises(RuntimeError, match="No indexed passage contains this answer excerpt for map-projection"):
        evaluate([TOPIC], {"semantic": search}, [wrong_page])
