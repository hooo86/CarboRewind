# Listes de comptes (menu Listes)

Une **liste** regroupe des comptes, de un ou plusieurs domaines : Direction, Comptabilité,
boîtes partagées… Une politique de sauvegarde peut viser une liste : elle a alors sa propre
fréquence (jours, heures, complète ou incrémentale) et sa propre rétention.

## Créer et remplir une liste

- **Listes → Nouvelle liste** : un nom et une description.
- Ajout **en masse** :
  - **Comptes**, cocher des comptes → **Ajouter à une liste** (une liste existante ou une
    nouvelle, créée sur place) ;
  - **Comptes**, rechercher ou filtrer (domaine, classe de service, service, quota…) →
    **Ajouter les N résultats à une liste** : tous les comptes du résultat, pas seulement la page
    affichée (jusqu'à 50 000) ;
  - **Listes → Coller des adresses** : une adresse par ligne (ou séparées par des virgules) ; un
    alias retrouve son compte ; les adresses inconnues sont signalées.
- Les comptes supprimés ne sont jamais ajoutés. Un administrateur de domaine n'ajoute ou ne
  retire que les comptes de ses domaines (les autres sont comptés comme « refusés »).
- **Voir les comptes** ouvre la liste des comptes filtrée sur la liste (filtre « Liste », aussi
  disponible en exclusion). La colonne **Listes** (menu Colonnes) indique les listes de chaque
  compte.

## Modifier une liste

**Listes → Modifier** ouvre la liste sur place :

- le **nom** et la **description**, avec le bouton **Enregistrer** ;
- les **comptes de la liste** :
  - une recherche parmi eux ;
  - **Retirer** sur une ligne, ou **Retirer la sélection** après avoir coché plusieurs comptes ;
  - **Ajouter un compte** : tapez au moins deux lettres (adresse, nom ou alias). Seuls les
    comptes absents de la liste sont proposés.

Les comptes retirés ne sont plus sauvegardés par les politiques de la liste. Leurs sauvegardes
existantes sont conservées.

## Programmer la sauvegarde d'une liste

**Listes → Programmer la sauvegarde** ouvre une nouvelle politique dont la portée est « Une liste
de comptes ». La politique suit la composition de la liste à chaque passage : un compte ajouté
est sauvegardé au passage suivant, un compte retiré ne l'est plus (ses sauvegardes restent selon
la rétention). Une seule alerte par lancement récapitule les échecs.

Une liste utilisée par une politique ne peut pas être supprimée : supprimez ou modifiez d'abord
la politique. **Vider** retire tous les comptes sans toucher aux comptes eux-mêmes.

## API

| Méthode | Chemin | Rôle |
|---|---|---|
| GET | `/api/lists` | Listes, nombre de comptes, politiques qui les visent |
| POST | `/api/lists` | Créer (`name`, `description`) |
| PATCH / DELETE | `/api/lists/{id}` | Renommer, changer la description / supprimer |
| POST | `/api/lists/{id}/members` | Ajouter : `account_ids`, `emails`, ou `q` + `filters` (syntaxe de `/api/accounts`) |
| POST | `/api/lists/{id}/members/remove` | Retirer : `account_ids` ou `all` |

Filtre de la liste des comptes : `list:in:<id>[,<id>]` et `list:not_in:<id>`. Politique :
`target_type` `list`, `target_id` = identifiant de la liste (migration 0028). Toutes les
opérations sont tracées dans l'audit (`list.*`).
