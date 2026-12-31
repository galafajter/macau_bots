# macau_bots

Silnik gry karcianej **Makao** w Pythonie z botami, odtwarzalnymi symulacjami
i historią partii w SQLite. Projekt zawiera odtwarzalne symulacje oraz tablicowy baseline
uczenia ze wzmocnieniem (Monte Carlo control); deep RL nie jest jeszcze implementowany.

## Zaimplementowane zasady

Jedno źródło prawdy o kartach: [`core/rules.py`](core/rules.py).

| Karta | Efekt |
|---|---|
| 2, 3 | **Wojna** — kara dobierania (kumuluje się), obrona kartą wojenną lub Damą |
| 4 | **Blokada** — następny gracz pauzuje 1 turę na każdą 4 w łańcuchu (obrona: 4, Dama); *bez dobierania* |
| Walet | **Żądanie wartości** (karty pasywnej) — obowiązuje okrążenie |
| Dama | Karta „na wszystko”; niweluje aktywny efekt |
| Król ♥ / ♠ | **Wojna +5**; Król ♦/♣ jest pasywny; ♠ odwraca kierunek gry |
| As | **Żądanie koloru** — obowiązuje okrążenie |

**Szczęśliwa karta**: gdy aktywny jest efekt (wojna / żądanie) i gracz nie ma
odpowiedzi w ręce, dobiera **jedną kartę próbną** — jeśli jest legalną odpowiedzią,
*może* ją położyć. Szczegóły: `GameMaster._offer_lucky_card`.

**Pat**: gdy talia jest wyczerpana i nikt nie może nic zrobić, partia kończy się
`"stalemate"`. Limit ruchów zabezpiecza również przed oscylacją stanu.

## Strategie

| Strategia | Zachowanie |
|---|---|
| `Random` | Losowa legalna karta. |
| `Aggressive` | Preferuje karty funkcyjne. |
| `Cautious` | Preferuje karty pasywne. |
| `Threshold` | Agresja przy małej ręce, ostrożność powyżej progu. |
| `DualThreshold` | Agresja przy dolnym i górnym progu, ostrożność między nimi. |
| `Balancing` | Wybiera legalną kartę z najliczniej reprezentowanego koloru **całej ręki**. |
| `ChangeSuit` | Przy jednoznacznie dominującym kolorze chętniej gra Asa i żąda tego koloru. |
| `Bayesian` | Beta–Bernoulli posterior na podstawie budżetowanych rolloutów; opcjonalny Thompson sampling. |
| `Genetic` | Populacja wag heurystyki z elitą, selekcją turniejową, krzyżowaniem i mutacją. |
| `MCTS` | Budżetowany UCT na klonach stanu z determinizacją i losowymi rolloutami. |
| `RL` | Tablicowy Monte Carlo control z epsilon-greedy, maską legalnych akcji i zapisem polityki JSON. |

Proste strategie zostały poprawione tak, aby zawsze usuwały wybraną kartę z rzeczywistej
ręki. `Threshold` i `DualThreshold` nie delegują już ruchu do obiektów z pustą ręką.

Zaawansowane strategie są **uproszczonymi baseline'ami**, a nie pełnymi solverami:

- Bayesian nie buduje pełnego modelu przeciwnika; estymuje wartość akcji z rolloutów.
- Genetic domyślnie optymalizuje heurystyczny fitness; rollouty można włączyć parametrem
  `rollouts`.
- MCTS wykonuje jedną determinizację na decyzję, ma limit głębokości i rolloutów oraz
  wektor nagród dla graczy. To nie jest pełny POMCP ani rozwiązanie gry z ukrytą informacją.
- RL używa zgrubnej obserwacji publicznej i kategorii legalnych kart. Nie buduje przekonania
  o rękach przeciwników z historii, nie uczy żądań kolorów/wartości (są heurystyczne) i nie
  gwarantuje lepszego wyniku niż baseline losowy.

Silnik wywołuje `make_move_with_state(state)`. Bazowa implementacja deleguje do
`make_move()`, więc starsze boty pozostają kompatybilne. Zaawansowane boty bez stanu
używają losowego fallbacku; właściwy algorytm potrzebuje stanu partii.

