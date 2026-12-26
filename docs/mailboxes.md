# Boîtes e-mail (gestion par entité)

Tout se fait dans le menu **Comptes** :

* **administrateurs** (super-administrateurs, administrateurs de domaine) : la page Comptes
  habituelle, avec en plus le bouton **Nouvelle boîte**, la section **Demandes** en bas de page
  et le bloc **Archivage** sur la fiche d'un compte. Mot de passe, quota, verrouillage et
  suppression restent dans les actions de la fiche et de la sélection ;
* **informaticiens des directions régionales** (gestionnaires d'entité) : une page Comptes
  restreinte aux boîtes de leur structure, avec seulement création, mot de passe, quota et
  archivage.

## Qui voit quoi

| Rôle | Boîtes visibles |
|---|---|
| `super_admin` | toutes |
| `domain_admin` | celles de ses domaines |
| `entity_admin` (gestionnaire d'entité) | celles de sa structure et des structures qui en dépendent (unités, antennes) |

Un **gestionnaire d'entité** n'a accès à rien d'autre. Il ne voit ni tableau de bord, ni
sauvegardes, ni politiques, ni le contenu des messages. Son menu ne contient que **Comptes**
(et la documentation), où il arrive directement à la connexion.

Une boîte appartient à une structure par le menu **Structures** (affectation en masse, voir
[Structures](org-units.md)). Une boîte qui n'est rattachée à aucune structure n'est visible
d'aucun gestionnaire d'entité.

## Donner le rôle à un informaticien

1. **Configuration → Comptes d'accès** : créer le compte (local ou LDAP).
2. **Ajouter le rôle** : choisir « Gestionnaire d'entité », puis la structure, par exemple
   « Direction Régionale Centre ».
3. La double authentification suit la politique de **Paramètres → Sécurité**.

Un même compte peut recevoir le rôle sur plusieurs structures.

## Ce qu'il peut faire

| Action | Détail |
|---|---|
| **Créer une boîte** | formulaire complet (voir ci-dessous). La boîte apparaît aussitôt « en création » ; l'agent la crée dans Carbonio en une minute environ. |
| **Modifier** (icône crayon, dans la liste ou sur la carte de la boîte) | prénom, nom, nom affiché, fonction, service, téléphones, adresse, structure, classe de service, langue, visibilité dans le carnet d'adresses. Seuls les champs changés sont envoyés ; un champ vidé est effacé dans Carbonio (sauf prénom et nom, obligatoires). Changer de structure est immédiat ; le reste passe par l'agent. Refusé pour un compte administrateur Carbonio. |
| **Mot de passe** | nouveau mot de passe, généré ou saisi, avec « à changer à la prochaine connexion ». Refusé pour un compte administrateur Carbonio. |
| **Quota** | nouvelle taille en Go, ou illimité. |
| **Archivage** | ajouter ou retirer la boîte d'une politique d'archivage existante. |

Dans la liste des comptes, chaque ligne a le bouton **Modifier** (crayon) ; les autres actions sont
dans le menu « ⋮ » : **Désactiver** (statut Carbonio `closed` : plus de connexion ni de réception), **Verrouiller**
(`locked` : plus de connexion, le courrier arrive toujours), **Supprimer**. **Réactiver** (cadenas
ouvert) apparaît sur la ligne d'un compte verrouillé ou désactivé. Désactiver, verrouiller et
réactiver existent aussi pour une sélection, dans la barre qui apparaît en cochant des comptes
(Désactiver et Verrouiller demandent une confirmation). Ces actions et la **suppression**
restent réservées aux super-administrateurs ; la suppression demande de retaper l'adresse, et
la boîte doit avoir une sauvegarde. Le compte utilisé par CarboRewind lui-même n'est jamais
verrouillé ni désactivé.

Les politiques d'archivage elles-mêmes (critères, mode, rétention) restent réservées aux
super-administrateurs (**Archives**). Retirer une boîte ne fait que réduire la politique.
Ajouter une boîte l'intègre à la politique telle qu'elle est, sans nouvelle simulation.

Les mots de passe ne sont jamais écrits dans un journal. Ils sont gardés chiffrés jusqu'à ce que
l'agent les applique, puis effacés. Une demande non appliquée dans l'heure est abandonnée.

## Formulaire de création

Le formulaire est en onglets (Identité, Adresse e-mail, Rattachement, Coordonnées, Accès et
quota, Options), avec « Précédent » / « Suivant » en bas et l'adresse créée affichée en haut.
Les onglets marqués * contiennent des champs obligatoires. « Créer la boîte » ouvre l'onglet où
il manque quelque chose et dit quoi. Ce qui est saisi est gardé en changeant d'onglet. Le
formulaire « Modifier » est découpé de la même façon.

| Onglet | Champs | Attribut Carbonio |
|---|---|---|
| Identité | Prénom *, Nom *, Nom affiché (par défaut « Prénom Nom »), Fonction, Matricule | `givenName`, `sn`, `displayName`, `title`, `employeeNumber` |
| Adresse e-mail | Identifiant * (proposé : `prenom.nom`, sans accents), Domaine * | nom du compte |
| Rattachement | Structure * (une des siennes), Service, Société | — , `ou`, `company` |
| Coordonnées | Téléphone, Mobile, Adresse, Code postal, Ville, Wilaya, Pays | `telephoneNumber`, `mobile`, `street`, `postalCode`, `l`, `st`, `co` |
| Accès et quota | Mot de passe * (8 caractères minimum, ou « Générer »), à changer à la connexion, Quota (par défaut le plus courant de ses boîtes), Classe de service | `zimbraPasswordMustChange`, `zimbraMailQuota`, `zimbraCOSId`, `zimbraPrefLocale`, `zimbraHideInGal` |
| Options | Langue, Politique d'archivage, Masquer dans le carnet global, Description, Notes | `zimbraPrefLocale`, `zimbraHideInGal`, `description`, `zimbraNotes` |

Domaines proposés : ceux des boîtes déjà dans ses structures. Si ses structures n'ont encore
aucune boîte, tous les domaines sont proposés. Une adresse déjà utilisée, comme boîte ou comme
alias, est refusée.

L'agent n'accepte que les attributs de cette liste. Il refuse une classe de service inconnue,
et Carbonio refuse un mot de passe trop faible pour sa politique. Dans ces cas, la demande
passe en **échec** et la boîte « en création » disparaît de la liste.

## Demandes

Le bas de la page liste les 50 dernières demandes sur ses boîtes : création, mot de passe et
quota. Pour chacune : qui l'a faite, quand, et le résultat (en attente, appliquée, échec avec
le message de Carbonio). La liste se rafraîchit toute seule.

Toutes les actions sont aussi au journal d'audit : `mailbox.create_request`,
`account.password_request`, `account.quota_request` et `mailbox.archiving`. Les tentatives
hors de sa structure y figurent sous `authz.denied`.

## API

| Méthode | Chemin | Rôle |
|---|---|---|
| GET | `/api/mailboxes/options` | structures, domaines, classes de service, politiques, quota habituel |
| GET | `/api/mailboxes?q=&unit_id=` | boîtes dans sa portée |
| POST | `/api/mailboxes` | créer une boîte |
| PATCH | `/api/mailboxes/{id}` | modifier une boîte (champs changés seulement, `null` ou `""` = effacer) |
| POST | `/api/mail/accounts/{id}/close` · `/lock` · `/unlock` | désactiver, verrouiller, réactiver (super-administrateur) |
| POST | `/api/mailboxes/{id}/password` | nouveau mot de passe |
| POST | `/api/mailboxes/{id}/quota` | nouveau quota |
| POST | `/api/mailboxes/{id}/archiving` | dans ou hors d'une politique d'archivage |
| GET | `/api/mailboxes/requests` | dernières demandes et leur résultat |
| GET | `/api/mailboxes/{id}` | une boîte (bloc Archivage de la fiche compte) |

Toutes demandent `mailboxes:manage`. Une boîte hors de sa portée répond 404, comme une boîte
inexistante.
