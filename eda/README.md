# Analiza wyników

Aktualny runner zapisuje `data/simulations.json` i `data/simulations.csv`. Pliki te są
lokalnymi artefaktami i nie trafiają do repozytorium. Do szybkiego podsumowania JSON:

```bash
python eda/summarize_export.py data/simulations.json
```

`win_rate` w podsumowaniu oznacza liczbę zwycięstw danej strategii podzieloną przez
liczbę jej wystąpień w partiach. Przy różnych konfiguracjach warto porównywać również
`config_id`, liczbę graczy i parametry, a nie tylko zagregowany wynik.

`game_analysis.ipynb` jest notebookiem historycznym. Odwołuje się do plików
`simulation_results/1cdd591f_macau_simulation.json` i
`simulation_results/1cdd591f_macau_simulation_results.json`, które nie są produkowane
przez obecny runner. Nie należy traktować tych odwołań jako odtwarzalnego źródła
danych. Nowe notebooki powinny wczytywać aktualny eksport JSON/CSV albo tabele
`simulation_experiments` i `simulation_games` z SQLite.