## Struktura

```text
core/
├── rules.py          # klasyfikacja kart funkcyjnych/pasywnych
├── card.py           # Card, Deck z opcjonalnym RNG
├── game_state.py     # stan partii
├── game_master.py    # tury, efekty, szczęśliwa karta, blokady
├── macau_game.py     # rozdanie, pętla partii, pat-guard
├── player.py         # interfejs Player i strategie
├── engine_utils.py   # klony, determinizacja, rollouty, hashe stanu
├── bayesian.py       # estymator Bayesian
├── genetic_search.py # algorytm genetyczny
├── mcts.py           # budżetowany MCTS
├── rl.py             # obserwacja RL, Q-tabela i serializacja polityki
└── heuristics.py     # wspólne cechy kart
simulations/         # konfiguracje, runner, SQLite, eksporty i trener RL
database/            # szczegółowy schemat GameLogger
logger/              # zapis ruch po ruchu
tests/               # testy reguł, strategii i reprodukowalności
eda/                 # analiza eksportów i notebooki
```

## Instalacja i testy

Python 3.12+:

```bash
pip install -r requirements.txt
pip install -r dev-requirements.txt
pytest -q
ruff check .
mypy core logger database simulations  # informational
```

## RL — tablicowy baseline Monte Carlo

`RLPlayer` zachowuje stary tryb `set_action(index)`. Tryb polityki włącza się przez
`policy` albo `policy_path`, a trening przez `training=True` lub trener; `MonteCarloRLPlayer`
jest wariantem, który zawsze używa polityki. Algorytm to **first-visit Monte Carlo control** z epsilon-greedy,
nie sieć neuronowa:

- nagroda terminalna to `+1` za wygraną, `-1` za przegraną i `0` za pat,
- `gamma` dyskontuje nagrodę względem kolejnych decyzji RL,
- `alpha` kontroluje aktualizację Q, a epsilon maleje liniowo między epizodami,
- akcje są kategoriami legalnych kart; przy remisie kategorii losowanie odbywa się z seedowanego RNG,
- gdy legalna karta istnieje, RL zawsze wybiera kartę; nie uczy dobrowolnego `pass` ani dobierania,
- obserwacja `public-tabular-v4` zawiera bucketowane cechy własnej ręki, publiczny stos,
  liczbę kart przeciwników, aktywne efekty i maskę dostępnych rodzin akcji, ale nie karty
  przeciwników ani kolejność talii,
- żądania po Asie i Walecie są heurystyczne, a nie wyuczone.

Trening i ewaluacja:

```bash
python -m simulations.rl_trainer \
  --episodes 500 --eval-games 100 \
  --opponents Random,Cautious --cards 5 --seed 42 \
  --epsilon-start 1.0 --epsilon-end 0.05 \
  --policy-out data/rl_policy.json \
  --report-out data/rl_report.json
```

Raport zawiera historię epizodów, `rules_version`, `baseline_evaluation` pustej polityki
i końcową `evaluation`. Obie ewaluacje używają tych samych seedów, epsilon jest wtedy zerowy, a seedy
treningu i ewaluacji mają osobne domeny. Można wznowić trening przez `--load-policy`; wtedy
`alpha` i `gamma` pochodzą z wczytanego pliku.
Porównanie przed/po jest opisem eksperymentu, nie dowodem poprawy; małe próbki i tablicowa
reprezentacja mogą dawać dużą wariancję lub overfitting.

Wytrenowaną politykę można też wybrać w zwykłym runnerze:

```bash
python -m simulations.simulation_without_replacement \
  --games 20 --players 2 --cards 5 --strategies RL,Random \
  --params '{"RL":{"policy_path":"data/rl_policy.json"}}' \
  --seed 123 --workers 2
```

Przy tworzeniu konfiguracji `policy_path` automatycznie dodaje `policy_sha256` do parametrów
i `config_id`. Niezgodność fingerprintu jest odrzucana. Plik musi być dostępny w każdym
workerze. `RL` bez `policy_path` jest polityką pustą (losowe remisy Q), a nie wytrenowanym
botem. Fingerprint jest SHA-256 kanonicznego JSON-a polityki, nie sumą surowych bajtów pliku.
Politykę należy stosować z wersją reguł zapisaną w raporcie treningowym.

