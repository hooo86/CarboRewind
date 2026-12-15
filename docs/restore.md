# Restauration

La restauration relit **un manifeste complet** (n'importe quel snapshot : restauration *point-in-time*) dans le
dépôt chiffré de l'agent et réécrit les éléments choisis dans une boîte Carbonio, à chaud.

## Parcours dans l'interface

1. **Comptes** → un compte → **Historique des snapshots** → **Restaurer** sur le snapshot voulu.
2. **Que restaurer ?** tout le compte, des dossiers (avec leurs sous-dossiers) ou des éléments précis
   (recherche par objet ou expéditeur, filtre par dossier — droit `content:preview`).
3. **Où ?** même compte ou autre compte (du périmètre de l'utilisateur), et :
   - **nouveau dossier daté** (défaut, recommandé) : rien n'est modifié. Le courrier est recréé sous
     `/CarboRewind <date> UTC #<n>/…` en gardant l'arborescence ; contacts, agendas et tâches ont besoin de
     dossiers de leur type et vont sous `/<dossier> (CarboRewind <date> UTC #<n>)/…` ;
   - **dossiers d'origine** (même compte uniquement) : chaque élément retourne dans son dossier, recréé
     s'il a été supprimé ; un élément dont l'identifiant existe encore n'est **pas** dupliqué. C'est le mode
     « je retrouve ce qui a été effacé ».
4. **Simuler** calcule le plan sans rien écrire (éléments à restaurer, déjà présents, non pris en charge,
   dossiers à créer). **Restaurer** demande une confirmation.
5. Le résultat s'affiche dans la page et dans **Jobs**.

## Écriture dans Carbonio (CE)

| Type | Méthode |
|---|---|
| Courrier | `AddMsgRequest` avec drapeaux visibles (`ufrswd!?`), tags (relance sans tags s'ils n'existent plus) et date de réception ; contenu 8 bits via `/service/upload` |
| Contacts | REST `POST …/<dossier>?fmt=vcf&resolve=skip` |
| Rendez-vous, tâches | REST `POST …/<dossier>?fmt=ics&resolve=skip` (un UID déjà présent n'est pas dupliqué) |
| Fichiers (Files) | non pris en charge en CE, comptés à part |

## Sécurité et fiabilité

- `restore:run` sur le domaine **source et** le domaine **cible** ; refus audités ; mode « dossiers d'origine »
  interdit vers un autre compte ; snapshot expiré → 410 ; compte cible supprimé → 409.
- Le job est prioritaire sur les sauvegardes à la demande. Une erreur sur un élément n'arrête pas le job
  (comptée en échec) ; quota dépassé, compte inexistant ou droits refusés l'arrêtent.
- Points de reprise tous les 50 éléments : un job relancé ne réinjecte pas les messages déjà écrits.
- Audit : `restore.request`, `restore.dry_run`, `restore.complete` (source, snapshot, mode, compteurs).

## Restauration en masse (plusieurs boîtes en une action)

- Page **Sauvegardes** : **Restaurer toutes les boîtes (N)**.
- Page **Comptes**, avec une recherche ou des filtres : **Restaurer le résultat (N)**.
- Page **Comptes**, barre de sélection : **Restaurer la sélection**.

Le formulaire demande :

- le **mode**. Par défaut, **dans les dossiers d'origine** : seuls les éléments manquants sont
  recréés, sans doublon et sans rien écraser. L'autre choix est un nouveau dossier daté ;
- une **date limite** facultative. Chaque boîte part de sa dernière sauvegarde prise au plus
  tard à cette date ; vide, de la plus récente ;
- une **simulation** facultative.

Avant de lancer la restauration, un **message de confirmation** rappelle le nombre de boîtes et
le mode choisi.

Le serveur crée **une tâche de restauration par boîte**, partant de sa dernière sauvegarde
complète ou partielle, jamais d'une sauvegarde expirée. Il n'en crée pas pour :

- les boîtes sans sauvegarde utilisable ;
- les boîtes ayant déjà une restauration en cours ;
- les boîtes hors des droits `restore:run` de l'utilisateur.

Le résultat donne les nombres de chaque catégorie.

Les tâches d'un même lot partagent un `params.run` (`restore:<uuid>`). Une boîte en échec ou
incomplète n'envoie pas d'alerte à elle seule. Quand tout le lot est terminé, le planificateur
envoie **un seul** message `restore_run` qui récapitule les boîtes réussies, incomplètes et en
échec, avec les erreurs regroupées.

API : `POST /api/restores/bulk`. Corps : `account_ids`, `emails`, ou `q` + `filters` (comme la
liste des comptes), `before`, `mode` (`original` par défaut) et `dry_run`. L'action est inscrite
au journal d'audit sous `restore.bulk`.

## Limites actuelles

- Pas encore de restauration d'un **compte supprimé** dans un compte recréé (prochaine étape) ; il peut
  déjà servir de source vers un autre compte existant.
- Pas de mode « écraser » : on ne remplace jamais un élément existant.


## Test de restauration automatique

**Paramètres → Test de restauration** ; résultats dans **Supervision**.

* À chaque passage (planification cron, le samedi à 3 h 45 par défaut, ou « Lancer un test
  maintenant ») : un compte actif ayant une sauvegarde est tiré au hasard, puis N messages
  (20 par défaut) de sa dernière sauvegarde, également au hasard.
* Ils sont **réellement** restaurés par l'agent dans une **boîte de test** dédiée (jamais la boîte
  source), dans un dossier « Test de restauration <date> » : lecture du dépôt, déchiffrement,
  écriture dans Carbonio, comme une restauration demandée par un utilisateur.
* Le test réussit si tous les messages tirés ont été restaurés. Sinon, ou si le job échoue,
  l'alerte `restore_test_failed` part (e-mail et Telegram).
* Avec « Supprimer le dossier de test », l'agent efface ce dossier après le test pour ne pas
  remplir la boîte de test.
* Créer d'abord dans Carbonio une boîte dédiée, par exemple `test-restauration@domaine`.
