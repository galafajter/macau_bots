from typing import Optional

from core.card import Card
from core.engine_utils import evaluate_action
from core.game_state import GameState
from core.heuristics import best_card_by_weights, card_features, score_features


Genome = tuple[float, float, float, float]


def _random_genome(rng) -> Genome:
    return (rng.random(), rng.random(), rng.random(), rng.random())


def _crossover(first: Genome, second: Genome, rng) -> Genome:
    return (
        first[0] if rng.random() < 0.5 else second[0],
        first[1] if rng.random() < 0.5 else second[1],
        first[2] if rng.random() < 0.5 else second[2],
        first[3] if rng.random() < 0.5 else second[3],
    )


def _mutate(genome: Genome, rng, mutation_rate: float) -> Genome:
    mutated = []
    for gene in genome:
        if rng.random() < mutation_rate:
            gene = min(1.0, max(0.0, gene + rng.gauss(0.0, 0.15)))
        mutated.append(gene)
    return (mutated[0], mutated[1], mutated[2], mutated[3])


def _tournament(population: list[Genome], fitness: dict[Genome, float], rng) -> Genome:
    contenders = rng.sample(population, k=min(2, len(population)))
    return max(contenders, key=lambda genome: fitness[genome])


def genetic_action(
    state: GameState,
    root_index: int,
    rng,
    playable_hand: list[Card],
    population_size: int = 8,
    generations: int = 3,
    mutation_rate: float = 0.15,
    elite_size: int = 2,
    rollouts: int = 0,
    rollout_moves: int = 20,
) -> Optional[Card]:
    if population_size < 1:
        raise ValueError("population_size must be positive")
    if generations < 0:
        raise ValueError("generations must be non-negative")
    if not 0.0 <= mutation_rate <= 1.0:
        raise ValueError("mutation_rate must be between 0 and 1")
    if not 1 <= elite_size <= population_size:
        raise ValueError("elite_size must be between 1 and population_size")
    if rollouts < 0 or rollout_moves < 0:
        raise ValueError("rollouts and rollout_moves must be non-negative")
    if not playable_hand:
        return None

    hand = list(state.players[root_index].hand)
    top_card = state.deck.top_stack_card
    cache: dict[Genome, tuple[float, Card]] = {}

    def evaluate(genome: Genome) -> tuple[float, Card]:
        if genome not in cache:
            action = best_card_by_weights(hand, playable_hand, top_card, genome)
            if action is None:
                raise RuntimeError("A non-empty playable hand must produce an action")
            heuristic_fitness = score_features(card_features(hand, action, top_card), genome)
            fitness = heuristic_fitness
            if rollouts:
                fitness += evaluate_action(
                    state,
                    action,
                    root_index,
                    rng,
                    rollouts=rollouts,
                    max_moves=rollout_moves,
                    determinize=True,
                )
            cache[genome] = (fitness, action)
        return cache[genome]

    seed_genomes: list[Genome] = [
        (0.25, 0.25, 0.25, 0.25),
        (0.60, 0.20, 0.10, 0.10),
        (0.10, 0.60, 0.20, 0.10),
        (0.20, 0.20, 0.50, 0.10),
    ]
    population = [
        seed_genomes[index] if index < len(seed_genomes) else _random_genome(rng)
        for index in range(population_size)
    ]

    for _ in range(generations):
        fitness = {genome: evaluate(genome)[0] for genome in population}
        ranked = sorted(population, key=lambda genome: fitness[genome], reverse=True)
        next_population = ranked[:elite_size]
        while len(next_population) < population_size:
            first_parent = _tournament(population, fitness, rng)
            second_parent = _tournament(population, fitness, rng)
            child = _crossover(first_parent, second_parent, rng)
            next_population.append(_mutate(child, rng, mutation_rate))
        population = next_population

    best_genome = max(population, key=lambda genome: evaluate(genome)[0])
    return evaluate(best_genome)[1]
