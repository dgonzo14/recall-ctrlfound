import pytest

from scripts.evaluate_search import evaluate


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


def test_api_modes_take_turns_going_first():
    answer = {
        "passage_id": "answer", "filename": "notes.pdf", "page_number": 4, "text": TOPIC["evidence"][0],
    }
    calls = []

    def search(question, method):
        calls.append((question, method))
        return [answer]

    evaluate([TOPIC], {
        "semantic": lambda question: search(question, "semantic"),
        "reranked": lambda question: search(question, "reranked"),
    }, [answer])

    for wording, expected in (
        ("terms", ["semantic", "reranked", "semantic", "reranked", "semantic"]),
        ("plain", ["reranked", "semantic", "reranked", "semantic", "reranked"]),
    ):
        methods = [method for question, method in calls if question == TOPIC["questions"][wording]]
        assert methods[2::2] == expected


def test_missing_reference_stops_the_benchmark_before_search():
    wrong_page = {"passage_id": "wrong", "filename": "notes.pdf", "page_number": 3, "text": TOPIC["evidence"][0]}

    def search(_):
        pytest.fail("The benchmark must validate the answer excerpt before searching.")

    with pytest.raises(RuntimeError, match="No indexed passage contains this answer excerpt for map-projection"):
        evaluate([TOPIC], {"semantic": search}, [wrong_page])
