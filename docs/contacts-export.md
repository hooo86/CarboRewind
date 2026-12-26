# Export de contacts pour Outlook (CSV)

**Comptes → Exporter des contacts** (ou, sur une sélection de comptes, **Exporter les
correspondants**) produit un fichier CSV prêt à importer dans Outlook. Deux sources, combinables ;
les doublons sont fusionnés par adresse.

| Source | Contenu | Droit nécessaire |
|---|---|---|
| Comptes des domaines | Comptes actifs ou verrouillés : prénom, nom, nom affiché, fonction, service, société, téléphones, adresse (profil Carbonio) ; en option le premier alias en 2e adresse | `inventory:read` sur chaque domaine |
| Correspondants des boîtes | Expéditeurs (`From`) des messages reçus par les boîtes choisies, d'après leurs sauvegardes ; nombre de messages et date du dernier dans les notes ; les plus fréquents d'abord | `content:preview` sur le domaine de chaque boîte |

Options des correspondants : depuis une date, nombre minimum de messages, exclusion des adresses
de vos domaines et des adresses automatiques (`noreply`, `postmaster`, `notifications`…). Le
catalogue des sauvegardes garde l'expéditeur de chaque message, pas ses destinataires : les
personnes à qui une boîte écrit sans jamais recevoir de réponse n'apparaissent pas.

## Format

- Colonnes de l'export CSV d'Outlook (`First Name`, `Last Name`, `E-mail Address`,
  `E-mail Display Name`, `Job Title`, `Company`, `Business Phone`, `Mobile Phone`, `Categories`,
  `Notes`…), séparées par des virgules.
- UTF-8 avec BOM (Outlook 2016 et plus récent, Outlook sur le web) ou Windows-1252 (anciennes
  versions).
- Catégorie : celle choisie, sinon le domaine (comptes) ou « Correspondants ».
- Une valeur qui commence par `=`, `+`, `-` ou `@` est précédée de `'` : un tableur ne l'exécute
  jamais comme une formule.
- Au plus 50 000 contacts ; chaque export est tracé dans l'audit (`contacts.export`).

## Import dans Outlook

- Outlook classique : Fichier → Ouvrir et exporter → Importer/Exporter → Importer à partir d'un
  autre programme ou fichier → Valeurs séparées par une virgule → choisir le fichier et le dossier
  Contacts.
- Outlook sur le web / nouvel Outlook : Contacts → Gérer les contacts → Importer des contacts.

API : `POST /api/contacts/export` (`domain_ids`, `account_ids` ou `account_emails`, `since`,
`min_messages`, `exclude_internal`, `exclude_automated`, `include_aliases`, `category`,
`encoding`).
