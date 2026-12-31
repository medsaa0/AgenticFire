# AgenticFire

## Phase 1 — Collecte et intégration des données

AgenticFire est une plateforme intelligente de surveillance et d'analyse des incendies de forêt au Maroc.

Cette première phase consiste à collecter, nettoyer, valider et intégrer des données réelles provenant de cinq sources satellitaires et météorologiques.

L'objectif est de construire une base de données géospatiale fiable pour les futures phases de détection, d'analyse et de prédiction des risques d'incendie.

---

## 1. Zone géographique

L'étude couvre une zone rectangulaire définie selon le système de coordonnées WGS84 :

| Paramètre | Valeur |
|---|---:|
| Longitude Ouest | -13° |
| Latitude Sud | 20° |
| Longitude Est | -1° |
| Latitude Nord | 36° |

Cette zone comprend également certaines parties des pays voisins et de l'océan. Aucun filtre basé sur les frontières administratives n'est appliqué.

---

## 2. Sources de données

La pipeline exploite cinq sources complémentaires :

| Source | Données collectées | Résolution spatiale |
|---|---|---|
| NASA FIRMS | Détections thermiques VIIRS | 375 m |
| Open-Meteo | Données météorologiques horaires | Environ 9 à 25 km |
| NASA POWER | Données météorologiques et climatiques | Grille native du modèle |
| Copernicus Sentinel-2 | Images satellitaires et NDVI | 10 m |
| NASA MODIS MCD64A1 | Historique des surfaces brûlées | 500 m nominal |

### 2.1. NASA FIRMS

Documentation : https://firms.modaps.eosdis.nasa.gov/api/

Collecte des détections VIIRS provenant de trois satellites :

- Suomi-NPP
- NOAA-20
- NOAA-21

Principales variables : latitude, longitude, date, heure, satellite, confiance, FRP et températures de brillance.

L'accès à l'API nécessite une clé gratuite NASA FIRMS (`MAP_KEY`).

### 2.2. Open-Meteo

Documentation : https://open-meteo.com/en/docs/historical-weather-api

Collecte des données météorologiques horaires :

- Température à 2 mètres.
- Humidité relative.
- Vitesse et direction du vent.
- Précipitations.
- Pluie.
- Température ressentie.

Les observations sont conservées en UTC avec leurs coordonnées géographiques.

### 2.3. NASA POWER

Documentation : https://power.larc.nasa.gov/docs/services/api/temporal/hourly/

Collecte des paramètres météorologiques suivants :

- T2M : température.
- RH2M : humidité relative.
- WS10M : vitesse du vent.
- PRECTOTCORR : précipitations corrigées.

Les données sont demandées en UTC et conservent leurs unités d'origine.

### 2.4. Copernicus Sentinel-2

Catalogue : https://stac.dataspace.copernicus.eu/v1/

Utilisation des images Sentinel-2 L2A pour analyser les conditions de végétation.

Les bandes spectrales utilisées sont :

- B04 : bande rouge (RED).
- B08 : proche infrarouge (NIR).

L'indice NDVI est calculé selon la formule :

NDVI = (B08 - B04) / (B08 + B04)

Les images sont filtrées selon leur couverture nuageuse et la qualité des pixels. Les résultats sont conservés sous forme de rasters géoréférencés.

### 2.5. NASA MODIS — Burned Area

Produit : MCD64A1 Collection 6.1

Documentation : https://lpdaac.usgs.gov/products/mcd64a1v061/

Cette source fournit des informations historiques sur les surfaces brûlées :

- Date estimée de brûlage.
- Coordonnées des pixels.
- Jour de brûlage.
- Incertitude.
- Informations de qualité (QA).

Les données sont récupérées via le service ORNL DAAC :

https://modis.ornl.gov/data/modis_webservice.html

Une détection thermique FIRMS ne constitue pas automatiquement une surface brûlée confirmée. Les deux sources sont donc traitées indépendamment.

---
