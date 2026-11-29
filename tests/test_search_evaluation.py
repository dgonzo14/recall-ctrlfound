import pytest

from scripts.evaluate_search import evaluate


TOPIC = {
    "id": "map-projection",
    "filename": "notes.pdf",
    "page": 4,
    "questions": {"terms": "What is defining a projection?", "plain": "Why didn't the coordinates change?"},
    "evidence": ["Defining a projection only writes metadata."],
}


def test_expected_page_is_not_enough_for_an_answer_hit():
    page_only = {
        "passage_id": "same-page", "filename": "notes.pdf", "page_number": 4,
        "text": "Web Mercator is used for web basemaps.",
    }
    answer = {
        "passage_id": "answer", "filename": "notes.pdf", "page_number": 4,
        "text": "DEFINING a projection\nonly writes metadata.",
    }
    other_pdf = dict(answer, passage_id="other", filename="other.pdf")
    results = evaluate([TOPIC], {
        "semantic": lambda _: [page_only, other_pdf, answer],
        "keyword": lambda _: [page_only],
    }, [page_only, answer, other_pdf])

    assert len(results) == 4
    for row in results:
        assert len(row["runs"]) == 5
        for run in row["runs"]:
            assert run["page_rank"] == 1
            assert run["answer_rank"] == (3 if row["method"] == "semantic" else None)


def test_missing_reference_stops_the_benchmark_before_search():
    wrong_page = {"passage_id": "wrong", "filename": "notes.pdf", "page_number": 3, "text": TOPIC["evidence"][0]}

    def search(_):
        pytest.fail("The benchmark must validate the answer excerpt before searching.")

    with pytest.raises(RuntimeError, match="No indexed passage contains this answer excerpt for map-projection"):
        evaluate([TOPIC], {"semantic": search}, [wrong_page])
