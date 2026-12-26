# Structures de l'organisation

Menu **Structures** (migration 0029, table `org_units`, colonne `accounts.org_unit_id`).

Les comptes sont rangés dans un arbre de structures :

```
LNHC
├── Direction Générale
├── Direction Régionale Centre
│   ├── Unité Koléa
│   │   └── Antenne Blida
│   └── …
└── Direction Régionale Est …
```

Chaque structure a un **code** (unique), un **nom**, un **type** (`dg`, `dr`, `unit`,
`antenna`, `other`), un parent et un identifiant externe facultatif (celui du logiciel d'où
vient la liste). Un compte appartient à **une structure au plus** ; supprimer une structure
laisse ses comptes « sans structure » (les comptes ne sont pas touchés). Une structure qui a des
sous-structures ne peut pas être supprimée, et une structure ne peut pas être placée sous
elle-même ou sous une de ses sous-structures.

Une **antenne rattachée ni à une unité ni à une DR** est signalée « à rattacher ».

## Importer

Fichier `.xlsx` (première feuille) ou `.csv` (`,` ou `;`), 5 Mo au plus, une structure par
ligne :

| Colonne | Obligatoire | Contenu |
|---|---|---|
| Code | oui | identifiant de la structure : c'est lui qui la retrouve à l'import suivant |
| Nom (ou Name, Libellé) | oui | |
| ID externe | non | |
| Parent (ou Code parent, Rattachement) | non | code — ou nom — de la structure parente, dans le fichier ou déjà connue ; vide = inchangé |
| Type (ou Niveau) | non | DG, DR, Unité, Antenne, Autre ; sans type il se déduit du nom (« Direction Générale », « Direction Régionale … », « Unité … », « Antenne … ») |
| Téléphone (ou Tél, Phone) | non | coordonnées de la structure, reprises dans les signatures |
| Fax | non | |
| Adresse (ou Address) | non | le préfixe « Adresse : » est retiré |
| Wilaya | non | « ALGER (DZ) » devient « Alger » |
| ID (ou ID externe) | non | identifiant externe ; retrouve la structure si le code a changé |
| DG? / DR? / Unité? / Antenne? | non | oui/non (True/False, Vrai/Faux, 1/0) : type quand il n'y a pas de colonne Type et que le nom ne le dit pas |
| Site web (ou Site, Web, Website) | non | par exemple `www.lnhc-dz.com` |

Réimporter le fichier met à jour les noms, types, rattachements et coordonnées ; rien n'est
supprimé, et une cellule de coordonnée vide garde la valeur déjà enregistrée. Les
lignes en erreur (code manquant ou répété, parent inconnu, parent qui ferait une boucle) sont
signalées avec leur numéro ; les autres sont appliquées.

## Affecter les comptes

- Page **Comptes** : sélection → **Affecter à une structure** ; ou, après une recherche ou un
  filtre, **Affecter les N résultats à une structure**. Le choix « Retirer de sa structure »
  enlève l'affectation.
- Page **Structures** : **Coller des adresses** sur une ligne (les alias sont reconnus).

Un compte affecté quitte sa structure précédente. Il faut le droit de gérer les politiques du
domaine du compte (`policies:manage`) ; modifier l'arbre demande `settings:manage`.

## Modifier une structure

Page **Structures**, bouton **Modifier** sur la ligne : un formulaire s'ouvre par-dessus la page
(Échap ou ✕ pour le fermer).

- **Identification** : nom, code, type (DG, DR, unité, antenne, autre), structure de
  rattachement (on ne peut pas choisir la structure elle-même ni une de ses sous-structures) et
  ID externe.
- **Coordonnées** : téléphone, fax, adresse, wilaya et site web (migration 0033, colonne
  `org_units.contact`). Un champ vide reprend la valeur de la structure au-dessus, affichée en
  gris dans le champ. L'adresse et la wilaya vont ensemble : une antenne qui n'a que sa wilaya
  n'hérite pas de la rue de sa direction.
- **Dans la signature** : aperçu des lignes Fax / Tél., Web et Adresse telles qu'elles
  apparaîtront.

Les coordonnées s'affichent sous le nom de la structure et alimentent les champs
`structure_phone`, `structure_fax`, `structure_address`, `structure_wilaya`,
`structure_location` (adresse + wilaya) et `structure_website` des signatures. Le bouton
**Déplacer** change seulement le parent.

## Mettre à jour les structures depuis un export (script)

