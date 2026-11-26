import pytest

from app.shares import OfferShare, ShareError, rebalance, split_evenly, validate_for_push


def shares(offers):
    return [o.share for o in rebalance(offers)]


@pytest.mark.parametrize(
    "n,expected",
    [
        (1, [100]),
        (2, [50, 50]),
        (3, [34, 33, 33]),
        (4, [25, 25, 25, 25]),
        (5, [20, 20, 20, 20, 20]),
        (6, [17, 17, 17, 17, 16, 16]),
        (7, [15, 15, 14, 14, 14, 14, 14]),
    ],
)
def test_even_split_like_in_video(n, expected):
    assert split_evenly(100, n) == expected
    assert sum(expected) == 100


def test_removed_offer_gets_zero_and_others_rebalance():
    offers = [OfferShare(1), OfferShare(2), OfferShare(3), OfferShare(4, removed=True)]
    assert shares(offers) == [34, 33, 33, 0]


def test_pinned_share_is_kept_rest_split():
    # кадр из видео: закреплён 25%, двое других делят 75 → 38/37
    offers = [OfferShare(1), OfferShare(2), OfferShare(3, share=25, pinned=True), OfferShare(4, removed=True)]
    assert shares(offers) == [38, 37, 25, 0]


def test_removed_offer_loses_pin():
    offers = [OfferShare(1, share=70, pinned=True, removed=True), OfferShare(2)]
    rebalance(offers)
    assert offers[0].pinned is False and offers[0].share == 0
    assert offers[1].share == 100


def test_pinned_over_100_is_rejected():
    with pytest.raises(ShareError):
        rebalance([OfferShare(1, share=80, pinned=True), OfferShare(2, share=30, pinned=True)])


def test_all_pinned_must_sum_to_100():
    offers = rebalance([OfferShare(1, share=60, pinned=True), OfferShare(2, share=30, pinned=True)])
    with pytest.raises(ShareError, match="90%"):
        validate_for_push(offers)


def test_pinned_100_leaves_zero_for_others():
    offers = [OfferShare(1, share=100, pinned=True), OfferShare(2), OfferShare(3)]
    assert shares(offers) == [100, 0, 0]


def test_cannot_push_empty_stream():
    with pytest.raises(ShareError):
        validate_for_push(rebalance([OfferShare(1, removed=True)]))


def test_cannot_push_duplicates():
    with pytest.raises(ShareError):
        validate_for_push(rebalance([OfferShare(1), OfferShare(1)]))