Python API do samej ewaluacji:

```python
from core.rl import TabularMonteCarloPolicy
from simulations.rl_trainer import evaluate_policy

policy = TabularMonteCarloPolicy.load("data/rl_policy.json")
result = evaluate_policy(policy, games=100, opponents=("Random", "Cautious"), base_seed=999)
print(result["summary"])
```

## Odtwarzalne symulacje

Poniższa komenda naprawdę uruchamia partie, zapisuje metadane i tworzy oba eksporty:

```bash
python -m simulations.simulation_without_replacement \
  --games 100 --players 3,4 --cards 5 \
  --strategies Random,Aggressive,Cautious,Threshold,Balancing \
  --seed 42 --workers 2 \
  --db-path data/simulations.db \
  --json-out data/simulations.json \
  --csv-out data/simulations.csv
```

Przykład z budżetami zaawansowanych algorytmów:

```bash
python -m simulations.simulation_without_replacement \
  --games 20 --players 3 --strategies Random,Bayesian,Genetic,MCTS \
  --params '{"Bayesian":{"rollouts":2,"rollout_moves":20},"Genetic":{"population_size":6,"generations":2},"MCTS":{"simulations":8,"max_depth":2,"rollout_moves":20}}' \
  --workers 2
```

Domyślnie konfiguracje są kombinacjami strategii bez powtórzeń. `--permutations`
uwzględnia kolejność miejsc, a `--allow-replacement` pozwala powtarzać strategię.
`--strategies all` włącza również kosztowniejsze algorytmy. Parametry konstruktorów
są zapisywane w metadanych każdej partii.

Dla każdej partii runner:

- tworzy nowych graczy i niezależne strumienie RNG;
- wyprowadza seed z SHA-256 na podstawie `base_seed`, `config_id` i `game_index`;
- ustawia `starting_player = game_index % player_count` (dla pełnego zrównoważenia
  liczba gier powinna być wielokrotnością liczby graczy);
- zapisuje wynik, liczbę ruchów, wersję reguł, parametry, `state_hash` i `trace_hash`;
- sortuje wyniki przed zapisem, więc `workers=1` i `workers=2` dają te same wyniki.

Ten sam seed, kod, konfiguracja i wersja reguł odtwarzają wyniki oraz hashe. Znacznik
czasu zapisu nie jest częścią eksportu, więc ponowny eksport jest bajtowo identyczny.

SQLite używa tabel `simulation_experiments` i `simulation_games`, oddzielnych od
szczegółowych tabel `games`, `moves` i `game_cards` używanych przez `GameLogger`.
JSON zawiera pełną konfigurację, metadane i podsumowanie. CSV ma jeden wiersz na
gracza w partii, w tym `params_json`, `is_winner` i `is_stalemate`. Flaga
`--include-traces` dodaje pełne zdarzenia trace; ich hash jest zawsze zapisywany.

Python API:

```python
from simulations.config import build_configs
from simulations.runner import run_simulation

configs = build_configs([3], ["Random", "Aggressive", "Cautious"], cards=5)
run = run_simulation(configs, games_per_config=10, base_seed=42, workers=2)
print(run["experiment_id"], run["summary"])
```

## EDA

Po eksporcie można uruchomić:

```bash
python eda/summarize_export.py data/simulations.json
```

Raport `data/rl_report.json` zawiera natomiast historię treningu oraz wyniki baseline’u
i wytrenowanej polityki; nadaje się do wykresów nagrody i porównań ewaluacyjnych.

Starszy `eda/game_analysis.ipynb` odwołuje się do historycznych plików JSON, których
nie generuje obecny runner. Nowe analizy powinny używać eksportu opisanego powyżej;
szczegóły w `eda/README.md`.

## CI i konwencje

GitHub Actions uruchamia Ruff i pytest jako blokujące; mypy jest informacyjny.
Zasady gry zmienia się w `core/rules.py` / `GameMaster`. Nowa strategia dziedziczy
po `Player`; algorytmy przeszukujące stan nie mogą mutować rzeczywistych przeciwników
ani talii podczas ewaluacji.
