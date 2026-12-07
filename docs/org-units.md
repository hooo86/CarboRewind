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

Une **antenne dont le parent n'est pas une unité** est signalée « à rattacher ».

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
| Adresse (ou Address) | non | |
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

Page **Structures**, bouton **Modifier** sur la ligne. On peut changer le **code**, le **nom** et
le **type** (DG, DR, unité, antenne, autre), ainsi que les **coordonnées** : téléphone, fax,
adresse et site web (migration 0033, colonne `org_units.contact`). Elles s'affichent sous le nom
de la structure et alimentent les champs `structure_phone`, `structure_fax`,
`structure_address` et `structure_website` des signatures. Une structure sans coordonnées
reprend celles de sa structure parente la plus proche (une antenne hérite de sa DR, une DR de
la DG). Le bouton **Déplacer** change le parent.

## Filtrer

- Menu **Comptes** : une entrée par DG / DR ; elle ouvre les comptes de la direction et de
  tout ce qui est en dessous (`org:under:<id>`).
- Liste déroulante **Structure** de la page Comptes, ou filtres bruts :
  `org:under:<id>`, `org:not_under:<id>`, `org:in:<id>[,<id>]` (la structure seule),
  `org:set`, `org:not_set`.
- Colonne **Structure** (chemin complet en infobulle), regroupement par structure.
- Le groupe **Comptes** du menu se replie et se déplie avec la flèche. Son état est mémorisé.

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
