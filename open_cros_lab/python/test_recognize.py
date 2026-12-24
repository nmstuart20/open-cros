from recognize import errors, words


def test_errors_count_changed_missing_and_added_words():
    truth = words("The quick brown fox, it's a FOX.")
    assert truth == ["the", "quick", "brown", "fox", "it's", "a", "fox"]
    assert errors(truth, truth) == 0
    assert errors(truth, words("the quick brown box it's fox")) == 2
    assert errors(truth, words("well the quick brown fox it's a fox")) == 1
    assert errors(truth, []) == 7
    # Inventing a long story is no worse than hearing nothing.
    assert errors(truth, ["no"] * 50) == 7
