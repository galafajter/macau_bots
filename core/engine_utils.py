import copy
import hashlib
import json
import random
from typing import Optional

from core import rules
from core.card import Card
from core.game_master import GameMaster
from core.game_state import GameState
from core.player import RandomPlayer


def card_key(card: Card) -> str:
    return f"{card.value.name}_{card.suit.name}"


def winner_index(state: GameState) -> Optional[int]:
    for index, player in enumerate(state.players):
        if not player.hand:
            return index
    return None


def is_stalemate(state: GameState, game_master: Optional[GameMaster] = None) -> bool:
    if winner_index(state) is not None:
        return False
    game_master = game_master or GameMaster()
    deck = state.deck
    if deck.drawing_cards or len(deck.stack_of_placed_cards) > 1:
        return False
    if (
        state.block_count
        or state.cards_to_draw
        or state.demanded_suit is not None
        or state.demanded_value is not None
        or state.demand_turns_left
        or state.blocked_turns_per_player
    ):
        return False
    playable = game_master.get_playable_card(state)
    return not any(card in playable for player in state.players for card in player.hand)


def terminal_rewards(state: GameState, game_master: Optional[GameMaster] = None) -> Optional[list[float]]:
    winner = winner_index(state)
    if winner is not None:
        return [1.0 if index == winner else 0.0 for index in range(len(state.players))]
    if is_stalemate(state, game_master):
        return [0.5 for _ in state.players]
    return None


def terminal_reward(state: GameState, root_index: int, game_master: Optional[GameMaster] = None) -> Optional[float]:
    rewards = terminal_rewards(state, game_master)
    return rewards[root_index] if rewards is not None else None


def clone_state(state: GameState, rng) -> GameState:
    cloned = copy.copy(state)
    cloned.deck = copy.copy(state.deck)
    cloned.deck.drawing_cards = list(state.deck.drawing_cards)
    cloned.deck.stack_of_placed_cards = list(state.deck.stack_of_placed_cards)
    cloned.deck.rng = rng
    cloned.players = []
    for player in state.players:
        cloned_player = RandomPlayer(player.name, rng=rng)
        cloned_player.hand = list(player.hand)
        cloned_player.playable_hand = list(player.playable_hand)
        cloned_player.params = copy.deepcopy(player.params)
        cloned.players.append(cloned_player)
    cloned.blocked_turns_per_player = dict(state.blocked_turns_per_player)
    cloned.last_affected_cards = list(state.last_affected_cards)
    return cloned


def _hidden_cards(state: GameState, viewer_index: int) -> list[Card]:
    cards = [
        card
        for index, player in enumerate(state.players)
        if index != viewer_index
        for card in player.hand
    ]
    cards.extend(state.deck.drawing_cards)
    return cards


def determinize_state(state: GameState, viewer_index: int, rng) -> GameState:
    if not 0 <= viewer_index < len(state.players):
        raise ValueError("viewer_index must point to an existing player")
    cloned = clone_state(state, rng)
    visible = list(state.players[viewer_index].hand) + list(state.deck.stack_of_placed_cards)
    visible_keys = {(card.suit, card.value) for card in visible}
    if len(visible_keys) != len(visible):
        return cloned

    hidden_indices = [index for index in range(len(state.players)) if index != viewer_index]
    hidden_count = sum(len(state.players[index].hand) for index in hidden_indices) + len(state.deck.drawing_cards)
    unknown = [card for card in rules.all_cards() if (card.suit, card.value) not in visible_keys]
    actual_hidden = _hidden_cards(state, viewer_index)
    if len(unknown) >= hidden_count:
        pool = list(unknown) if len(unknown) == hidden_count else rng.sample(unknown, hidden_count)
    elif len(actual_hidden) == hidden_count:
        pool = actual_hidden
    else:
        return cloned

    pool = list(pool)
    rng.shuffle(pool)
    offset = 0
    for player in cloned.players:
        player.playable_hand = []
    for index in hidden_indices:
        size = len(state.players[index].hand)
        cloned.players[index].hand = pool[offset:offset + size]
        offset += size
    cloned.deck.drawing_cards = pool[offset:]
    return cloned


