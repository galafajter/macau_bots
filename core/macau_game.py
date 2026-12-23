
import random
from typing import Optional
from core import rules
from core.game_state import GameState
from core.game_master import GameMaster
from logger.game_logger import GameLogger
from database.database import MacauDatabase
from core.card import Card, Deck
from core.player import Player, AggressivePlayer, CautiousPlayer, RandomPlayer
from typing import List
from tqdm import tqdm


# Twardy limit ruchów partii: bezpiecznik (rzadkie oscylacje przy pustej talii)
# -- taka partia kończy się jak pat, z pełnym zapisem w bazie.
MAX_MOVES_PER_GAME = 1000


class MacauGame:

    def __init__(
        self,
        players: List[Player],
        number_of_cards_per_player: int,
        rng=None,
        starting_player: int = 0,
    ):
        if len(players) < 2:
            raise ValueError("Not enough players")
        if not 0 <= starting_player < len(players):
            raise ValueError("starting_player must point to an existing player")
        self.game_master: GameMaster = GameMaster()
        self.number_of_cards_per_player: int = number_of_cards_per_player
        self.rng = rng if rng is not None else random
        self.starting_player = starting_player
        self.game_state: GameState = self.__create_initial_game_state(players)

    def __create_initial_game_state(self, players: List[Player]) -> GameState:

        # create deck
        deck = Deck(rng=self.rng)
        cards_to_deal, first_card = self.__deal_cards(deck, len(players))

        # deal cards for players
        for i, player_cards in enumerate(cards_to_deal):
            players[i].hand = player_cards

        # put the start card on the stack
        deck.put_on_stack(first_card)

        state = GameState(deck=deck, players=players, current_player_index=self.starting_player)

        return state

    def __deal_cards(self, deck: Deck, players_num: int) -> tuple[List[List[Card]], Card]:
        cards_to_deal = self.number_of_cards_per_player * players_num

        # TODO adjusting number of decks based on `players_number`
        if cards_to_deal + 1 > len(deck.drawing_cards):
            raise ValueError("Too much players for one deck")

        cards_for_players: List[List[Card]] = [[] for _ in range(players_num)]

        for i in range(cards_to_deal):
            cards_for_players[i % players_num].append(deck.draw_from_deck())

        first_card_index = next(
            (
                index
                for index in range(len(deck.drawing_cards) - 1, -1, -1)
                if rules.is_first_card_allowed(deck.drawing_cards[index])
            ),
            None,
        )
        if first_card_index is None:
            raise ValueError("No passive card available to start the game")
        first_card: Card = deck.drawing_cards.pop(first_card_index)

        return cards_for_players, first_card

    def play(self, game_logger) -> Optional[str]:
        move_num = 1

        game_logger.init_log(self.game_state)

        while True:

            game_logger.in_game_log_before(self.game_state, move_num)
            hand_before = list(self.game_state.current_player.hand)

            self.game_master.process_turn(self.game_state)
            self.game_state.annotate_action(hand_before)

            game_logger.in_game_log_after(self.game_state)

            for pos, player in enumerate(self.game_state.players):
                if len(player.hand) == 0:
                    game_logger.endgame_log(winner_pos=pos, total_moves=move_num)

                    return player.name

            # pat: nikt nie może zagrać ani dobrać i nic nie zmieni już stanu
            if self._is_stalemate():
                game_logger.endgame_log(winner_pos=None, total_moves=move_num)

                return "stalemate"

            # bezpiecznik na przebiegi patowe z osylacją (karta krąży stos<->ręka)
            if move_num >= MAX_MOVES_PER_GAME:
                game_logger.endgame_log(winner_pos=None, total_moves=move_num)

                return "stalemate"

            move_num += 1

    def _is_stalemate(self) -> bool:
        """Warunek patu: talia wyczerpana, nikt nie ma legalnego ruchu i
        w silniku nie wisi nic, co samo wygaśnie (blokady, wojny, żądania).

        Wykonuje się co turę; czeka, aż efekty wygasną, więc nie ma fałszywych
        alarmów (np. gracz w pauzie po 4 z kartą pasującą do stosu).
        """
        state = self.game_state
        deck = state.deck

        if deck.drawing_cards or len(deck.stack_of_placed_cards) > 1:
            return False  # można jeszcze dobierać kartę

        if (state.block_count
                or state.cards_to_draw
                or state.demanded_suit is not None
                or state.demanded_value is not None
                or state.demand_turns_left
                or state.blocked_turns_per_player):
            return False  # wiszą efekty -- poczekamy na ich wygaśnięcie

        playable = self.game_master.get_playable_card(state)
        for player in state.players:
            if any(card in playable for card in player.hand):
                return False  # ktoś ma legalny ruch

        return True


if __name__ == "__main__":
    db = MacauDatabase("macau.db")
    logger = GameLogger(db_instance=db)

    players = [CautiousPlayer("Cautious"), AggressivePlayer("Aggressive"), RandomPlayer("Random")]
    for idx in tqdm(range(1000)):
        game = MacauGame(players=players, number_of_cards_per_player=5)
        
        game.play(logger)
        
        players = players[-1:] + players[:-1]