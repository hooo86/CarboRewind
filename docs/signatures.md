# Signatures (menu Signatures)

Une **signature commune** posée sur beaucoup de boîtes à la fois. Elle est remplie pour chaque
boîte avec ses informations Carbonio : nom, fonction, service, téléphones, adresse, structure.
L'agent l'écrit dans les préférences de chaque boîte, comme si l'utilisateur l'avait créée
lui-même dans le webmail. Réservé aux administrateurs globaux.

Ce que la signature couvre :

- **webmail Carbonio** : la signature apparaît dans les préférences (Paramètres → Signatures) et,
  selon les options, s'insère d'office dans les nouveaux messages et les réponses ;
- **Outlook, Thunderbird, téléphones** : non. Ces logiciels gardent leur propre signature. Pour
  une mention obligatoire sur **tous** les messages sortants, utilisez en plus le pied de message
  ajouté par le serveur Carbonio (`zimbraDomainMandatoryMailSignatureEnabled` et
  `zimbraAmavisDomainDisclaimerText`).

## Écrire le modèle

1. **Signatures → Modèle** : donnez un nom (celui que l'utilisateur voit dans ses préférences,
   par exemple « Signature officielle »).
2. Écrivez la signature en HTML. Cliquez sur un **champ** (Nom affiché, Fonction, Service,
   Téléphone, Mobile, Structure…) pour l'insérer à l'endroit du curseur : il est remplacé par la
   valeur de chaque boîte.
3. Pour qu'une ligne disparaisse quand le champ est vide, encadrez-la :
   `{{#phone}}Tél. : {{phone}}<br>{{/phone}}`. À l'inverse, `{{^phone}}…{{/phone}}` ne
   s'affiche que si le champ est vide.
4. **Enregistrer le modèle**.

Champs disponibles : `display_name` (nom affiché, ou prénom + nom, ou partie avant le @),
`first_name`, `last_name`, `email`, `title` (fonction), `company`, `department` (service),
`phone`, `mobile`, `street`, `postal_code`, `city`, `state` (wilaya), `country`, `structure`
(la structure du compte, menu Structures) et `structure_path` (DG / DR / unité). Les valeurs
viennent de l'inventaire Carbonio : corrigez-les dans la console d'administration de Carbonio,
puis attendez le prochain inventaire. Chaque valeur est échappée (un `<` dans un nom ne casse
pas le HTML).

Le HTML est **nettoyé à l'enregistrement** : seules les balises de mise en forme sont gardées
(paragraphes, gras, liens, images, tableaux…). Les scripts, les cadres, les attributs
d'événement (`onclick`…), les styles avec `url(…)` et les liens autres que `https:`, `mailto:`
et `tel:` sont retirés, et la page affiche ce qui a été retiré.

**Logo** : utilisez une image publiée sur votre site, par exemple
`<img src="https://www.lnhc.dz/logo.png" alt="LNHC" width="120">`. Une image collée dans la
signature (en base64) dépasse vite la taille maximale de Carbonio.

### Options

| Option | Effet |
|---|---|
| Signature par défaut des nouveaux messages | `zimbraPrefDefaultSignatureId` de la boîte |
| Signature par défaut des réponses et transferts | `zimbraPrefForwardReplySignatureId` |
| Ne pas remplacer la signature par défaut qu'un utilisateur a choisie | si la boîte a déjà comme défaut une **autre** signature, créée par l'utilisateur, elle reste le défaut ; la signature commune est seulement ajoutée à sa liste (colonne « Choix personnel gardé ») |
| Taille maximale | 10 240 caractères par défaut, comme `zimbraMailSignatureMaxLength` dans Carbonio. Une signature plus longue n'est pas posée. Pour l'augmenter dans Carbonio : `zmprov mc default zimbraMailSignatureMaxLength 20000` (classe de service), puis la même valeur ici |

## Choisir les boîtes et appliquer

1. **Boîtes concernées** : toutes les boîtes, une liste de comptes (menu Listes), une structure
   et ses sous-structures (menu Structures), ou des adresses collées (les alias sont reconnus).
   Les boîtes système de Carbonio (`spam.*`, `ham.*`, `virus-quarantine.*`, `galsync*`) et les
   comptes supprimés sont toujours exclus.
2. **Aperçu** : nombre de boîtes, adresses inconnues, signatures trop longues, et le rendu pour
   trois boîtes (indiquez une adresse pour la voir en premier), avec la version texte envoyée aux
   logiciels qui n'affichent pas le HTML.
3. **Poser la signature sur N boîtes** : après confirmation, le modèle est enregistré s'il a
   changé, puis une action par boîte est mise en file. Si le nombre de boîtes a changé depuis
   l'aperçu (nouvel inventaire, liste modifiée), l'application est refusée : refaites l'aperçu.

**Retirer cette signature de N boîtes** supprime de chaque boîte la signature qui porte ce nom
et, si elle était la signature par défaut, laisse la boîte sans signature par défaut. Les
signatures personnelles ne sont jamais touchées.

Une nouvelle application remplace les actions encore en attente pour les mêmes boîtes.
L'application est tracée dans le journal d'audit (`signature.set`, `signature.remove`,
`signature.template`).

## Suivi

L'agent traite environ **50 boîtes par minute**, après les verrouillages et autres actions
urgentes, qui passent toujours en premier. Le cadre **Dernière application** affiche les boîtes
en attente, faites, en échec, et celles dont le choix personnel a été gardé, avec la raison de
chaque échec. La page se met à jour toute seule tant qu'il reste des boîtes en attente.

Pour chaque boîte, l'agent agit au nom de la boîte (`DelegateAuthRequest`) :

1. `GetSignaturesRequest` : une signature du même nom (sans tenir compte des majuscules) est
   **remplacée** (`ModifySignatureRequest`), sinon elle est créée (`CreateSignatureRequest`),
   avec une version HTML et une version texte ;
2. `GetPrefsRequest` puis `ModifyPrefsRequest` : signature par défaut des nouveaux messages et
   des réponses, selon les options.

Il faut un agent à jour : un ancien agent répond « unknown action 'signature' » et la boîte
passe en échec. Mettez l'agent à jour (page Serveur de secours, carte « Mise à jour des
agents »), puis appliquez de nouveau.

La signature n'est pas encore recopiée sur le serveur de secours : après une bascule,
appliquez-la de nouveau depuis cette page.