def legal_actions(
    state: GameState,
    game_master: Optional[GameMaster] = None,
    include_pass: bool = True,
) -> list[Optional[Card]]:
    game_master = game_master or GameMaster()
    if terminal_rewards(state, game_master) is not None:
        return []
    if state.current_player_index in state.blocked_turns_per_player:
        return [None]
    playable = game_master.get_playable_card(state)
    cards = [card for card in state.current_player.hand if card in playable]
    actions = cards + ([None] if include_pass else [])
    return actions or [None]


def apply_action(state: GameState, action: Optional[Card], rng) -> GameState:
    cloned = clone_state(state, rng)
    game_master = GameMaster()
    if terminal_rewards(cloned, game_master) is not None:
        raise ValueError("Cannot apply an action to a terminal state")
    game_master.process_turn(cloned, forced_move=action)
    return cloned


def _timeout_rewards(state: GameState) -> list[float]:
    hand_sizes = [len(player.hand) for player in state.players]
    largest_hand = max(hand_sizes, default=0)
    if largest_hand == 0:
        return [0.5 for _ in state.players]
    return [1.0 - size / largest_hand for size in hand_sizes]


def rollout_rewards(state: GameState, rng, max_moves: int) -> list[float]:
    if max_moves < 0:
        raise ValueError("max_moves must be non-negative")
    cloned = clone_state(state, rng)
    game_master = GameMaster()
    for _ in range(max_moves):
        rewards = terminal_rewards(cloned, game_master)
        if rewards is not None:
            return rewards
        game_master.process_turn(cloned)
    rewards = terminal_rewards(cloned, game_master)
    return rewards if rewards is not None else _timeout_rewards(cloned)


def rollout(state: GameState, root_index: int, rng, max_moves: int) -> float:
    return rollout_rewards(state, rng, max_moves)[root_index]


def evaluate_action(
    state: GameState,
    action: Optional[Card],
    root_index: int,
    rng,
    rollouts: int = 1,
    max_moves: int = 40,
    determinize: bool = True,
) -> float:
    if rollouts < 1:
        raise ValueError("Rollouts must be positive")
    if not 0 <= root_index < len(state.players):
        raise ValueError("root_index must point to an existing player")
    total = 0.0
    for _ in range(rollouts):
        world = determinize_state(state, root_index, rng) if determinize else clone_state(state, rng)
        next_state = apply_action(world, action, rng)
        total += rollout(next_state, root_index, rng, max_moves)
    return total / rollouts


def state_fingerprint(state: GameState) -> str:
    payload = {
        "current_player": state.current_player_index,
        "turn_direction": state.turn_direction,
        "deck": [card_key(card) for card in state.deck.drawing_cards],
        "stack": [card_key(card) for card in state.deck.stack_of_placed_cards],
        "hands": [[card_key(card) for card in player.hand] for player in state.players],
        "players": [
            {
                "name": player.name,
                "strategy": player.get_strategy_name(),
                "params": player.get_params(),
            }
            for player in state.players
        ],
        "demanded_suit": state.demanded_suit.name if state.demanded_suit else None,
        "demanded_value": state.demanded_value.name if state.demanded_value else None,
        "demand_turns_left": state.demand_turns_left,
        "cards_to_draw": state.cards_to_draw,
        "block_count": state.block_count,
        "blocked_turns": dict(sorted(state.blocked_turns_per_player.items())),
        "effect_active": state.effect_active,
        "execute_effect": state.execute_effect,
        "skip_turn": state.skip_turn,
        "action": state.action,
        "last_affected_cards": [card_key(card) for card in state.last_affected_cards],
        "lucky_drawn": state.lucky_drawn,
        "played_card": card_key(state.played_card) if state.played_card is not None else None,
        "last_mover_index": state.last_mover_index,
    }
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def random_seed(*parts) -> int:
    canonical = json.dumps(list(parts), sort_keys=True, separators=(",", ":"), default=str).encode("utf-8")
    return int.from_bytes(hashlib.sha256(canonical).digest()[:8], "big") & ((1 << 63) - 1)


def make_rng(*parts) -> random.Random:
    return random.Random(random_seed(*parts))
