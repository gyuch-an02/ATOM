from eval.one_change import run


def test_changing_one_value_changes_the_judgment():
    """The 개인화 claim in one place: same user, time and data, one profile value changed."""
    assert [(r["before"], r["after"]) for r in run()] == [("ask", "silent"), ("batch_only", "notify"), ("share", "silent")]
