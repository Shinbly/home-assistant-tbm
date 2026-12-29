# TBM Bordeaux pour Home Assistant

Les prochains trams de Bordeaux (TBM) dans Home Assistant, en temps réel.

Intégration non officielle, basée sur les
[données ouvertes de Bordeaux Métropole](https://transport.data.gouv.fr/datasets/offres-de-services-bus-tramway-gtfs).

## Installation

1. Dans HACS, ouvrez **Dépôts personnalisés** et ajoutez
   `https://github.com/Shinbly/home-assistant-tbm`, de type **Intégration**.
2. Installez **TBM Bordeaux**, puis redémarrez Home Assistant.
3. Dans **Paramètres > Appareils et services**, ajoutez l'intégration
   **TBM Bordeaux**. La clé d'API publique est déjà remplie.
4. Sur l'intégration, cliquez sur **Ajouter un arrêt de tram**. L'arrêt le plus
   proche de chez vous est présélectionné ; choisissez ensuite les directions.

## Entités

Chaque arrêt est un appareil, avec un capteur par ligne et par direction :
par exemple *Quinconces Tram C vers Les Pyrénées*.

L'état est l'heure de départ du prochain tram (Home Assistant l'affiche sous la
forme « dans 4 minutes »). Il est inconnu quand aucun tram n'est confirmé dans
l'heure qui vient.

| Attribut | Contenu |
| --- | --- |
| `line` | Ligne, par exemple `Tram C` |
| `destination` | Terminus de ce tram |
| `delay` | Retard en minutes, négatif s'il est en avance |
| `departures` | Les 3 prochains départs : `time`, `scheduled`, `destination`, `realtime`, `delay` |

Un tram sans horaire temps réel (`realtime: false`) est souvent supprimé : il
figure dans `departures`, mais n'est jamais l'état du capteur.

Les horaires sont relus toutes les 30 secondes. Si TBM ne répond plus, les
derniers connus restent affichés 3 minutes, puis les capteurs deviennent
indisponibles.

## Exemple

Prévenir 5 minutes avant le prochain tram :

```yaml
triggers:
  - trigger: template
    value_template: >
      {% set tram = states('sensor.quinconces_tram_c_vers_les_pyrenees') | as_datetime %}
      {{ tram is not none and tram - now() < timedelta(minutes=5) }}
```

## Développement

```sh
uv venv && uv pip install pytest-homeassistant-custom-component ruff
uv run --no-project pytest
```
