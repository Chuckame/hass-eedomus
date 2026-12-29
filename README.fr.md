# Intégration eedomus pour Home Assistant

[![HACS Validated](https://img.shields.io/badge/HACS-Validated-green.svg)](https://github.com/hacs/integration)
[![Version](https://img.shields.io/badge/version-0.15.1-blue.svg)](https://github.com/Dan4Jer/hass-eedomus/releases)
[![License](https://img.shields.io/badge/license-MIT-green.svg)](https://github.com/Dan4Jer/hass-eedomus/blob/main/LICENSE)
[![Release](https://img.shields.io/github/v/release/Dan4Jer/hass-eedomus?label=latest)](https://github.com/Dan4Jer/hass-eedomus/releases/latest)

**hass-eedomus** synchronise votre box **eedomus** avec **Home Assistant** : les périphériques eedomus (Z-Wave, Zigbee...) remontent comme des entités natives Home Assistant (sensors, lights, covers, climate...), sans remplacer la box. Les états et commandes passent par l'API eedomus, avec un système de mapping YAML pour adapter chaque périphérique à vos besoins.

[English version](README.md)

## Fonctionnalités

- **Entités natives** : sensors, binary sensors, lights, covers, climate, selects, scenes
- **Multi-box** : installez l'intégration une fois par box eedomus (chaque instance est préfixée et routée indépendamment)
- **Modes de connexion duaux** : pull (API eedomus) et/ou push (webhook proxy) - combinables
- **Mapping YAML des périphériques** : surchargez les mappings par défaut sans toucher au code
- **Récupération d'historique** : import des valeurs historiques du cloud eedomus (optionnel, cadencé)
- **Fallback PHP** : mécanisme de retry automatique pour les valeurs rejetées par la box
- **Capteurs de diagnostic** : temps API, volume de données par endpoint, temps de traitement
- **Services** : refresh, set_value, reload, température climate, nettoyage d'entités
- **Configuration 100% interface** : config flow et options flow, aucun YAML requis

## Installation

### Prérequis

- Home Assistant **2026.9.0** ou plus récent (minimum vérifié par HACS)
- Une box eedomus joignable depuis Home Assistant

### Via HACS (recommandé)

1. Installez [HACS](https://hacs.xyz/docs/setup/download) si nécessaire, redémarrez Home Assistant
2. Dans HACS, ajoutez un dépôt personnalisé : `https://github.com/Dan4Jer/hass-eedomus`
3. Recherchez "Eedomus" dans **HACS** > **Intégrations**, installez, redémarrez Home Assistant

Pour installer depuis un fork, utilisez l'URL du fork à l'étape 2. Ne gardez qu'un seul dépôt Eedomus dans HACS : ils s'installent tous dans `custom_components/eedomus/`.

### Manuel

1. Téléchargez la dernière [release](https://github.com/Dan4Jer/hass-eedomus/releases)
2. Extrayez dans `custom_components/eedomus/`
3. Redémarrez Home Assistant

## Configuration

**Réglages** > **Appareils et Services** > **Ajouter une intégration** > recherchez "Eedomus" :

| Champ | Requis | Description |
|-------|--------|-------------|
| `api_host` | oui | Adresse IP de votre box eedomus (ex. `192.168.1.2`) |
| `api_user` | mode API | Utilisateur API eedomus (dans les réglages de la box) |
| `api_secret` | mode API | Secret API eedomus |
| `api_eedomus` | oui | Activer le mode pull (API) |
| `enable_api_proxy` | oui | Activer le mode push (webhook) |

Au moins un des modes `api_eedomus` / `enable_api_proxy` doit être activé.

### Modes de connexion

- **API Eedomus (pull)** : Home Assistant interroge la box. Nécessite les identifiants API. Fonctionnalité complète, y compris l'historique.
- **API Proxy (webhook, push)** : la box pousse ses mises à jour vers Home Assistant en quasi temps réel. Fonctionnalités limitées (pas d'historique).
- **Combiné (recommandé)** : les deux modes ensemble, redondance et réactivité.

### Reconfigurer / se ré-authentifier

Pour changer l'adresse de la box, les identifiants API ou les modes de connexion, **ne supprimez pas l'intégration** : **Réglages** > **Appareils et Services** > Eedomus > menu à trois points > **Reconfigurer**. Laissez le secret vide pour conserver l'actuel. Les nouveaux réglages sont testés avant d'être enregistrés ; les entités, leurs identifiants et leur historique sont conservés. Une box qui n'a aucun des périphériques connus est refusée : ajoutez-la comme autre instance (voir [Multi-box](#multi-box)).

Quand la box refuse les identifiants, Home Assistant en demande de nouveaux : suivez la notification dans **Réglages**.

## Options

**Réglages** > **Appareils et Services** > Eedomus > **Configurer** :

| Option | Type | Défaut | Description |
|--------|------|--------|-------------|
| `api_eedomus` | booléen | `true` | Mode pull via l'API eedomus |
| `enable_api_proxy` | booléen | `false` | Mode push via webhook |
| `enable_webhook` | booléen | `true` | Enregistre les endpoints webhook (requis par le mode proxy) |
| `webhook_box_only` | booléen | `true` | N'accepte que l'adresse IP de la box sur le webhook de l'instance (voir ci-dessous) |
| `enable_history` | booléen | `false` | Import des valeurs historiques du cloud eedomus |
| `history_peripherals_per_scan` | entier | `5` | Périphériques traités par scan d'historique (cadencement) |
| `scan_interval` | entier | `300` | Intervalle de polling en secondes, 5 au minimum (voir ci-dessous) |
| `enable_set_value_retry` | booléen | `true` | Retry des valeurs rejetées par la box |
| `api_proxy_disable_security` | booléen | `false` | Désactive la validation IP des webhooks (debug uniquement, déconseillé) |
| `php_fallback_enabled` | booléen | `false` | Fallback par script PHP pour les valeurs rejetées |
| `php_fallback_script_name` | texte | `fallback.php` | Nom du script de fallback sur la box |
| `php_fallback_timeout` | entier | `5` | Timeout des requêtes de fallback (secondes) |
| `http_request_timeout` | entier | `10` | Timeout des requêtes vers l'API eedomus (secondes) |
| `relays_as_switch` | booléen | `false` | Expose en interrupteurs les lumières qui ne savent pas varier (voir ci-dessous) |
| `force_light` | liste | - | Périphériques toujours exposés en lumière |
| `force_switch` | liste | - | Périphériques toujours exposés en interrupteur |
| `force_binary_sensor` | liste | - | Capteurs toujours exposés en capteur binaire (voir ci-dessous) |
| `included_peripherals` | liste | - | Seuls ces périphériques, avec leurs enfants, dans Home Assistant ; vide : tous (voir ci-dessous) |
| `ignored_peripherals` | liste | - | Périphériques tenus à l'écart de Home Assistant (voir ci-dessous) |
| `auto_cleanup` | booléen | `true` | Retire de Home Assistant les périphériques supprimés sur la box (voir ci-dessous) |
| `create_areas` | booléen | `true` | Place un nouvel appareil dans la pièce du même nom que sur eedomus (voir ci-dessous) |
| `unavailable_after_battery` | entier | `0` | Heures sans contact avant qu'un appareil sur piles soit indisponible, `0` : jamais (voir ci-dessous) |
| `unavailable_after_mains` | entier | `0` | Idem pour les appareils sur secteur |
| `rename_entity_ids` | action | - | Renomme les identifiants d'entité existants (voir ci-dessous) ; exécutée une fois à la validation, jamais enregistrée |

### Des états plus rapides

#### Intervalle de polling

Chaque interrogation est une seule requête à la box, qui lit la valeur de tous les périphériques : `scan_interval` peut descendre à 5 secondes. Ce qui change rarement (noms, pièces, listes de valeurs, batteries, périphériques ajoutés et supprimés) est lu environ toutes les 10 minutes quel que soit l'intervalle, au démarrage, et par le service `eedomus.refresh`.

Les requêtes sont espacées d'au moins 0,6 s, toutes box confondues : avec plusieurs box, ou une box qui met des secondes à répondre, préférez 10 à 30 secondes.

Quand la box répond par une erreur ou est injoignable, les entités gardent leur état pendant 30 secondes avant de devenir indisponibles : une seule interrogation en échec ne change rien. Une réponse trop lente ne les rend jamais indisponibles.

#### Webhook appelé par la box

La box peut aussi signaler à Home Assistant qu'un périphérique vient de changer. Chaque box a son webhook, disponible en mode pull quand `enable_webhook` est activé ; **Configurer** affiche son URL, de la forme `http://<adresse de HA>:8123/api/webhook/<id>`.

Dans l'interface eedomus, pour chaque périphérique à suivre :

1. Ajoutez un **actionneur HTTP** dont l'URL est celle du webhook suivie de `?periph_id=<code API du périphérique>`, avec la méthode GET.
2. Ajoutez une **règle** déclenchée quand le périphérique change, et dont l'action est cet actionneur.

```
http://<adresse de HA>:8123/api/webhook/<id>?periph_id=1234567
```

Home Assistant répond tout de suite, puis lit la valeur de ce périphérique sur la box. Les appels rapprochés pour un même périphérique sont regroupés.

Pour éviter cette lecture, ajoutez `&value=` avec la valeur brute (`100`, pas `On`). La documentation eedomus ne mentionne aucune variable qui mettrait la valeur actuelle dans un appel HTTP : il faut donc une règle par valeur, par exemple :

```
...?periph_id=1234567&value=100    règle « devient On »
...?periph_id=1234567&value=0      règle « devient Off »
```

Une valeur que le périphérique ne peut pas avoir est ignorée, et lue sur la box à la place. Les paramètres peuvent aussi être envoyés en POST, sous forme de formulaire ou de JSON. Gardez le polling : il rattrape les appels perdus.

**Sécurité** : l'id présent dans l'URL est un secret, ne le publiez pas. Il circule en clair si Home Assistant est en HTTP simple, restez donc sur votre réseau local : les appels venant d'Internet sont rejetés. Avec `webhook_box_only` (activé par défaut), seule l'adresse définie dans `api_host` est acceptée ; un nom d'hôte est résolu par Home Assistant. Une autre adresse reçoit une erreur 403 et un avertissement dans le journal, qui donne l'adresse. Désactivez l'option si cette adresse est celle d'un reverse proxy, d'un pont Docker ou d'un routeur entre les deux.

### Lumières et interrupteurs

La box eedomus n'a qu'un seul usage pour les lumières : par défaut, toutes sont des entités `light`. Cochez **Exposer les lumières tout ou rien en interrupteurs** pour faire des simples relais des entités `switch`. Une lumière reste une lumière si elle est RGBW ou si elle sait varier : une valeur intermédiaire dans sa liste de valeurs, ou la classe Z-Wave 38 (multilevel switch). Deux listes permettent de corriger les périphériques mal reconnus.

Une entité qui change garde son identifiant d'objet, son nom, sa pièce, son icône, ses étiquettes et ses autres personnalisations : `light.eedomus_<code API>` devient `switch.eedomus_<code API>`, et décocher la case la rétablit. Son historique repart de zéro, et **les automatisations, scripts et tableaux de bord ne sont pas réécrits** : ceux qui appellent les services `light.*` doivent passer à `switch.*`.

### Capteurs binaires

Un détecteur d'ouverture de porte ou de fenêtre a un usage que le mapping ne connaît pas : c'était un capteur affichant `0` ou `100`. C'est désormais un `binary_sensor`, activé quand c'est ouvert, dès que son identité Z-Wave dit que c'est un détecteur (type générique `20` ou `7`, ou classe 48 parmi ses classes supportées) et que sa liste de valeurs contient `0` et `100`, ou est vide parce que vous avez supprimé ses valeurs sur la box. Un périphérique mappé par son usage (mouvement, fumée, inondation...), un actionneur, ou un périphérique que votre mapping YAML mappe explicitement reste ce qu'il est. **Toujours exposer en capteur binaire** fait de n'importe quel autre capteur un capteur binaire, activé dès que sa valeur n'est pas `0` ; le désélectionner rétablit le capteur.

Certains détecteurs d'ouverture ou de mouvement ont d'autres valeurs, comme `50` pour une vibration ou un arrachement et `60` pour une inclinaison. Elles ne disent ni que la porte est ouverte, ni que quelqu'un bouge : l'état reste donc ce qu'il était. L'attribut `eedomus_value` affiche le texte de la box (`Vibration`, ou `50` si vous l'avez renommé ou supprimé) : utilisez-le comme déclencheur d'automatisation. Un capteur seulement forcé reste activé pour toute valeur autre que `0`.

La classe d'appareil vient de l'usage eedomus quand il en indique une ; sinon il n'y en a pas : choisissez **Afficher en tant que** (porte, fenêtre, ouverture...) dans les paramètres de l'entité. Home Assistant garde ce choix d'un rechargement à l'autre, et quand l'entité redevient un capteur puis de nouveau un capteur binaire.

L'ancien capteur devient le capteur binaire, et inversement : il garde son identifiant d'objet, son nom, sa pièce, son icône, ses étiquettes et ses autres personnalisations (`sensor.eedomus_<code API>` devient `binary_sensor.eedomus_<code API>`). **Son historique est perdu**, car il appartient à l'ancienne entité, et les automatisations, scripts et tableaux de bord ne sont pas réécrits : un déclencheur sur `100` doit passer sur `on`. Si la box ne renvoie pas les listes de valeurs au démarrage, un capteur binaire le reste jusqu'au rechargement suivant.

### Identifiants d'entité

Les nouvelles entités reçoivent un identifiant basé sur le code API eedomus du périphérique, qui survit à un renommage sur la box :

| Entité | Identifiant |
|--------|-------------|
| Entité principale | `<domaine>.eedomus_<code API>` |
| Niveau de batterie | `sensor.eedomus_<code API>_battery` |
| Historique | `sensor.eedomus_<code API>_history` |
| Progression de l'import d'historique | `sensor.eedomus_<code API>_history_progress` |

Le nom affiché reste celui d'eedomus. Les entités déjà existantes gardent leur identifiant. Pour les renommer, cochez **Renommer les identifiants d'entité existants** dans les options : leur historique et leurs statistiques suivent, mais **les automatisations, scripts et tableaux de bord qui utilisent les anciens identifiants ne sont pas réécrits**. Le journal liste chaque renommage (`custom_components.eedomus.entity_ids`, niveau `info`) et chaque entité non renommée parce que son nouvel identifiant est déjà pris.

### Appareils, unités et batteries

L'intégration exploite les métadonnées renvoyées par la box :

- **Pièce** : un nouvel appareil est placé dans la pièce du même nom que sur eedomus, créée si Home Assistant ne l'a pas. Les appareils déjà existants ne sont pas déplacés. Désactivez l'option `create_areas` pour placer vous-même les appareils : les nouveaux appareils n'ont alors aucune pièce et aucune pièce n'est créée, tandis que les appareils déjà placés gardent la leur.
- **Pièces eedomus** : après la connexion, l'installation et **Reconfigurer** affichent un champ par pièce eedomus, pour choisir sa pièce Home Assistant. Une pièce associée va toujours dans la pièce choisie, même quand `create_areas` est désactivée ; laissez une pièce vide pour suivre `create_areas`. Si vous changez la pièce choisie, ses appareils y sont déplacés, sauf ceux que vous avez placés vous-même dans une autre pièce. Vider une pièce ne retire jamais ses appareils de leur pièce. L'étape est sautée quand la box ne donne pas ses pièces (mode push seul).
- **Fabricant et modèle** : ceux du module Z-Wave ou Zigbee ; laissés vides pour un module inconnu ou un périphérique virtuel.
- **Unité** : celle définie sur la box (ex. `W` ou `kWh` pour un compteur de consommation) ; à défaut, celle du mapping.
- **Batterie** : un seul capteur par appareil, même si le module a plusieurs canaux.

Les modules Z-Wave sont nommés grâce à une table dérivée de la base d'appareils de [Z-Wave JS](https://github.com/zwave-js/zwave-js), Copyright (c) 2018-2024 AlCalzone, [licence MIT](custom_components/eedomus/zwave_models.LICENSE). `scripts/zwave/generate_zwave_models.py` la met à jour.

### Périphériques supprimés

La box fait foi : un périphérique supprimé sur la box est retiré de Home Assistant (entités, appareil, état de l'import d'historique) une fois absent depuis 15 minutes. Rien n'est jamais supprimé sur la box. Chaque retrait est journalisé (`custom_components.eedomus.peripheral_cleanup`, niveau `info`). Un périphérique qui réapparaît sur la box est recréé au rechargement de l'intégration.

Par sécurité, rien n'est retiré quand la box ne répond pas correctement, ou quand plus de 30 % des périphériques manquent d'un coup : un avertissement est journalisé à la place. Si vous en avez réellement supprimé autant, rechargez l'intégration, puis supprimez leurs appareils (ou leurs entités) dans Home Assistant : la page de l'appareil a un bouton **Supprimer**, qui ne fonctionne que si plus aucun de ses périphériques n'est sur la box.

L'option `auto_cleanup` désactive ce comportement.

### Périphériques sans valeur

| Sur la box | Dans Home Assistant |
|------------|---------------------|
| Valeur vide | `unknown` (inconnu) |
| Valeur ou texte indiquant que le périphérique est injoignable (`unreachable`, `Non joignable`, `-9999`) | `unavailable` (indisponible) |
| Dernière valeur connue | Cette valeur |

L'API eedomus ne dit pas qu'un périphérique ne communique plus : la box continue d'indiquer sa dernière valeur et son dernier niveau de batterie, et Home Assistant aussi, sauf si vous réglez un délai comme ci-dessous.

### Dernier contact et appareils silencieux

Chaque appareil Z-Wave, Zigbee ou sur piles a un capteur de diagnostic **Dernier contact**. Son attribut `power_source` (`battery` ou `mains`) indique laquelle de ces options s'applique à l'appareil :

- `unavailable_after_battery` : le module remonte un niveau de batterie, ou déclare fonctionner sur piles ;
- `unavailable_after_mains` : les autres modules Z-Wave et Zigbee.

Après ce nombre d'heures sans contact, toutes les entités de l'appareil deviennent indisponibles, sauf **Dernier contact**. Elles reviennent au contact suivant. `0`, la valeur par défaut, désactive ce comportement. Les autres périphériques (virtuels, scripts, programmations, HTTP...) ne sont jamais concernés.

**Ce n'est pas le `last_seen` de Zigbee2MQTT** : l'API eedomus ne donne pas la dernière communication radio. Le dernier contact est la valeur la plus récente de l'un des périphériques de l'appareil, ou le dernier appel du webhook (même avec une valeur identique). Un appareil qui communique sans nouvelle valeur paraît silencieux :

- sur piles, choisissez un délai plus long que le plus long silence normal : une température change en quelques heures, mais une fenêtre peut rester fermée des semaines ;
- sur secteur, une lumière que personne n'utilise devient indisponible, et **Home Assistant ne peut pas commander un appareil indisponible**. Laissez `0` sauf si tous ces appareils remontent régulièrement des valeurs (mesure de consommation...).

Les dates des appels du webhook sont perdues au redémarrage de l'intégration.

### Périphériques inclus

Avec beaucoup de périphériques, sélectionner ceux que vous voulez est plus rapide qu'ignorer les autres. Laissez **Périphériques à inclure** vide pour les avoir tous, ce qui est le cas par défaut. Sinon, seuls les périphériques sélectionnés sont dans Home Assistant, avec leurs enfants : un module vient avec ses canaux, une lumière RGBW avec ses couleurs. Tous les autres sont traités comme des périphériques ignorés (voir ci-dessous), et les ignorés restent à l'écart même sélectionnés ou enfants d'un sélectionné, pour pouvoir écarter un canal.

- À l'enregistrement des options, tout ce qui n'est pas sélectionné est retiré de Home Assistant : entités, appareil, état de l'import d'historique. Son historique dans Home Assistant repart de zéro s'il revient. Rien n'est supprimé sur la box.
- Quand la liste n'est pas vide, un périphérique ajouté plus tard sur la box n'est pas inclus, sauf s'il est l'enfant d'un périphérique sélectionné : sélectionnez-le dans le formulaire.
- Un périphérique sélectionné puis supprimé de la box reste dans la liste jusqu'à ce que vous le désélectionniez.
- Videz la liste pour retrouver tous les périphériques.

### Périphériques ignorés

Sélectionnez dans **Périphériques à ignorer** ceux que vous ne voulez pas dans Home Assistant : ils n'ont aucune entité (capteurs de batterie et d'historique compris), leur historique n'est pas importé, et ce que Home Assistant en avait déjà (entités, appareil, état de l'import d'historique) est retiré à l'enregistrement des options. Rien n'est supprimé sur la box. Désélectionnez un périphérique pour le retrouver.

Les autres périphériques restent ce qu'ils sont :

- Les enfants d'un parent ignoré ont chacun leur appareil.
- Une lumière RGBW perd sa couleur si l'un de ses canaux de couleur est ignoré, car c'est là que la couleur est lue et écrite ; elle sait toujours varier. Pour la garder, masquez plutôt les canaux dans Home Assistant.
- Un thermostat se passe de la température actuelle si son capteur est ignoré, et un total d'énergie ne compte plus un compteur ignoré.

## Multi-box

Vous pouvez installer plusieurs instances de l'intégration, une par box eedomus (ex. résidence principale et secondaire). Chaque instance :

- possède sa propre config entry et ses propres identifiants API
- préfixe ses entités et unique IDs pour éviter les collisions
- a ses propres options (modes de connexion, intervalle, etc.)
- route les services (`set_value`, `refresh`...) vers sa propre box

Les services acceptent une cible : passez l'entité ou la config entry pour choisir la box concernée.

## Mapping YAML des périphériques

Les mappings sont définis en YAML et chargés au démarrage :

- `custom_components/eedomus/config/device_mapping.yaml` - mapping par défaut (ne pas modifier, écrasé par les releases)
- `custom_components/eedomus/config/custom_mapping.yaml` - vos surcharges (préservées lors des mises à jour)

Priorité des mappings : règles avancées (conditions parent/enfants, usage IDs, noms) > `usage_id_mappings` > `name_patterns` > `default_mapping`.

```yaml
# custom_mapping.yaml
custom_usage_id_mappings:
  99:
    ha_entity: sensor
    ha_subtype: custom
    icon: mdi:custom-icon
```

Les règles custom surchargent les règles par défaut de même nom ; les nouvelles règles s'ajoutent. Voir [YAML_UI_MAPPING_GUIDE.md](docs/YAML_UI_MAPPING_GUIDE.md) pour la grammaire complète.

## Services

| Service | Description |
|---------|-------------|
| `eedomus.refresh` | Force un refresh complet de tous les périphériques |
| `eedomus.set_value` | Définit une valeur de périphérique (`device_id`, `value`) |
| `eedomus.reload` | Recharge l'intégration |
| `eedomus.set_climate_temperature` | Définit la température d'une entité climate |
| `eedomus.cleanup_unused_entities` | Supprime les entités eedomus désactivées/orphelines |
| `eedomus.cleanup_unused_devices` | Supprime les devices eedomus orphelins |

## Tests

La suite de tests tourne en local, sans installation de Home Assistant :

```bash
pip install -r requirements-test.txt

# Tests unitaires (56) : règles de mapping, client API, options flow, fusion YAML
python3 -m pytest tests/unit/ -v

# Tests E2E (12) : instance réelle via API REST - connectivité, refresh,
# set_value, options flow. Nécessite HA_TOKEN dans .env et une instance HA joignable
python3 -m pytest tests/e2e/ -v
```

La suite E2E est non destructive : elle bascule le périphérique de test et restaure son état initial.

## Dépannage

- **L'intégration ne se charge pas** : vérifiez les identifiants API et l'IP de la box, puis les logs (filtre `custom_components.eedomus`)
- **Valeurs non appliquées** : pour les périphériques dimmable, la box attend des valeurs numériques (`0` = éteint, `100` = allumé)
- **Entités manquantes** : lancez `eedomus.cleanup_unused_entities`, puis rechargez ; vérifiez la table de mapping dans les logs
- **Capteurs history indisponibles** : activez l'option `enable_history` et attendez le premier cycle de scan

## Documentation

- [README.md](README.md) - Documentation en anglais
- [CHANGELOG.md](docs/CHANGELOG.md) - Historique des versions
- [configuration_documentation.md](docs/configuration_documentation.md) - Configuration détaillée (EN)
- [configuration_documentation_fr.md](docs/configuration_documentation_fr.md) - Configuration détaillée (FR)
- [OPTIONS_DOCUMENTATION.md](docs/OPTIONS_DOCUMENTATION.md) - Référence des options
- [YAML_UI_MAPPING_GUIDE.md](docs/YAML_UI_MAPPING_GUIDE.md) - Grammaire des règles de mapping

## Licence

MIT - voir [LICENSE](LICENSE)

---

Créée et maintenue par [@Dan4Jer](https://github.com/Dan4Jer)
