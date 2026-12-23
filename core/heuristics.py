from collections import Counter

from core import rules
from core.card import Card, Value


def suit_balance(hand: list[Card]) -> float:
    if not hand:
        return 1.0
    counts = Counter(card.suit for card in hand)
    return 1.0 - max(counts.values()) / len(hand)


def mobility(hand: list[Card], top_card: Card) -> float:
    if not hand:
        return 1.0
    playable = [
        card
        for card in hand
        if card.value == Value.QUEEN or card.suit == top_card.suit or card.value == top_card.value
    ]
    return len(playable) / len(hand)


def functional_risk(card: Card) -> float:
    if not rules.is_functional(card):
        return 0.0
    risks = {
        Value.TWO: 0.45,
        Value.THREE: 0.60,
        Value.FOUR: 0.70,
        Value.JACK: 0.55,
        Value.QUEEN: 0.20,
        Value.KING: 0.90,
        Value.ACE: 0.40,
    }
    return risks.get(card.value, 0.0)


def card_features(hand: list[Card], card: Card, top_card: Card) -> tuple[float, float, float, float]:
    remaining = [candidate for candidate in hand if candidate != card]
    return (
        mobility(remaining, card),
        suit_balance(remaining),
        0.0 if rules.is_functional(card) else 1.0,
        functional_risk(card),
    )


def score_features(features: tuple[float, float, float, float], weights: tuple[float, ...]) -> float:
    mobility_score, balance_score, passive_score, risk_score = features
    return (
        weights[0] * mobility_score
        + weights[1] * balance_score
        + weights[2] * passive_score
        - weights[3] * risk_score
    )


def best_card_by_weights(
    hand: list[Card],
    playable_hand: list[Card],
    top_card: Card,
    weights: tuple[float, ...],
) -> Card | None:
    if not playable_hand:
        return None
    return max(
        playable_hand,
        key=lambda card: score_features(card_features(hand, card, top_card), weights),
    )