Pour appliquer en une fois un fichier exporté du logiciel de gestion (par exemple « Unité
opérationnelle » avec les colonnes Code, Nom, Parent Unité, Parent DR, Parent DG, DR?, Unité?,
Antenne?, Téléphone, Fax, Adresse, Wilaya), sur le serveur CarboRewind :

```bash
sudo /opt/carborewind/deploy/org-units-update.sh structures.xlsx
```

C'est une **simulation** : la liste des changements s'affiche, structure par structure
(`~ code` puis `champ : ancien → nouveau`), sans rien enregistrer. Pour enregistrer :

```bash
sudo /opt/carborewind/deploy/org-units-update.sh structures.xlsx --apply
```

Règles :

- une ligne est reconnue par son **Code**, sinon par son **ID** (identifiant externe), sinon
  par son **nom** ; une structure retrouvée par son ID ou son nom prend le code du fichier
  (`code : X34 → 34`) si ce code est libre ;
- le nom, le type, l'ID externe et les coordonnées sont mis à jour ; une cellule vide garde la
  valeur enregistrée ; rien n'est supprimé ;
- **rattachements** : colonne Parent si elle existe ; sinon, comme dans l'export, la première
  des colonnes « Parent Unité », « Parent DR », « Parent DG » qui ne désigne pas la ligne
  elle-même (`[31] Unité Koléa` sur la ligne de l'unité Koléa est ignoré). « Parent DG » ne
  sert que pour la DG et les DR : l'export la remplit avec « [0] LNHC » pour toutes les lignes.
  Ainsi une antenne va sous son unité (ou directement sous sa DR), une unité sous sa DR, une DR
  sous LNHC. `--keep-tree` laisse tous les rattachements tels quels ;
- type : la colonne Type si elle existe, sinon le nom (« Direction Régionale … », « Unité … »,
  « Antenne … »), sinon les colonnes DG? / DR? / Unité? / Antenne? ;
- nettoyage : espaces, tabulations et retours à la ligne réduits, préfixe « Adresse : » retiré,
  « ALGER (DZ) » → « Alger » ; une adresse qui n'est qu'un nom de lieu en capitales
  (« BLIDA », « BOUMERDES (DZ) ») devient la wilaya ;
- une ligne inconnue (ni code, ni ID, ni nom) est seulement signalée (`?`) ; `--create` la
  crée, sous le parent indiqué ;
- `--ignore LNHC` (code ou nom, plusieurs fois possible) écarte une structure qui n'existe pas
  chez vous : sa ligne est sautée, et les structures dont le parent est « [0] LNHC » restent au
  sommet de l'arbre ;
- l'opération est tracée dans le journal d'audit (`org_unit.import`, acteur `cli`).

Le même fichier peut aussi être importé depuis la page (cadre « Importer »), avec les mêmes
règles de lecture.

Commande sous-jacente : `docker compose -f docker-compose.prod.yml run --rm -T api
carborewind-api org-units-update - [--apply] [--create] [--keep-tree] [--ignore X] <
fichier.xlsx`.

## Filtrer

- Menu **Comptes** : une entrée par DG / DR ; elle ouvre les comptes de la direction et de
  tout ce qui est en dessous (`org:under:<id>`).
- Liste déroulante **Structure** de la page Comptes, ou filtres bruts :
  `org:under:<id>`, `org:not_under:<id>`, `org:in:<id>[,<id>]` (la structure seule),
  `org:set`, `org:not_set`.
- Colonne **Structure** (chemin complet en infobulle), regroupement par structure.
- Le groupe **Comptes** du menu se replie et se déplie avec la flèche. Son état est mémorisé ;
  au départ, il n'est ouvert que sur la page des comptes.

## API

| Méthode | Chemin | Droit |
|---|---|---|
| GET | `/api/org-units` | `inventory:read` — arbre, comptes par structure (`direct`, `total` avec les sous-structures), comptes sans structure |
| POST | `/api/org-units` | `settings:manage` |
| PATCH / DELETE | `/api/org-units/{id}` | `settings:manage` |
| POST | `/api/org-units/import` (corps brut) | `settings:manage` |
| POST | `/api/org-units/{id}/accounts` (`account_ids`, `emails`, `q`, `filters`) | `policies:manage` sur le domaine de chaque compte |
| POST | `/api/org-units/unassign` | idem |

Toutes les modifications sont dans le journal d'audit (`org_unit.*`).
