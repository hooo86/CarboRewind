# Changelog

Toutes les évolutions notables de ce projet sont consignées ici.
Format : [Keep a Changelog](https://keepachangelog.com/fr/1.1.0/) · Versionnage : [SemVer](https://semver.org/lang/fr/).

## [Unreleased]

## [2.7.0] - 2026-12-26

### Added

- **Sauvegardes perdues** : la vérification d'intégrité cherche le fichier de chaque sauvegarde et marque *perdu* celles qui ont disparu du dépôt (nettoyage du NAS, dépôt recréé). Elles ne sont plus proposées à la restauration ni comptées, une notification donne leur nombre et les comptes sans autre sauvegarde. Si les fichiers reviennent, la vérification suivante leur rend leur statut. Demande un agent 2.7.0.

### Changed

- **Menu** : les pages sont rangées en quatre rubriques (*Organisation*, *Sauvegarde*, *Surveillance*, *Configuration*) qui se replient, et le menu tient sur un écran de 768 px. Les directions sous *Comptes* sont repliées hors de cette page, sauf choix contraire. *Mise à jour Carbonio* n'est plus que dans *Paramètres*.
- **Tableaux** : les en-têtes et la barre de défilement restent visibles.
- **Boutons des lignes** : les comptes, les boîtes, les politiques de sauvegarde et d'archivage gardent les actions courantes ; les autres sont dans le menu « ⋮ », *Supprimer* en dernier.
- **Téléphone** : la liste des comptes s'affiche en fiches.
- **Recherche des comptes** : le champ ne se réduit plus à quelques lettres sur un écran moyen.

### Fixed

- **Catalogue** : après une sauvegarde complète, les éléments supprimés de la boîte entre-temps restaient affichés dans les sauvegardes suivantes. La prochaine sauvegarde complète d'un compte corrige les siens.
- **Rejeu sur le secours** : un rejeu resté longtemps en file échouait avec « manifest … not found », parce que la sauvegarde choisie à sa mise en file avait été supprimée entre-temps par la conservation. Il prend maintenant la dernière sauvegarde utilisable du compte au moment où il démarre.
- **Serveur de secours** : *Rendre principal* et *Rendre secours* demandent une confirmation. Un clic suffisait, à côté de *Supprimer*, qui est maintenant dans le menu « ⋮ ».
- **Téléphone** : la page des comptes ne déborde plus en largeur.

## [2.6.0] - 2026-12-26

### Added

- **Serveur de secours au tableau de bord** : retard, boîtes répliquées et boîtes en échec sont affichés dans la vue d'ensemble. Un bandeau prévient quand le secours est en retard, a des boîtes en échec, ne répond plus ou ne réplique plus. Avant, il fallait ouvrir *Paramètres* pour le savoir.
- **Jobs** : filtres *Période* et *Masquer les échecs rattrapés*, et types « rejeu sur le secours » et « sauvegarde du serveur ».
- **Erreurs en clair** : jobs, secours, restaurations, migrations et contrôles affichent une phrase (« Carbonio ne répondait pas… ») ; le message technique s'ouvre avec *Détail technique*.
- **Volume stocké** : le tableau de bord affiche aussi l'espace occupé sur le NAS, et l'onglet Stockage explique l'écart entre les deux chiffres.

### Changed

- **Centre de notifications** : un redémarrage de Carbonio fait une seule entrée (« 5 services arrêtés puis rétablis »), et les rappels répétés sont regroupés. Les e-mails et Telegram sont toujours envoyés un par un.
- **Heure des notifications** : les dates sont écrites dans le fuseau réglé dans *Paramètres → Notifications*, au lieu de l'heure UTC (fuseau par défaut : UTC, à changer s'il ne l'a jamais été). Le type de tâche y est traduit.
- **Planifications** : « toutes les 15 minutes » au lieu de `*/15 * * * *`. L'expression reste dans l'infobulle, et sa traduction s'affiche sous le champ de saisie.

### Fixed

- **Échecs < 24 h** : une boîte sauvegardée avec succès depuis n'est plus comptée en échec, et la tuile ouvre exactement les échecs qu'elle compte, au lieu de tous les échecs depuis le début.
- **Sécurité « OK »** : l'onglet n'affiche plus « OK » quand un administrateur n'a pas la double authentification.
- **Certificat Carbonio** : une demande de renouvellement ou de test restée sans résultat pendant une heure n'est plus affichée « en cours » ; l'interface dit que l'agent n'a pas répondu.
- **Mise à jour des agents** : un ancien refus n'est plus affiché à côté d'un agent à jour.
- **Mise à jour Carbonio** : un paquet en attente sur les deux serveurs n'est plus compté deux fois.

## [2.5.3] - 2026-12-25

### Fixed

- **Démarrage automatique de Carbonio, redémarrage de la boîte aux lettres et mise à jour des agents** : ils étaient toujours refusés sur Ubuntu avec « packages being installed (unattended-upgr) ». L'agent prenait le service permanent `unattended-upgrade-shutdown`, qui attend seulement l'arrêt du serveur, pour une installation en cours. Une vraie exécution de `unattended-upgrade` bloque toujours ces actions.

  Les agents 2.5.2 et antérieurs ont ce défaut : ils refusent aussi cette mise à jour. Il faut l'installer une fois à la main (`dpkg -i`), sur le principal et sur le secours.

## [2.5.2] - 2026-12-24

### Fixed

- **Active Directory injoignable** : une panne de l'annuaire n'est plus comptée comme un mauvais mot de passe et ne verrouille plus les comptes. L'audit indique `directory_unavailable`.
- **Compte AD déplacé ou renommé** : l'audit indique `directory_moved`, et *Comptes d'accès → Modifier* permet de le **relier**, même sans mot de passe local.
- **Compte Carbonio renommé dans un autre domaine** : il est rattaché à son nouveau domaine, et les droits par domaine suivent.
- **Certificat Carbonio** : si le déploiement échoue, la clé du certificat en place est remise.

### Security

- Interface : `react-router` 7 et `i18next` 27, qui corrigent les alertes de sécurité connues.

### Changed

- La CI GitHub s'exécute aussi sur les branches `feature/**`.

## [2.5.1] - 2026-12-24

### Fixed

- **Purge** : elle ne s'exécute plus en même temps qu'une sauvegarde ou un archivage, et sa liste est recalculée à chaque tentative. Avec plusieurs tâches en parallèle, elle pouvait supprimer un contenu qu'une sauvegarde en cours venait de réutiliser.
- **Copie 02** :
  - si le dépôt principal est recréé, l'ancienne copie est mise de côté dans `previous/` au lieu d'être effacée ;
  - une erreur de lecture du dépôt arrête la réplication au lieu de faire passer les fichiers pour supprimés.
- **Éléments en erreur** : un élément qu'une sauvegarde n'a pas pu lire est relu à la sauvegarde suivante. Il était ignoré jusqu'à sa prochaine modification ou jusqu'à une sauvegarde complète.
- **Reprise d'une sauvegarde interrompue** : les éléments modifiés pendant l'interruption sont relus.

### Security

- Les tâches root de l'agent ne suivent plus les liens symboliques placés dans les dossiers de l'agent.
- L'adresse IP du journal d'audit et de la limite de connexions ne peut plus être choisie par le client (`X-Forwarded-For`).

## [2.5.0] - 2026-12-21

### Added

- **Active Directory** : *Paramètres → Sécurité → Annuaire Active Directory* (serveur `ldaps://` ou StartTLS, compte de service au mot de passe chiffré, base, groupe autorisé, CA, bouton Tester).
- Connexion par identifiant CarboRewind, **adresse e-mail**, **identifiant AD** (`nom` ou `DOMAINE\nom`) ou **UPN**.
- **Lier** un compte AD à un compte local, ou **fusionner** le compte créé à la première connexion AD dans un compte local : l'utilisateur se connecte alors avec **l'un ou l'autre mot de passe** (local ou AD). Un compte annuaire peut aussi recevoir un mot de passe local.
- Migration 0040 : colonnes `ldap_dn`, `ldap_login`, `ldap_upn` sur `users`.

## [2.4.0] - 2026-12-20

### Added

- **Paramètres → Stockage → Maintenance du stockage** : des plages hebdomadaires (jours, début, fin, fuseau) et une suspension ponctuelle.
  - Pendant une plage, aucun job ne touche au dépôt : sauvegardes, restaurations, purge, copie 2, secours, archivage, sauvegarde du serveur.
  - Ce qui devient dû pendant la plage attend la fin puis démarre ; rien n'échoue. Les migrations IMAP continuent.
  - Le tableau de bord affiche un bandeau tant que la maintenance dure.

## [2.3.2] - 2026-12-20

### Fixed

- **Dépôt neuf** :
  - si l'instantané précédent d'une boîte n'existe plus, l'agent fait une sauvegarde complète au lieu d'échouer ;
  - la copie 02 reprend la clé et l'identité d'un dépôt recréé, même quand les fichiers ont la même taille.

  Procédure dans `docs/repository.md` (« Repartir d'un dépôt neuf »).

## [2.3.1] - 2026-12-20

### Fixed

- **Sauvegardes quand le NAS disparaît un moment** : l'agent attend désormais jusqu'à 30 minutes que le dépôt revienne, au lieu de faire échouer d'un coup toutes les boîtes. C'était le cas le 20/12 : le QNAP récupérait de l'espace (« Reclaiming ») et 947 boîtes ont échoué avec `FileNotFoundError`. L'agent n'écrit rien sous un point de montage vide. Le message d'erreur donne maintenant le chemin manquant.

## [2.3.0] - 2026-12-15

### Added

- **Tableau de bord → Services & file d'attente** (super-administrateurs). Une carte par serveur Carbonio :
  - en-tête : heure du relevé, file d'attente, nombre de services actifs ;
  - services en liste sur deux colonnes, avec port et état ;
  - pied : certificat TLS de Carbonio, avec le test à blanc et le renouvellement.

  Sous les cartes, les messages bloqués de la file d'attente. La pastille de l'onglet compte les services arrêtés.

### Changed

- **Supervision** : les services Carbonio s'affichent dans la même carte en liste.
- **Sécurité & Système** : la pastille ne compte plus les services arrêtés, qui ont désormais leur onglet.

## [2.2.9] - 2026-12-15

### Fixed

- **Habillage du webmail Carbonio** : la poignée qui redimensionne la liste et le message n'était plus visible depuis la 2.2.8. Elle prend la forme d'une petite barre de prise au milieu de l'espace entre les deux cartes, rouge au survol, sans le trait sur toute la hauteur. Pour l'appliquer, relancer `install.sh` du dossier `lnhc-branding` sur chaque serveur Carbonio.

## [2.2.8] - 2026-12-15

### Changed

- **Icône d'onglet LNHC** : nouvelle icône de la maquette, un carré rouge arrondi avec un « L » clair et une barre orange sur fond bordeaux. Elle remplace `favicon.svg`, `favicon.png` (32 px) et `favicon.ico` (16, 32 et 48 px) dans `deploy/carbonio/lnhc-branding/`, pour la page de connexion et le webmail.

### Fixed

- **Habillage du webmail Carbonio** : un petit trait vertical traversait l'espace entre la liste des messages et le message affiché. C'était la poignée de redimensionnement de Carbonio ; elle devient invisible et sert toujours.

Pour appliquer ces deux changements, relancer `install.sh` du dossier `lnhc-branding` sur chaque serveur Carbonio.

## [2.2.7] - 2026-12-15

### Changed

- **Habillage du webmail Carbonio, pastilles d'initiales** : elles ne prennent plus les couleurs aléatoires de Carbonio (turquoise, violet, rose). Comme sur la maquette, elles ont un simple contour dans la liste des messages. Elles sont rouges pour un message non lu ou ouvert, pour le compte en haut des dossiers et pour l'expéditeur du message affiché. Pour l'appliquer, relancer `install.sh` du dossier `lnhc-branding` sur chaque serveur Carbonio.

## [2.2.6] - 2026-12-15

### Fixed

- **Habillage du webmail Carbonio** : dans les coins arrondis des cartes apparaissait un bout plus clair que le fond. C'était la couleur de deux conteneurs de Carbonio placés derrière les cartes (parents de la colonne d'icônes et de la liste des messages) ; ils deviennent transparents. Pour l'appliquer, relancer `install.sh` du dossier `lnhc-branding` sur chaque serveur Carbonio.

## [2.2.5] - 2026-12-15

### Fixed

- **Habillage du webmail Carbonio** : dans l'en-tête, le bouton « Nouveau » et la barre de recherche touchaient le bas de la carte, parce que l'espacement des cartes ne leur laissait que 50 px sur 60. L'en-tête passe à 70 px et la partie basse prend la place restante : la page tient toujours dans l'écran. Pour l'appliquer, relancer `install.sh` du dossier `lnhc-branding` sur chaque serveur Carbonio.

## [2.2.4] - 2026-12-15

### Fixed

- **Habillage du webmail Carbonio** :
  - les bandes de titre (compte dans les dossiers, « / Envoyé » dans la liste, panneau vide de droite) avaient un fond gris-bleu qui cassait le liseré des cartes. Elles sont maintenant blanches en mode clair et de la couleur de la carte en mode sombre ; le liseré est dessiné par-dessus le contenu ;
  - les séparateurs gris-bleu prennent la ligne chaude de la maquette ;
  - le bouton de recherche désactivé (champ vide) était rose pâle : il est rouge clair `#E07F78`.

  Pour l'appliquer, relancer `install.sh` du dossier `lnhc-branding` sur chaque serveur Carbonio.

## [2.2.3] - 2026-12-15

### Fixed

- **Habillage du webmail Carbonio** : la jonction entre la colonne des dossiers et la liste des messages était plus large que les autres, et barrée d'un trait gris (le séparateur d'1 px de Carbonio, qui porte la flèche de repli). Ce séparateur devient invisible et sans largeur ; la flèche de repli reste. Toutes les jonctions font maintenant 10 px. Pour l'appliquer, relancer `install.sh` du dossier `lnhc-branding` sur chaque serveur Carbonio.

## [2.2.2] - 2026-12-15

### Fixed

- **Habillage du webmail Carbonio, mode clair** : les boutons, la sélection, les compteurs et les liens restaient bleus. Le service Carbonio `/zx/login/v3/config` répond 502 et ne transmet pas la couleur principale réglée par `zmprov`. `lnhc-webmail.js` remplace désormais lui-même les bleus du thème Carbonio par les rouges LNHC dans ses règles de style, en mode clair uniquement (le mode sombre a déjà ses variables). Pour l'appliquer, relancer `install.sh` du dossier `lnhc-branding` sur chaque serveur Carbonio.

## [2.2.1] - 2026-12-15

### Fixed

- **Habillage du webmail Carbonio** : les icônes de la colonne d'applications, à gauche, étaient décalées et rognées, parce que l'espacement des cartes réduisait la colonne à 39 px pour des boutons de 36 px. La colonne passe à 59 px. Pour l'appliquer, relancer `install.sh` du dossier `lnhc-branding` sur chaque serveur Carbonio.

## [2.2.0] - 2026-12-15

### Added

- **Habillage du webmail Carbonio**, d'après la maquette « Webmail LNHC » (`deploy/carbonio/lnhc-branding/`). Les panneaux deviennent des cartes arrondies séparées, sur un fond `#F8F4F3` en mode clair ou bordeaux en mode sombre. Le rouge LNHC `#C82323` devient la couleur principale (boutons, dossier actif, message sélectionné, pastilles) grâce au réglage officiel de Carbonio. En mode sombre, les gris et les bleus de DarkReader prennent les teintes de la maquette. La disposition, les menus et les fonctions de Carbonio ne changent pas. Nouveau fichier `lnhc-webmail.js` ; `lnhc-branding.sh` l'installe, l'ajoute à la page du webmail et règle la couleur principale. Pour l'appliquer, relancer `install.sh` du dossier `lnhc-branding` sur chaque serveur Carbonio.

## [2.1.1] - 2026-12-15

### Fixed

- **Page de connexion de la messagerie Carbonio** : le fond affiche de nouveau une image, `login-bg.jpg` (arrière-plan futuriste sans texte, 86 Ko), assombrie comme sur la maquette. La 2.1.0 n'avait qu'un dégradé. `install.sh` et `lnhc-branding.sh` copient la nouvelle image ; sans elle, le dégradé reste en dessous. Pour l'appliquer, relancer `install.sh` du dossier `lnhc-branding` sur chaque serveur Carbonio.

## [2.1.0] - 2026-12-15

### Changed

- **Page de connexion de la messagerie Carbonio** (`deploy/carbonio/lnhc-branding/lnhc-branding.sh`) : nouvelle présentation « Messagerie Professionnelle LNHC ». Thème sombre aux couleurs LNHC, carte de connexion à gauche (en-tête « LNHC م.و.س.ب · Carbonio », champs sombres, bouton rouge) et titre institutionnel à droite sur grand écran. Le fond est dessiné en CSS : `wallpaper.jpg` porte déjà un titre dans l'image, qui aurait fait doublon. Le formulaire reste celui de Carbonio, et aucune ressource n'est chargée depuis Internet. Pour l'appliquer, relancer `install.sh` du dossier `lnhc-branding` sur chaque serveur Carbonio : le déclencheur APT reprend ensuite la nouvelle page après chaque mise à jour.

## [2.0.0] - 2026-12-15

### Fixed

- **Agent : mises à jour, suppression dans la file d'attente et redémarrage de mailbox.** Le service root `carborewind-ops` échouait à chaque demande (« control ops must run as root ») : le lanceur `/usr/bin/carborewind-agent` repassait sa commande en utilisateur `carborewind`. Elle garde maintenant root, comme `control apply` et `cert apply`. Un test vérifie que chaque service root du paquet figure dans les exceptions du lanceur.
- **Étape manuelle, une seule fois** : un agent installé ne peut pas recevoir cette correction par la mise à jour automatique, puisque c'est elle qui était en panne. Installer le paquet à la main sur chaque serveur Carbonio (`apt-get install ./carborewind-agent_….deb`). Les mises à jour suivantes se feront seules.

## [1.9.2] - 2026-12-15

### Fixed

- **Comptes → Supprimer / Modifier** depuis une ligne de la liste : le formulaire s'ouvre dans une fenêtre par-dessus la page (Échap, ✕ ou un clic à côté pour la fermer). Il s'affichait en haut de la page, hors de vue quand la liste était défilée : le clic sur la corbeille semblait ne rien faire.
- CHANGELOG : titre de la version 1.9.1 en double.

## [1.9.1] - 2026-12-15

### Fixed

- **Renouvellement du certificat HTTPS** : quand Let's Encrypt ou Cloudflare est injoignable (DNS, pare-feu, proxy), la notification d'échec le dit. Elle n'accuse plus le jeton Cloudflare et indique quoi vérifier (`getent hosts acme-v02.api.letsencrypt.org`, `/etc/resolv.conf`).

## [1.9.0] - 2026-12-14

### Added

- **Listes → Modifier** : la liste s'ouvre sur place. On y modifie le nom et la description, on cherche parmi ses comptes, on en retire (un par un ou par sélection) et on en ajoute par recherche (adresse, nom, alias).
- **Politiques → Comptes** : affiche les comptes couverts par une politique.
  - Pour une sélection de comptes ou une liste, les comptes s'ajoutent et se retirent sur place.
  - Pour un domaine, un compte ou tous les comptes, **Changer la cible** ouvre la politique.
- La cible d'une politique existante peut être changée (domaine, compte, sélection, liste, tous les comptes) : `PATCH /api/policies/{id}` avec `target_type` et `target_id`. Les droits sont vérifiés sur la nouvelle cible.
- Nouveau filtre `pol:in:<id>` de la liste des comptes : les comptes couverts par une politique, même suspendue.

## [1.8.2] - 2026-12-14

### Fixed

- Installation : le paquet de l'agent n'était pas construit quand `install-server.sh` était lancé en root via `sudo -i` depuis un compte personnel, avec un clone dans `/root`. Le compte personnel ne pouvait pas entrer dans le clone (« Permission denied »), si bien que le serveur ne proposait aucune mise à jour et que les agents restaient sur leur version. Le paquet est maintenant construit par le propriétaire du clone.

## [1.8.1] - 2026-12-14

### Fixed

- Supervision, test à blanc du certificat Carbonio : un agent antérieur à 1.4.0 ignorait l'option « à blanc » et lançait un vrai renouvellement, sans que l'interface le signale.
  - Le test est désormais refusé pour ces agents, avec un message demandant leur mise à jour.
  - Si un agent répond par un renouvellement normal à une demande de test, la Supervision l'indique.
  - Une demande en attente reste affichée même quand un résultat plus ancien existe.
  - Les messages de l'agent (« renouvellement demandé ») sont traduits.

## [1.8.0] - 2026-12-14

### Added

- Migrations : les boîtes sélectionnées dans un lot peuvent être déplacées vers un autre lot (`POST /api/migrations/mailboxes/move`).
  - Destination, mot de passe et statistiques sont conservés.
  - Ne sont pas déplacées : une boîte en cours de copie, ou une boîte que l'autre lot copie déjà dans le même compte.
  - Vers un lot d'un autre serveur source, la copie suivante repart de zéro, sans créer de doublons.

### Changed

- Le certificat du nom du serveur (autorité locale, utilisé par les agents) n'est plus surveillé ni affiché quand un nom public existe. Il reste renouvelé automatiquement.
- La carte « Certificats HTTPS » du tableau de bord (onglet Sécurité & Système) affiche aussi le certificat de Carbonio sur chaque agent :
  - nom, émetteur, expiration, jours restants et dernier renouvellement ;
  - un lien vers la Supervision pour le renouveler ou le tester ;
  - la pastille d'état de la carte prend en compte ce certificat.

## [1.7.0] - 2026-12-14

### Changed

- Tableau de bord, onglet « Sécurité & Système » redessiné d'après la maquette :
  - IP bloquées : trois cases Adresses / Échecs / Bloquées et un bandeau vert quand rien n'est bloqué ;
  - origine du spam : domaine en police fixe et nombre de spams en pastille rouge ;
  - certificat HTTPS : une carte par certificat (nom, rôle, jours restants, émetteur, expiration) et un pied avec la dernière tentative, la prochaine vérification, « Forcer un nouveau certificat » et « Renouveler maintenant » ;
  - versions : la version de CarboRewind passe dans l'en-tête de la carte ; l'état des agents s'affiche en pastilles.
- Pastilles plus contrastées, en thème clair comme en sombre :
  - les onglets : « OK » vert foncé, nombres orange-brun, erreurs en rouge ;
  - les états du tableau de bord ;
  - le nombre de notifications non lues, en pastille bleue à côté de la cloche.

## [1.6.0] - 2026-12-13

### Changed

- Tableau de bord : la mise à jour Carbonio CE a son propre onglet « Mise à jour Carbonio » au lieu d'une bannière au-dessus des onglets :
  - l'onglet affiche une pastille avec le nombre de paquets en attente ;
  - le détail par serveur est ouvert d'emblée ;
  - quand tout est à jour, l'onglet affiche la version de chaque serveur.
- Centre de notifications : chaque message est cliquable. Il ouvre la page concernée et passe en « lu ».

## [1.5.0] - 2026-12-13

### Added

- Tableau de bord au design Stitch « Modern Tab Dashboard ». Il est organisé en onglets : Vue d'ensemble, Sauvegardes & Jobs, Stockage, Sécurité & Système et Analytique. Les onglets portent des pastilles d'état. La Vue d'ensemble affiche de grandes tuiles de chiffres clés et une carte « Capacité des disques ». Chaque widget peut être rangé dans un onglet depuis « Personnaliser ».
- Onglet Analytique (sur 7, 30 ou 90 jours, filtrable par direction) :
  - taux de réussite des sauvegardes comparé à la période précédente ;
  - débit et durée moyens ;
  - croissance du dépôt et courbe du volume sauvegardé ;
  - répartition réussies / partielles / échecs ;
  - tableau par direction (DG / DR).

  Nouvelle API `GET /api/dashboard/analytics`.
- Centre de notifications (cloche en haut à droite, super-administrateurs) :
  - les derniers messages e-mail et Telegram, avec filtres Alertes / Jobs / Système ;
  - un compteur de non lus et « Tout lire » ;
  - nouvelle API `GET /api/notifications/feed`.

  Pastille « Signal agent » dans la barre du haut.

### Changed

- Nouvelle palette sur toutes les pages, en thème sombre comme en clair :
  - fonds marine #11131B, cartes #191B23 et contours #434655 ;
  - bleu primaire #2563EB ;
  - bannières et pastilles en conteneurs tonaux ;
  - polices Red Hat Text (titres), Instrument Sans (texte) et Source Code Pro (chiffres et codes).

## [1.4.0] - 2026-12-13

### Added

- Supervision → Certificat TLS de Carbonio : bouton « Tester le renouvellement (à blanc) ». L'agent lance `certbot renew --dry-run` : rien n'est déployé ni redémarré et aucune notification ne part ; le résultat et la sortie de certbot s'affichent dans la Supervision (agent 1.4.0 requis).

## [1.3.0] - 2026-12-13

### Added

- Certificat HTTPS de l'autorité locale renouvelé automatiquement, 30 jours avant son expiration, avec la même autorité (rien ne change pour les agents ni pour les postes).
- Bouton « Renouveler maintenant » (tableau de bord, administrateurs) aussi en mode autorité locale, avec l'option « Forcer un nouveau certificat ».

### Changed

- Le service `acme` tourne dans tous les modes. Il suit le mode choisi par `install-server.sh` : autorité locale, Let's Encrypt via Cloudflare, ou certificat fourni (jamais touché).

## [1.2.0] - 2026-12-13

### Added

- Certificat HTTPS : nom public dans la zone Cloudflare (`install-server.sh --cloudflare --public-name carborewind.lnhc-dz.com`), quand la zone du nom du serveur n'est pas chez Cloudflare.
  - nginx choisit le certificat selon le nom demandé (SNI) : Let's Encrypt pour le nom public (navigateurs), autorité locale pour le nom du serveur (agents, inchangés).
  - La carte du tableau de bord et les alertes suivent chacun des certificats servis.

### Fixed

- La supervision ne regardait que le certificat du nom du serveur (`carborewind.lnhc.dz`), pas celui du nom présent dans la zone Cloudflare.

## [1.1.0] - 2026-12-13

### Added

- Certificat HTTPS Let's Encrypt pour CarboRewind, validé par le DNS de Cloudflare (`install-server.sh --cloudflare`, voir `docs/https.md`).
  - Fonctionne même si le nom du serveur pointe vers une adresse privée.
  - Le jeton d'API Cloudflare est demandé sans être affiché, puis gardé dans `deploy/secrets/cloudflare.ini` (root, 0600) ; il n'est ni dans `.env`, ni dans la sauvegarde.
  - Renouvellement automatique par le nouveau service `acme` (certbot), 30 jours avant l'expiration ; nginx recharge le nouveau certificat de lui-même.
  - Supervision : carte « Certificat HTTPS de CarboRewind » sur le tableau de bord (certificat réellement servi, dernière tentative, sortie de certbot, bouton « Renouveler maintenant »).
  - Notifications : expiration proche, certificat expiré, renouvellement réussi ou en échec. Métrique Prometheus `carborewind_server_certificate_expiry_seconds` et alerte associée.
  - `install-server.sh` refuse la bascule tant qu'un agent n'est pas en 1.1.0 (`--force-cloudflare` pour passer outre).

### Changed

- L'agent fait confiance aux autorités du système en plus de l'autorité locale reçue à l'enrôlement : le serveur peut passer à Let's Encrypt sans reconfigurer les agents.

## [1.0.0] - 2026-12-13

Première version numérotée. Elle regroupe tout ce qui a été livré jusqu'ici ; à partir de
maintenant chaque livraison a son numéro (voir `docs/versions.md`).

### Fixed

- Fil d'Ariane cliquable (Administration › Comptes › …). Un clic sur « Comptes », dans le menu ou le fil d'Ariane, ferme le formulaire ouvert (nouvelle boîte, modification, suppression) et revient à la liste.

### Changed

- Pare-feu (pfSense) : tout blocage est définitif, jusqu'à « Débloquer ».
  - Les adresses publiques que Carbonio suspend sont ajoutées à la liste Blocages → Pare-feu, au lieu d'y figurer seulement 7 jours après leur suspension. Celles suspendues ces 7 derniers jours sont reprises au premier téléchargement de la liste.
  - Plus de durée pour un blocage manuel ni pour les adresses d'un envoi massif ; les blocages existants deviennent permanents, y compris ceux arrivés à expiration (migration 0036).
  - Mettre une adresse en confiance dans Carbonio la retire aussi de la liste.

### Added

- Versions : un numéro unique (fichier `VERSION`, SemVer) pour le serveur, l'agent et
  l'interface. Le tableau de bord affiche la version de CarboRewind (avec le commit et la date
  d'installation) et celle de chaque agent, avec « à jour » ou « mise à jour en attente » par
  rapport au paquet proposé par le serveur. Le paquet de l'agent est numéroté
  `<version>+<date du commit>.<commit>` (par exemple `1.0.0+202612131030.abc1234`), toujours
  supérieur aux anciens `0.1.0~dev…` : les agents se mettent à jour vers la 1.0.0.
- Migrations IMAP : option de lot **Vider la boîte source après migration**. Après chaque copie, les messages présents dans Carbonio (copiés, doublons, ou copies précédentes retrouvées par leur Message-ID) sont supprimés du serveur source (`\Deleted` + `UID EXPUNGE`). Les messages en erreur, hors période ou introuvables restent sur la source, et rien n'est supprimé par un test ou une copie annulée. Le nombre de messages supprimés s'affiche par boîte et par lot. L'agent doit être à jour.
- Comptes, design « formulaire multi-onglets » : la création et la modification d'une boîte se font en onglets (Identité, Adresse e-mail, Rattachement, Coordonnées, Accès et quota, Options) avec Précédent / Suivant, l'adresse créée en en-tête et le bouton de copie ; « Créer la boîte » ouvre l'onglet incomplet et dit ce qui manque. Bouton « Nouvelle boîte » avec icône.
- Comptes : actions par icône sur chaque ligne et sur la sélection : **Désactiver** (statut `closed`), **Verrouiller**, **Réactiver**, en plus de Modifier et Supprimer. Action `close` (migration 0039) ; l'agent doit être à jour.
- Comptes : modification d'une boîte (icône crayon dans la liste, et sur la carte d'une boîte pour un gestionnaire d'entité) : identité, fonction, service, coordonnées, structure, classe de service, langue, carnet d'adresses. Action `modify` appliquée par l'agent (migration 0038) ; l'agent doit être à jour.
- Comptes : suppression d'une boîte depuis la liste (icône corbeille), réservée aux super-administrateurs, avec l'adresse à retaper.
- Gestion des boîtes e-mail par entité : nouveau rôle **Gestionnaire d'entité** (`entity_admin`), donné sur une structure (une DR) et valable pour les structures en dessous. L'informaticien de la DR n'a accès qu'au menu **Comptes**, restreint à ses boîtes :
  - création d'une boîte avec un formulaire complet (identité, adresse proposée `prenom.nom`, structure, service, coordonnées, mot de passe, quota, classe de service, langue, politique d'archivage, carnet d'adresses) ;
  - nouveau mot de passe, sauf pour un compte administrateur ;
  - quota ;
  - entrée ou sortie d'une politique d'archivage existante.

  Les demandes passent par l'agent, qui les applique en une minute environ ; leur résultat s'affiche sous « Demandes ». Les administrateurs retrouvent tout dans la page **Comptes** habituelle : bouton « Nouvelle boîte », section « Demandes », bloc « Archivage » sur la fiche d'un compte. Base : colonne `role_assignments.org_unit_id` et action `create` (migration 0037). L'agent doit être mis à jour pour créer les boîtes.
- Mise à jour de Carbonio : le serveur se choisit par son agent, sans taper d'IP. L'adresse est celle d'où l'agent se connecte à CarboRewind (nouvelle colonne `agents.last_ip`, migration 0035).
- Mise à jour de Carbonio : tests d'envoi et de réception après la mise à jour, suivis dans le journal Postfix du serveur :
  - interne : de la boîte de test vers elle-même ;
  - envoi vers l'extérieur : vers l'adresse du SMTP de secours des notifications ;
  - réception depuis l'extérieur : envoyé par le SMTP de secours vers la boîte de test (principal seulement, le MX ne pointe pas vers le secours).
  Si un test échoue, la configuration sauvegardée avant la mise à jour est remise (celle en place est gardée dans `/root/apres-maj-<date>`), Carbonio redémarré et les tests refaits.
- Mise à jour de Carbonio automatisée, depuis le menu Configuration → Mise à jour Carbonio, ou depuis le widget « Mise à jour Carbonio CE disponible ». CarboRewind déroule toute la procédure par SSH root, sur le principal ou le secours :
  - vérification, avec la clé d'hôte à confirmer et les paquets proposés ;
  - suspension de la réplication vers le secours ;
  - sauvegarde de la configuration Carbonio et Postfix dans `/root/avant-maj-<date>` ;
  - `zmcontrol stop`, puis `apt full-upgrade` en gardant les fichiers de configuration ;
  - `pending-setups -a`, dans un pseudo-terminal qui tape le mot de passe du cluster ;
  - remise du `master.cf` s'il a été écrasé ;
  - réinstallation de l'agent ;
  - installation des scripts de personnalisation de `deploy/carbonio/` ;
  - redémarrage ;
  - vérifications (services, circuit antivirus, ports, cbpolicyd, personnalisation, agent) ;
  - reprise de la réplication.

  Compte SSH au choix : un compte qui a sudo, comme hb86, avec son mot de passe ; toutes les commandes passent alors par `sudo`, et la connexion root reste fermée. Ou connexion root par une clé SSH propre à CarboRewind, créée par `install-server.sh`. La page donne la commande qui ajoute sa clé publique dans `/root/.ssh/authorized_keys`. Le mot de passe root reste possible, mais Ubuntu le refuse par défaut (`PermitRootLogin without-password`).

  Une étape en échec s'arrête, notifie et se reprend sans refaire les étapes terminées. Il faut confirmer qu'un instantané de la VM a été pris. Deux notifications : « Mise à jour de Carbonio terminée » et « Échec de la mise à jour de Carbonio ».

### Fixed

- Mise à jour Carbonio, bouton « Vérifier » : « Aucun paquet à mettre à jour » alors que le tableau de bord en annonçait. La vérification ne lisait que `apt list --upgradable`, dont elle ne gardait que les 200 dernières lignes. Elle compare maintenant aussi, comme l'agent, la version installée et la version proposée par APT de chaque paquet `carbonio*`, sur toute la sortie. Surtout, les serveurs en français répondaient « pouvant être mis à jour depuis » et « Candidat : », que la vérification ne reconnaissait pas : toutes les commandes passées par SSH s'exécutent désormais en anglais (`LC_ALL=C.UTF-8`).
- Alerte « Adresse IP bloquée par Carbonio » : une seule alerte par adresse et par 24 heures. Un attaquant qui continue d'essayer pendant son blocage fait écrire à Carbonio une nouvelle suspension à chaque tentative ; chacune était alertée comme un nouveau blocage (une notification Telegram par minute).
- `install-server.sh` s'arrêtait sur « container carborewind-scheduler-1 is unhealthy » et ne redémarrait ni l'interface ni le proxy. Le planificateur héritait du contrôle de santé de l'image API, qui interroge le port 8000, qu'il n'écoute pas. Il a désormais son propre contrôle : un fichier témoin, touché à chaque tour de boucle, de moins de 15 minutes.
- Mise à jour des agents : ils ne se mettaient pas à jour tout seuls.
  - Lancé depuis un shell root (sans `SUDO_USER`), `install-server.sh` ne reconstruisait pas le paquet de l'agent, en silence. Les agents se voyaient proposer l'ancien paquet, déjà installé. Le paquet est maintenant construit en tant que propriétaire du clone. Un échec est signalé, avec la fin du journal de construction, et l'ancien paquet n'est plus proposé.
  - « Mettre à jour automatiquement » est activé par défaut. On peut le désactiver sur la page Serveur de secours.

- Prévision « Stockage plein dans N jours » : elle n'est plus faussée par une réplication ou une migration. Exemple : « plein dans 2,2 jours » sur la VM de secours. La consommation est maintenant calculée sur le courrier reçu et envoyé par les boîtes sur 30 jours (nombre et taille des messages).
  - L'agent mesure la taille des messages envoyés et des messages déposés dans les boîtes (migration 0034).
  - Sans ces mesures, la prévision prend la croissance médiane du disque par jour, qui écarte les jours de copie massive.
  - L'alerte indique l'espace libre, la consommation estimée et sa base.
  - Le tableau de bord affiche le volume de courrier pris en compte.

- Trafic mail, alertes : la colonne « Valeur / seuil » affiche le seuil actuel des limites d'envoi. Quand il a changé depuis l'alerte, le seuil d'alors est rappelé en petit, avec « sous le seuil actuel » si la valeur ne le dépasse plus.

- Sauvegarde du serveur : « /etc/carborewind-server/env is missing » alors que le fichier existe. `install-server.sh` remplace `deploy/` et `server-state/` ; un conteneur `api` gardé de l'installation précédente voyait encore les dossiers supprimés. L'API et le planificateur sont maintenant toujours recréés, avant le reste de la pile, et l'installation vérifie que l'API voit `server-state/env`.

- Signatures : Carbonio affichait la version texte de la signature (une seule ligne, sans logo) parce qu'elle était envoyée en premier ; l'agent envoie maintenant la version HTML d'abord. Réappliquez la signature après la mise à jour de l'agent.

- Serveur de secours : un compte absent de la VM de secours était créé avec un mot de passe aléatoire sans ponctuation, refusé par une politique de mot de passe exigeante (`account.INVALID_PASSWORD: not enough punctuation characters`) ; il reçoit maintenant 32 caractères mêlant majuscules, minuscules, chiffres et ponctuation.

- Tableau de bord, carte Stockage : le NAS de sauvegarde, partagé par tous les agents, n'apparaît qu'une fois ; le disque d'une VM de secours est intitulé « Disque du serveur de secours » sans la part des e-mails (calculée pour le principal) ; les agents muets depuis plus d'une heure (enrôlements abandonnés) ne sont plus affichés, et le principal vient en premier.

- Agent non enrôlé : le service s'arrête avec un message clair (« not enrolled … ») au lieu d'une trace Python relancée toutes les 30 s.

- Documentation du serveur de secours : arrêter Carbonio avant de démarrer le clone sans réseau (mailboxd, sans LDAP, a écrit 800 Go de traces dans `mailbox.log` et rempli le disque) et vérifier que `mail.lnhc.dz` pointe sur la VM de secours avant de redémarrer Carbonio.

- Agent : `carborewind-agent enroll` lancé sans jeton affiche maintenant une invite (« enrolment token … ») et, si la ligne est vide, explique quoi coller au lieu de renvoyer une erreur HTTP 422 du serveur.

- Tableau de bord : le bandeau « Mise à jour Carbonio CE disponible » s'affichait comme un gros bouton bleu illisible ; il reprend la maquette (encadré ambre, nombre de paquets, date de vérification, ligne « paquet ancienne → nouvelle version », lien « Procédure de mise à jour » à droite) et s'ouvre toujours d'un clic pour le détail.
- **Suppression des messages de la file d'attente.** Elle passe désormais par Postfix
  (`postsuper -d`, exécuté en root par le nouveau service `carborewind-ops`). Le nombre de
  messages réellement supprimés est affiché. Avant, Carbonio pouvait répondre sans rien
  supprimer.

### Added

- Interface : menu latéral sombre dans les deux thèmes (maquette « Dark sidebar navigation ») — élément actif bleu, libellés de section en capitales, « Rewind » en bleu clair, édition « Carbonio CE » en pastille ; polices Mulish (titres), Instrument Sans (texte) et Spline Sans Mono (codes), servies par l'application.

- Structures : formulaire de modification dans une fenêtre (identification, rattachement, ID externe, coordonnées avec les valeurs héritées affichées en gris, aperçu dans la signature) ; nouveau champ Wilaya (`structure_wilaya`, `structure_location` dans les signatures). Script `deploy/org-units-update.sh` (commande `carborewind-api org-units-update`) : met à jour les structures existantes depuis un export du logiciel de gestion (colonnes ID, DG?/DR?/Unité?/Antenne?, Téléphone, Fax, Adresse, Wilaya), en simulation puis avec `--apply`, y compris les rattachements (colonnes Parent Unité / Parent DR / Parent DG ; `--keep-tree` pour ne pas y toucher ; `--ignore LNHC` pour écarter une structure absente) ; une structure enregistrée sous un autre code est retrouvée par son nom. Une antenne rattachée directement à sa DR n'est plus signalée « à rattacher ». L'import de la page lit les mêmes colonnes et nettoie les valeurs (préfixe « Adresse : », « ALGER (DZ) »).

- Signatures : plusieurs signatures communes (création par copie, suppression, nom unique), logo (adresse https ou image téléversée, largeur) inséré par le champ `{{logo}}`, nouveau modèle par défaut en tableau (logo à gauche, nom, fonction, Fax / Tél. / Mob., Web, e-mail, adresse). Structures : coordonnées (téléphone, fax, adresse, site web) saisies dans « Modifier » ou importées (colonnes Téléphone, Fax, Adresse, Site web), héritées de la structure parente et disponibles dans les signatures (`structure_phone`, `structure_fax`, `structure_address`, `structure_website`). Migration 0033.

- **Signatures** (nouveau menu) : une signature commune en HTML, remplie pour chaque boîte avec ses champs Carbonio (nom, fonction, service, téléphones, structure ; lignes masquées quand le champ est vide), posée par l'agent sur toutes les boîtes, une liste, une structure ou des adresses. Aperçu avec rendu par boîte et contrôle de la taille maximale de Carbonio, choix de la signature par défaut (nouveaux messages, réponses) sans écraser celle choisie par l'utilisateur (option), retrait en masse, suivi de l'application. HTML nettoyé à l'enregistrement (pas de script ni d'attribut d'événement). Migration 0032.

- Limites d'envoi : option « Bloquer aussi l'adresse IP d'où part l'envoi ». Au dépassement, les adresses publiques des envois SMTP authentifiés de la boîte (relevées par l'agent dans le journal Postfix, `sasl_username`) sont ajoutées au pare-feu pfBlockerNG pour N jours (7 par défaut). Jamais le réseau local, le VPN ni la liste blanche. Les adresses bloquées apparaissent dans l'alerte et dans l'e-mail.

- Mise à jour des agents depuis l'interface (page Serveur de secours, carte « Mise à jour des agents ») : le serveur signe le paquet de l'agent avec sa propre clé Ed25519 ; l'agent le télécharge en mTLS quand il est inactif, et root vérifie empreinte, signature, nom et version avant `dpkg -i`. Option « Mettre à jour automatiquement ». Un agent installé avant cette version doit être mis à jour une fois à la main.

- Enrôlement depuis l'interface : page Serveur de secours → **Ajouter un agent** (nom, serveur, rôle) affiche le jeton à usage unique et la commande `echo '<jeton>' | sudo carborewind-agent enroll` à copier ; bouton **Nouveau jeton** par agent pour réenrôler une VM sous le même nom (historique conservé, `POST /api/agents/{id}/token`). Le nom d'un agent supprimé ou jamais enrôlé peut être repris (interface et `agent-create`) ; un agent enrôlé est refusé.

- Alerte disque des serveurs Carbonio : l'agent envoie le remplissage de `/opt/zextras` et la taille de `/opt/zextras/log` (avec le plus gros fichier). Alertes `server_disk` (à partir de 85 %, renvoyée à 90 % puis 95 %) et `server_logs` (au-delà de 20 GB), par e-mail et Telegram, avec les commandes à lancer ; bandeau rouge sur le tableau de bord ; seuils dans Supervision → Réglages (0 = désactivé).

- Page Serveur de secours : bouton « Supprimer » (avec confirmation) pour un agent de secours enrôlé, par exemple les essais d'enrôlement abandonnés.

- Interface : nouvelle charte de la maquette Stitch « Redesign Studio » (ardoise, bleu #1D4ED8 / #60A5FA en sombre, conteneurs ambre / vert / rouge, rayons 6-8-12-16), polices DM Sans (titres), Geist Sans (texte) et Geist Mono (versions, dates), embarquées localement (aucun appel à Google Fonts).
- **Mise à jour Carbonio CE : widget cliquable** sur le tableau de bord, à la place du bandeau.
  - Un clic ouvre le détail par serveur, principal et secours : version installée, paquets à
    mettre à jour et nouveautés. Les nouveautés viennent du journal des modifications
    (`apt-get changelog`) et ne sont relevées qu'une fois par nouvelle version.
  - Le widget signale aussi quand le principal et le secours n'ont pas la même version de
    Carbonio.
  - La procédure de mise à jour couvre désormais le serveur de secours : le secours d'abord,
    comme répétition, avec la réplication suspendue.
- **Déblocage d'une IP : redémarrage du service mailbox au choix**, pour une prise en charge
  immédiate. Après « Débloquer », une deuxième question le propose. Dans « Adresses de
  confiance », une case à cocher fait de même. L'agent ajoute l'adresse puis lance
  `zmmailboxdctl restart`. Le webmail et IMAP sont coupés 1 à 2 minutes.
- **Tableau de bord : messages bloqués plus de 24 h.** Un bandeau orange apparaît quand des
  messages attendent depuis plus de 24 heures dans la file différée ou retenue. Il donne leur
  nombre, la date du plus ancien et un lien vers la file d'attente. Seul le serveur change :
  l'agent remontait déjà l'heure d'arrivée des messages.
- **Tableau de bord : mise à jour Carbonio CE disponible.** Une fois par heure, l'agent compare
  les paquets `carbonio*` installés avec ceux qu'APT installerait. Il ne fait que lire, sans
  `apt update` ni installation. Le bandeau liste les paquets (version installée → nouvelle), la
  date de la liste des paquets et un lien vers la procédure de mise à jour.
- **Documentation : mise à jour de Carbonio CE.** Nouveau chapitre « Exploitation de Carbonio ».
  - La procédure complète : préparation, trois sauvegardes, six étapes, contrôles, problèmes
    connus et retour arrière.
  - La personnalisation LNHC : le script `lnhc-branding.sh` et son installation.
  - Le paquet est versionné dans `deploy/carbonio/lnhc-branding/` : script, images et
    `install.sh`, qui pose un déclencheur APT relançant le script après chaque mise à jour.
- **Documentation intégrée** : menu principal **Documentation**, accessible à tous les
  utilisateurs. Les 28 pages de `docs/` y sont regroupées par chapitre, avec un sommaire.
  - Boutons « Ouvrir dans un nouvel onglet » et « Télécharger (HTML) ».
  - Le fichier `documentation.html` est autonome : il s'ouvre hors ligne et s'imprime.
  - Il est généré par `npm run docs`. Un test échoue s'il n'est plus à jour.
- **Restauration en masse.** Page Comptes : « Restaurer toutes les boîtes », « Restaurer le
  résultat » (recherche ou filtres) et « Restaurer la sélection ».
  - Une tâche par boîte, chacune depuis sa dernière sauvegarde ou la dernière avant une date
    donnée.
  - Mode « dossiers d'origine » par défaut : aucun doublon, rien d'écrasé. Simulation possible.
  - « Restaurer toutes les boîtes » se trouve sur la page Sauvegardes. Un message de
    confirmation rappelle le nombre de boîtes et le mode.
  - Une seule alerte récapitulative `restore_run` pour le lot.
  - API : `POST /api/restores/bulk`.
- **Exporter la liste des comptes** en Excel (.xlsx) ou CSV : les comptes du filtre en cours,
  avec les colonnes affichées. API : `POST /api/accounts/export`, inscrit au journal d'audit.
- **Barre de recherche compacte**, comme sur Odoo : « Exporter » et le compteur de lignes
  « 1-50 / 120 » ‹ › y sont regroupés.
- **Le filtre de la page Comptes est mémorisé.** En revenant sur la page par le menu, on
  retrouve la dernière recherche, avec ses filtres, son regroupement et son tri.
- **Modifier une structure** : code, nom et type, depuis la page Structures.
- **Le groupe Comptes du menu se replie et se déplie**, et son état est mémorisé.

### Changed
- **Serveur de secours** et **Reconstruction** passent dans **Paramètres**, comme onglets ; les
  anciennes adresses `/standby` et `/rebuild` y mènent.
- « Exporter des contacts » est dans le menu **Exporter** de la liste des comptes.
- Le logo d'origine revient en haut du menu.
- Le bouton « Listes de comptes » est retiré de la page Comptes. Les listes restent accessibles
  par le menu **Listes**.

### Fixed
- **Le serveur ne démarrait plus après une réinstallation** (API « unhealthy », connexion en
  erreur 500 : `get_logger() takes 1 positional argument`). L'image Docker installait les
  dernières versions des dépendances, et une nouvelle version de FastAPI était incompatible avec
  OpenTelemetry. L'image s'installe désormais avec les versions exactes de `uv.lock`, celles des
  tests.
- **Actions en masse des listes : un filtre « domaine » (ou sur la dernière sauvegarde)
  sélectionnait tous les comptes.** « Ajouter les résultats à une liste » utilisait les filtres
  de la liste des comptes sans leurs jointures ; il prend désormais exactement les comptes
  affichés.
- **Une seule alerte par lot de migration** : une boîte en échec dans un lot n'envoie plus
  d'alerte « job en échec » ; le message « Migration terminée » (titre avec le nombre d'échecs)
  liste les boîtes en échec regroupées par erreur. Le planificateur l'envoie aussi si deux copies
  finissant au même instant l'avaient fait manquer. Les tests de connexion n'envoient plus
  d'alerte (le résultat est sur la page du lot).
- **Agent : `AUTH_EXPIRED` sur toutes les boîtes jusqu'au redémarrage de l'agent.** Les clients
  HTTP gardaient les cookies de session envoyés par Carbonio (`ZM_ADMIN_AUTH_TOKEN`…) et les
  renvoyaient avec chaque requête ; une fois ce cookie expiré (12 h), Carbonio refusait tout,
  même avec un jeton neuf. L'agent ne garde plus aucun cookie : il envoie toujours son jeton.
- **Une seule alerte par sauvegarde lancée** : les boîtes d'un même créneau de politique, ou
  d'une sauvegarde de plusieurs boîtes lancée à la main, ne déclenchent plus une alerte
  « job en échec » ou « sauvegarde partielle » chacune. Une fois toutes terminées, un seul
  message `backup_run` récapitule le lancement (réussies, partielles, en échec), avec les échecs
  regroupés par erreur. Une boîte sauvegardée seule garde son alerte.
- Agent : la durée maximale du mot de passe est lue dans `zimbraPasswordMaxAge`.
- **Agent : jeton Carbonio expiré** (`service.AUTH_EXPIRED`, `AUTH_REQUIRED`, ou cookie refusé
  en REST) en cours de migration, de sauvegarde ou de restauration — Carbonio redémarré, jetons
  révoqués : l'agent s'authentifie de nouveau et refait l'appel une fois, au lieu d'échouer.

### Changed
- **Nouveau design de l'interface** (maquette « Redesign d'interface ») : thème sombre bleu
  nuit par défaut (le thème clair et « système » restent au choix dans le menu du compte),
  polices Instrument Sans / Mulish / Source Code Pro et icônes Material Symbols servies par
  l'application (aucun appel externe). Menu latéral avec en-tête de marque et Comptes dépliable
  par direction ; barre du haut avec fil d'Ariane ; page Comptes : titre et résumé (nombre de
  comptes, domaine, dernière synchronisation), actions à gauche et « Exporter des contacts » en
  bouton principal, barre de recherche et filtres avec icônes, adresses en police à chasse fixe,
  utilisation en barre (orange à partir de 70 %, rouge à 90 %), pagination numérotée
  « Affichage de 1 à 50 sur N résultats » (la taille de page passe dans le menu Colonnes). Sous
  1024 px, le menu devient un tiroir ouvert par le bouton ☰.

### Added
- **Structures de l'organisation : DG, DR → unité → antenne** (menu Structures, migration
  0029). Arbre importé d'un fichier `.xlsx` / `.csv` (Code, Nom, ID externe, Parent, Type ; le
  type se déduit du nom) ou saisi à la main ; déplacement (sans boucle possible), renommage,
  suppression. Une antenne pas encore sous une unité est signalée « à rattacher ». Chaque compte
  appartient à une structure au plus : **affectation en masse** depuis une sélection, depuis tous
  les résultats d'une recherche ou en collant des adresses ; retrait. Le menu **Comptes** propose
  **une entrée par direction** (DG, chaque DR) ; la liste des comptes gagne le filtre Structure
  (la structure et tout ce qui est en dessous, ou « sans structure »), la colonne Structure
  (chemin complet en infobulle) et le regroupement par structure. Voir
  [docs/org-units.md](docs/org-units.md).
- **Listes de comptes et sauvegarde programmée par liste** (menu Listes, migration 0028) :
  listes nommées, multi-domaines ; ajout en masse depuis une sélection, depuis tous les résultats
  d'une recherche ou d'un filtre, ou en collant des adresses (alias reconnus) ; filtre et colonne
  « Liste » dans les comptes ; une politique peut viser une liste (« Programmer la sauvegarde ») et
  suit sa composition à chaque passage. Voir `docs/account-lists.md`.
- **Export de contacts pour Outlook (CSV)** : Comptes → Exporter des contacts. Les comptes d'un ou
  plusieurs domaines (nom, fonction, société, téléphones, adresse) et/ou les correspondants d'une
  ou plusieurs boîtes (expéditeurs des messages sauvegardés, avec nombre de messages et date du
  dernier), fusionnés par adresse, aux colonnes de l'export d'Outlook ; UTF-8 ou Windows-1252,
  catégorie, filtres (date, minimum de messages, adresses internes et automatiques), protection
  contre les formules, droits par domaine, audit. Voir `docs/contacts-export.md`.
- **Reconstruction du serveur Carbonio depuis l'interface** (menu Reconstruction) : avec
  l'adresse d'une VM Ubuntu neuve, un compte SSH et son mot de passe, et la clé du dépôt,
  CarboRewind installe Carbonio CE, recrée les domaines et son compte de service, installe
  l'agent, monte le NAS, vérifie les sauvegardes, enrôle l'agent en secours et recrée chaque boîte
  depuis sa dernière sauvegarde ; il ne reste qu'à basculer. Empreinte SSH à confirmer, secrets
  chiffrés puis seulement en mémoire, journaux masqués, reprise à l'étape en échec. L'inventaire
  rattache à son historique un compte recréé sous la même adresse avec un nouvel identifiant.
  Voir `docs/rebuild.md` (à tester d'abord sur une VM de test).
- **Sauvegarde du serveur CarboRewind** (Paramètres → Sauvegarde du serveur, migration 0027) :
  archive chiffrée de la base, du `.env`, de `tls/` et de l'autorité des agents, programmée
  (tous les jours à 2 h 20 par défaut) ou à la demande, déposée par l'agent sur le NAS 01
  (`<dépôt>/server/`) et recopiée sur le NAS 02 par la copie 02 ; rétention réglable ; alerte
  « job en échec » en cas d'échec ou si aucun agent ne la prend en 6 h. Chiffrement X25519 +
  AES-256-GCM : la clé privée est fournie une seule fois dans l'interface, le serveur ne garde
  que la clé publique. Restauration complète sur une VM neuve avec
  `install-server.sh --restore <archive>` (voir `docs/server-backup.md`).
- **Pare-feu (pfSense / pfBlockerNG)** : bouton **Bloquer** à côté de chaque adresse (IP
  bloquées, origine du spam) et onglet Blocages → Pare-feu pour bloquer une adresse ou un réseau
  à la main, pour une durée ou sans limite (migration 0026). CarboRewind publie la liste dans un
  flux texte IPv4 / IPv6 que pfBlockerNG télécharge (`/api/feeds/firewall/<jeton>/ipv4.txt`) :
  jeton aléatoire dont seul le condensé est gardé, téléchargement limitable à l'adresse de
  pfSense, date du dernier téléchargement affichée. Option : y ajouter les adresses publiques
  suspendues par Carbonio. La **liste blanche** (adresses de confiance de Carbonio et exclusions)
  n'y figure jamais : un réseau bloqué est découpé autour d'elle.
- **Synchronisation automatique d'un lot de migration** : nouvelle copie incrémentale de toutes
  les boîtes du lot toutes les N minutes, heures ou jours (15 minutes à 7 jours), jamais pendant
  qu'une copie du lot est en cours ; notification seulement en cas d'échec.
- **Mots de passe des boîtes** : l'inventaire relève la date du dernier changement et la durée
  maximale (`zimbraPasswordModifiedTime`, `zimbraPasswordMaxAge` du compte ou de sa classe
  de service) ; colonne « Expiration du mot de passe », filtre prêt à l'emploi, alerte du
  tableau de bord, ligne de la Supervision et notification quotidienne `password_expiring`
  (seuil réglable, 7 jours par défaut, migration 0025). **Réinitialisation** depuis la fiche du
  compte (génération d'un mot de passe robuste, changement obligatoire à la connexion) :
  appliquée par l'agent (`SetPasswordRequest`), le mot de passe n'est conservé que chiffré, le
  temps que l'agent l'applique (une heure au plus), et n'apparaît dans aucun journal.
- **Expéditeurs de confiance** (Blocages → Expéditeurs de confiance) : adresses ou domaines
  jamais classés comme spam, appliqués par l'agent dans `amavisWhitelistSender` de chaque
  domaine local. Refusés : vos propres domaines, un grand fournisseur sans confirmation, et une
  entrée déjà dans les expéditeurs bloqués (une entrée est dans une seule liste).
- **Tableau de bord cliquable** : chaque chiffre ouvre la liste filtrée sur ce qu'il compte
  (comptes sans sauvegarde réussie depuis 24 h, jamais sauvegardés, partiels, jobs en échec…),
  et chaque widget a un lien « Tout voir » vers sa page avec ses propres filtres. Nouveau filtre
  de comptes `protected_24h` (sauvegarde complète dans les dernières 24 h), utilisé aussi par le
  filtre prêt à l'emploi « Sans sauvegarde réussie depuis 24 h ».
- **Certificat HTTPS local** : sans `--tls-cert`, `install-server.sh` crée une autorité locale
  (`tls/local-ca.crt`, à importer dans les racines de confiance des navigateurs) qui signe le
  certificat du serveur ; `--local-ca` remplace ainsi un ancien certificat auto-signé, que
  Chrome refuse même importé. `server.crt` contient la chaîne complète.
- **Origine du spam** : boîtes destinataires de chaque expéditeur (migration 0024) ; un
  expéditeur vide `<>` est affiché comme avis de non-remise (rebond), avec la boîte
  concernée et l'explication (backscatter, SPF / DKIM / DMARC) — il ne peut pas être bloqué.
- **Menu « Blocages »** : tout ce qui bloque est regroupé en onglets — expéditeurs bloqués,
  origine du spam, IP bloquées et adresses de confiance, comptes verrouillés (avec
  déblocage), limites d'envoi, listes noires (DNSBL). Ces sections quittent Trafic mail et
  Paramètres.
- **Expéditeurs bloqués** (Trafic mail) : « Origine du spam » affiche les adresses
  d'expéditeur derrière chaque réseau, avec « Bloquer l'adresse » / « Bloquer le domaine »
  (pas pour les grands fournisseurs : outlook.com, gmail.com…). La liste est appliquée par
  l'agent à `amavisBlacklistSender` de chaque domaine local de Carbonio (messages classés
  en spam) ; débloquer la retire.
- **Certificat TLS** (Supervision, Paramètres → Agent) : date d'expiration lue toutes les
  heures sur 443, 993, 25 et 587 pour le nom du serveur choisi ; alerte toutes les heures
  sous N jours (7 par défaut) ; renouvellement Let's Encrypt automatique à N jours ou
  « Renouveler maintenant » (service root `carborewind-cert.path` : certbot renew,
  zmcertmgr deploycrt, redémarrage du proxy et du MTA).
- **Serveur de secours** (page « Serveur de secours », docs/standby.md) : une VM clone du
  serveur Carbonio, avec une autre IP, est tenue à jour à partir des sauvegardes. Son agent
  a le rôle « secours » (`agent-create … --role standby`) : il ne sauvegarde rien et
  rejoue le dernier instantané de chaque boîte (comptes créés si absents, messages
  ajoutés / supprimés / déplacés, drapeaux, contacts et agendas, dossiers). Retard réglable
  (5 à 1440 min), état et boîtes en échec, « Synchroniser maintenant », bascule avec
  confirmation (le secours devient principal). Migration 0023.
- **Quotas** : modifier le quota d'une boîte (fiche du compte → Gestion de la boîte → « Modifier
  le quota ») ou de plusieurs à la fois (page Comptes : cocher les comptes → « Modifier le
  quota »), en Go ou illimité, avec motif facultatif. L'agent l'applique dans Carbonio
  (`zimbraMailQuota`) dans la minute ; demande et résultat sont audités (migration 0022).
- **Redémarrage automatique de Carbonio** (Paramètres → Agent, désactivé par défaut) : si le
  MTA, le LMTP, l'annuaire ou le serveur de boîtes restent arrêtés N minutes (5 par défaut),
  l'agent fait lancer `zmcontrol start` par un service root dédié
  (`carborewind-control.path`, commande fixe). Jamais pendant apt / dpkg ni quand il est suspendu
  depuis la Supervision, au plus 3 fois en 6 h. Puis **test d'envoi automatique** vers une adresse
  interne et une adresse externe, suivi dans le journal du MTA (distribué / différé / refusé,
  avec la raison). Bouton « Tester l'envoi maintenant », alertes e-mail et Telegram.
- **Fuseau horaire** : liste déroulante au lieu d'un champ texte.

### Fixed
- **Sauvegarde incrémentale** : l'arborescence des dossiers est relue entière ; les dossiers
  supprimés n'y restaient plus, et un nouveau sous-dossier avait un chemin incomplet.
- **Migration / restauration : « inline message too large »** : Carbonio refusait les messages
  envoyés dans la requête au-delà de sa limite (bien en dessous de 4 Mo). Ils passent désormais
  par le téléversement (`/service/upload`), la limite apprise est retenue pour les suivants ; les
  messages en échec sont repris à la copie suivante du lot.
- **Sauvegardes** : pause des lectures quand moins de 10 % de la RAM est disponible.
- **Mise à jour pendant des sauvegardes** : à l'arrêt, l'agent rend ses jobs en cours au
  serveur avec leur point de reprise. Ils reprennent dès le redémarrage, sans attendre 5 minutes
  et sans consommer de tentative. Pendant la mise à jour du serveur, l'agent réessaie ses appels
  pendant environ 2 min 30.

### Added
- Supervision → **File d'attente des e-mails** (super-administrateurs) : nombre de messages par
  file, liste des messages différés et en attente (« hold ») avec expéditeur, destinataires,
  ancienneté et raison, résumé des raisons, actualisée toutes les 20 secondes. Actions :
  **Renvoyer**, **Mettre en attente** / **Libérer**, **Supprimer** (confirmation en tapant le
  nombre de messages) et **Tout renvoyer maintenant** (`postqueue -f`). Les actions passent
  par l'agent au relevé suivant (moins d'une minute), sont tracées dans l'audit et leur
  résultat s'affiche (« Dernières actions »). La file est lue même quand la liste des services
  Carbonio est indisponible (par exemple `zimbraLogHostname` non configuré).

### Added
- Supervision → **envoi des e-mails par Postfix** : en plus des services et des ports, l'agent
  vérifie que Postfix peut réellement distribuer (lu dans le journal du MTA, sans droit
  supplémentaire) :
  - **circuit antivirus** (Postfix → Amavis → Postfix) : en panne sur « connect to transport
    private/smtp-amavis… refused » ou « mail transport unavailable » — le cas d'une mise à jour
    de Carbonio qui remet le `master.cf` d'origine —, rétabli dès qu'un message repasse par
    Amavis ;
  - **milter** et **serveur de politique** (cbpolicyd, 10031) injoignables ;
  - **garde master.cf** : état du script de garde quand il est installé (lignes amavis,
    `dpkg-divert` en place, dernière réparation automatique, nouveau `master.cf` livré par une
    mise à jour à comparer) ;
  - ports surveillés par défaut : 587, 465 et 10025 en plus (ajoutés une fois aux réglages
    déjà enregistrés) ;
  - alerte e-mail / Telegram avec un libellé clair (« circuit antivirus de Postfix (envoi
    bloqué : vérifier master.cf) ») et bandeau dédié dans la page Supervision.

### Added
- Fiche d'un compte → **Gestion de la boîte** (super-administrateurs) :
  - **Débloquer le compte** quand il est verrouillé (y compris « lockout » après trop de mots de
    passe erronés : le compteur d'échecs est remis à zéro) ;
  - **Archiver la boîte**, éventuellement seulement les messages de plus de N jours, et
    **supprimer les messages de la boîte après archivage** (seulement une fois archivés, relus
    et vérifiés ; confirmation en retapant l'adresse). Aussi dans Archives → Conservation légale ;
  - **Supprimer la boîte** de Carbonio : refusé sans sauvegarde existante ou si un job de la
    boîte est en cours, confirmation en retapant l'adresse, motif tracé dans l'audit ; le compte
    reste restaurable depuis ses sauvegardes. Migration 0021.

### Added
- Sauvegardes programmées : planification **par jour de la semaine** (mode par défaut) —
  pour chaque jour, complète, incrémentale ou aucune, à une heure choisie (par ex. complète
  le vendredi, incrémentale les autres jours). Affichée « complète : vendredi · incrémentale :
  lundi, mardi… — 02:00 ».

### Added
- Alerte **« Adresse IP bloquée par Carbonio »** (e-mail et Telegram, activée par défaut) à
  chaque nouveau blocage après des connexions échouées, avec les comptes visés ; bandeau sur le
  tableau de bord tant qu'une adresse est bloquée.
- Sauvegardes programmées : boutons d'action en icônes (historique, exécuter, modifier,
  suspendre / réactiver, supprimer), libellé au survol.

### Added
- IP bloquées : bouton **Débloquer** (l'agent ajoute l'adresse aux adresses de confiance de
  Carbonio, `zimbraHttpThrottleSafeIPs` : elle n'est plus jamais bloquée), « Retirer la
  confiance », liste des adresses de confiance avec ajout d'une adresse ou d'un réseau, règle
  de blocage de Carbonio (N échecs → blocage X minutes) et heure approximative de levée du
  blocage. Filtre « Seulement les IP bloquées ». Migration 0019.
- L'agent indique s'il peut lire `mailbox.log` : message précis (agent trop ancien, droit
  manquant, fichier absent) au lieu de « Aucune donnée reçue ». Quand rien n'est bloqué : « Aucune
  adresse IP bloquée sur la période ».

### Added
- **Tableau de bord personnalisable** (bouton « Personnaliser ») : ajouter, retirer, déplacer
  les widgets, choisir leur largeur (pleine ou demi), leur titre et les données affichées
  (chiffres clés au choix, nombre de lignes, filtres d'état et de type des jobs, période…).
  Widgets : chiffres clés, stockage, sauvegarde manuelle, derniers jobs, sauvegardes
  programmées, IP bloquées, origine du spam, principaux expéditeurs. Disposition propre à
  chaque utilisateur, retour à la disposition par défaut en un clic. Migration 0018.
- **IP bloquées par Carbonio** après des connexions échouées : l'agent lit `mailbox.log`
  (« Access to IP … suspended, for repeated failed login », « authentication failed for … »
  avec l'IP d'origine `oip`) et les échecs SASL du journal MTA. Trafic mail → « Connexions
  échouées et IP bloquées » : IP, nom DNS inverse, état (bloquée, nombre de blocages), échecs
  webmail/IMAP et SMTP, comptes visés. Voir `docs/security-logins.md`.
- **Origine du spam** : adresses IP des serveurs envoyeurs regroupées par le domaine de leur
  nom DNS inverse, avec les domaines d'expéditeur (Trafic mail et widget).

### Added
- Sauvegardes programmées : une même politique peut combiner une sauvegarde incrémentale (par
  ex. chaque nuit) et une **complète** (chaque semaine, chaque mois ou cron) ; quand les deux
  tombent au même moment, seule la complète est lancée. Migration 0017.
- Pour chaque politique : volume protégé (dernières sauvegardes des comptes couverts), données
  écrites, nombre de comptes, résultat de la dernière exécution, et **historique des exécutions**
  (date, planifiée ou manuelle, type, comptes réussis / en échec, durée, volumes lus et écrits).
- Comptes : **regrouper par** un champ comme dans Odoo (domaine, état, classe de service,
  administrateur, politique, état et type de la dernière sauvegarde, dates par mois, société,
  service, fonction, ville…), avec effectif et volumes par groupe, ouverture d'un groupe et
  « voir tous les comptes du groupe ».
- **Favoris** : enregistrer la recherche actuelle (filtres, regroupement, tri) sous un nom,
  personnelle ou partagée avec les autres utilisateurs.

### Added
- Journaux dans l'interface (menu Configuration → Journaux, super-administrateurs) : API et
  planificateur CarboRewind, agent, MTA Carbonio et mailbox.log lus par l'agent ; nombre de lignes,
  niveau, filtre texte, actualisation automatique, téléchargement ; chaque lecture est auditée.
  Voir `docs/logs.md`.
- Débit des sauvegardes (Mo/s et volume lu) dans les listes de jobs.
- Jobs : filtres par type et par compte, tri par colonne, pagination (25 à 200 par page).
- Archives : vue « Par boîte » (messages, volume, période, conservation légale) et restauration
  complète d'une boîte archivée en un clic (dans la boîte d'origine ou une autre, par lots de 5000).

### Fixed
- IP bloquées : « Dernier échec » affichait une heure future (fin de l'heure en cours) ;
  l'agent envoie maintenant l'heure exacte du dernier échec (migration 0020). Bouton « Toujours
  autoriser » / « Débloquer » pour chaque adresse, y compris dans le widget. Reconnaissance des
  lignes de blocage plus tolérante (variantes du message de Carbonio).
- Page Sauvegardes en erreur (HTTP 500) dès qu'une exécution lisait plus de 2 Go : les
  volumes sont additionnés en entiers 64 bits. Une erreur sans détail affiche désormais son
  code HTTP au lieu d'un message vide.
- Widget « IP bloquées » : affiche par défaut toutes les adresses en échec, et signale les
  échecs sans blocage quand il est limité aux IP bloquées.
- Une boîte ne peut plus être sauvegardée deux fois en même temps : une nouvelle demande est
  refusée tant qu'une sauvegarde de la boîte est en attente ou en cours (index unique en base,
  migration 0016 qui annule les doublons déjà en file).
- Sauvegarde des grosses boîtes (plus d'environ 11 000 messages) en échec « HTTP 500 » à la fin :
  l'enregistrement du catalogue est désormais fait par lots (limite de 65 535 paramètres de
  PostgreSQL). Les caractères NUL présents dans certains sujets sont retirés.

### Changed
- Le menu « Politiques » s'appelle désormais « Sauvegardes ».

### Added (suite)
- Alertes Telegram (bot gratuit, groupes détectés automatiquement, choix des alertes, test),
  indépendantes de la messagerie. Migration 0015.
- Test de restauration automatique : messages tirés au hasard réellement restaurés dans une boîte
  de test, dossier nettoyé ensuite, alerte en cas d'échec, historique dans la Supervision.
- Serveur SMTP de secours pour les notifications (bascule automatique, test dédié).
- Surveillance des listes noires (DNSBL) des adresses publiques du serveur de messagerie, avec
  alerte à l'inscription et au retrait, tableau dans la Supervision, bandeau sur le tableau de
  bord et métrique Prometheus.
- Paramètres → Agent : boîtes sauvegardées en parallèle, débit, pause selon la charge, garde-fou
  disque, surveillance des services et du journal MTA, appliqués par l'agent sans redémarrage.
  Voir `docs/agent-settings.md`.
- Sauvegardes plus rapides : jobs en parallèle, métadonnées lues par lots de 200, synchronisation
  des répertoires du NAS une fois par point de reprise.
- Conservation légale d'une boîte entière depuis l'écran Archives (tous les dossiers, rien retiré
  de la boîte, jamais supprimée par la durée de conservation jusqu'à sa levée). Migration 0014.
- Interface : menu du compte en haut à droite (rôle, langue, thème Clair / Sombre / Auto, mot de
  passe et double authentification, Paramètres, déconnexion) ; thème clair ; tous les réglages
  regroupés dans Paramètres en onglets (Notifications, Stockage, Supervision, Limites d'envoi,
  Sécurité) ; autocomplétion de la boîte pour la conservation légale ; police plus grande ; plus de
  débordement horizontal des formulaires et tableaux.
- Archivage des e-mails : politiques (domaines, comptes, âge, dossiers exclus, drapeaux, non lus,
  administrateurs), modes simulation / copie seule / archivage complet avec **simulation
  obligatoire** avant toute suppression ; l'agent relit chaque message archivé, l'indexe avant de
  le supprimer et vérifie la copie 2 ; écran **Archives** (recherche, lecture en texte seul,
  téléchargement .eml, restauration), conservation et purge, compte rendu par e-mail. Migration
  0013. Voir `docs/archives.md`.
- Surveillance des services Carbonio (amavis, antispam, mta, mailbox, opendkim…) et des ports
  essentiels chaque minute, avec alerte e-mail quand un service tombe et quand il revient ;
  alerte sur la taille de la file d'attente mail ; bandeau sur le tableau de bord, bloc dans la
  Supervision, métriques Prometheus.
- Tableau de bord : stockage global des e-mails (volume des boîtes, quotas attribués), jauges
  d'occupation du disque du serveur Carbonio et du NAS de sauvegarde (copie 1 et 2) avec la part des
  e-mails sur chacun ; alerte quand une boîte atteint un seuil réglable (% du quota ou taille en Go),
  événement de notification `mailbox_quota`, métrique `carborewind_mailboxes_used_bytes`.
- Logo (favicon, menu, page de connexion, README).
- Double authentification TOTP : enrôlement par QR code, codes de secours, connexion en deux étapes,
  politique « obligatoire pour les administrateurs / pour tous » ; page **Mon compte** (mot de passe,
  2FA). Migration 0012.
- Gestion des comptes d'accès dans l'interface : création (local/LDAP), rôles par domaine,
  réinitialisation du mot de passe et de la 2FA, déblocage, désactivation, suppression.
- Supervision : évolution du stockage (copie 1 et 2) et prévision de saturation, comptes à risque,
  retard de la copie 2, vérification d'intégrité planifiée (job `verify`, échantillon ou complète,
  copie 1 et 2), agents ; alertes e-mail associées ; métriques Prometheus métier sur `/metrics`
  (jeton `CARBOREWIND_METRICS_TOKEN`), règles d'alerte et tableau de bord Grafana dans
  `deploy/monitoring/`. Migration 0011. Voir `docs/monitoring.md`.
- Garde-fous : arrêt des sauvegardes avant de remplir le disque (local : max(20 Gio, 15 %) ; partage :
  2 Gio), copie 2 qui ne remplit pas son partage ; verrouillages automatiques jamais sur un compte
  administrateur ni sur le compte technique de CarboRewind, plafonnés par heure ; mesure de la taille
  des boîtes limitée à 200 appels par inventaire.
- Trafic mail : messages et destinataires envoyés par boîte (par heure et par jour), spams reçus,
  expéditeurs de spams (avec IP), spams émis par une boîte locale, lus dans le journal du MTA par
  l'agent ; limites d'envoi avec alerte e-mail ou verrouillage automatique de la boîte, exemptions,
  verrouillage/déverrouillage manuel. Écran **Trafic mail**, migration 0010. Voir `docs/mail-traffic.md`.
- Stockage depuis l'interface (Paramètres) : copie 1 sur disque local ou NAS (SMB/CIFS), copie 2 sur
  un deuxième NAS (réplique du dépôt, job `replicate`, mise à jour automatique et à la demande), état
  et erreurs d'application affichés ; service root `carborewind-storage.path` dans le paquet de l'agent.
  Migrations 0008.
- Sauvegarde manuelle : « Sauvegarde manuelle » au tableau de bord (tous les comptes ou un domaine,
  incrémentale ou complète) et « Exécuter maintenant » sur une politique.
- Profil des comptes (fonction, société, service, téléphones, adresse, description, notes, matricule) :
  colonnes, recherche, filtres et tri. Migration 0009.
- Menu de navigation à gauche ; les pages occupent toute la largeur.

### Fixed
- Quota et espace utilisé : quota hérité de la classe de service ou limite effective de Carbonio,
  espace mesuré boîte par boîte (`GetMailboxRequest`) quand `GetQuotaUsage` ne liste pas un compte,
  au lieu d'afficher 0. Diagnostic : `carborewind-agent carbonio quota <adresse>`.
- Migrations IMAP vers Carbonio : serveurs sources (TLS vérifié, mot de passe par boîte ou compte
  maître), lots avec options (dossier racine, exclusions, dates), import Excel/CSV ou saisie manuelle,
  association automatique (même adresse, alias, même nom avant le @ dans le domaine choisi), test de
  connexion, copie incrémentale reprenable sans doublon (UIDVALIDITY/UID, Message-ID), arrêt, oubli des
  mots de passe, notification de fin de lot. Écran **Migrations**, permission `migrations:manage`,
  migration 0007. Voir `docs/migrations.md`.
- Liste des comptes : détails Carbonio (nom, prénom, alias, classe de service, quota, espace utilisé, admin,
  dernière connexion, création) et de sauvegarde ; choix des colonnes ; filtres à la Odoo (prédéfinis et
  personnalisés sur tous les champs) ; tri ; sélection multiple → sauvegarde groupée ou politique sur la
  sélection (`target_type = accounts`).
- Notifications SMTP : paramètres chiffrés, e-mail de test, file d'envoi avec reprises, alertes (échec,
  sauvegarde partielle, restauration incomplète, agent silencieux, résumé quotidien).
- Stockage du dépôt sur partage SMB/CIFS : `carborewind-agent storage smb|local|status`, montage systemd,
  migration du dépôt existant, espace libre au tableau de bord. Migrations 0005 et 0006.
- Planification : politiques de sauvegarde (cron + fuseau, portée globale / domaine / compte), service
  `scheduler`, rétention grand-père/père/fils, purge du dépôt par l'agent, écran **Politiques**, alertes du
  tableau de bord (comptes non protégés depuis 24 h, aucune politique). Migration 0004.
- Restauration point-in-time (agent, API, interface) : compte entier, dossiers ou éléments ; nouveau
  dossier daté ou dossiers d'origine sans doublon ; même compte ou autre compte ; simulation (dry-run) ;
  reprise sur incident ; catalogue d'un snapshot consultable (arborescence, recherche) ; audit complet.
- Interface web (React Router) : connexion locale/LDAP avec CSRF, tableau de bord, comptes par domaine
  (recherche, pagination, dernière sauvegarde), « Sauvegarder maintenant » incrémentale/complète selon le
  rôle, suivi des jobs (filtre, rafraîchissement 5 s), fiche compte avec historique des snapshots ; FR/EN,
  thème clair/sombre.
- CLI `carborewind-api set-password` (réinitialise, déverrouille, ferme les sessions, audité) ;
  `create-user` sur un nom existant affiche un message clair au lieu d'une trace.
- API : `GET /api/dashboard`, `GET /api/accounts/{id}`, `GET /api/accounts/{id}/snapshots`, `GET /api/jobs` ;
  dernière sauvegarde dans la liste des comptes.
- Initialisation du dépôt : licence AGPL-3.0, README FR/EN, guides de contribution et de sécurité.
- Monorepo : squelettes `backend` (FastAPI, en-têtes de sécurité, journaux JSON, `/metrics`),
  `agent` (configuration, `check-config`), `frontend` (React + TypeScript, i18n FR/EN).
- CI GitHub Actions : lint, typage, tests (couverture ≥ 80 %), build Docker, gitleaks,
  dependency review, CodeQL ; release sur tag avec publication ghcr.io ; Dependabot.
- Templates d'issues et de PR, script `scripts/github-bootstrap.sh` (labels, jalons, protections).
- Documentation d'architecture et feuille de route.
- Modèle de données PostgreSQL (SQLAlchemy 2, migrations Alembic) : identités et RBAC,
  inventaire Carbonio, agents, politiques, jobs (bail, checkpoint, idempotence), snapshots,
  catalogue temporel (`item_versions` / `folder_versions`), blobs, audit append-only.
- `/readyz` vérifie PostgreSQL et Redis (503 sans divulgation des erreurs).
- `docs/data-model.md` (diagramme ER) et `docs/schema.sql` généré et vérifié en test.
- Authentification : comptes locaux (Argon2id) et LDAP Carbonio (TLS obligatoire, filtre échappé,
  provisionnement sans rôle), sessions serveur (`__Host-` cookies, inactivité 30 min, absolue 12 h),
  CSRF double submit, limitation par IP, verrouillage exponentiel, réponses génériques.
- Journal d'audit chaîné (SHA-256) alimenté par les connexions / déconnexions.
- CLI `carborewind-api create-user` pour créer le premier super-admin.
- RBAC : matrice permissions × rôles (`super_admin`, `domain_admin`, `restore_operator`,
  `viewer`) avec portée par domaine, refus audités (`authz.denied`).
- API d'administration des utilisateurs et des rôles (garde-fou du dernier super-admin,
  révocation des sessions au retrait de rôle) et inventaire filtré par domaine.
- `docs/openapi.json` et `docs/rbac.md` générés depuis le code et vérifiés en test.
- Audit : consultation filtrée et limitée par domaine, export CSV en flux (protégé contre
  l'injection de formules), vérification de la chaîne (`/api/audit/verify`, CLI
  `audit-verify`), tête de chaîne à ancrer hors base (`/api/audit/head`).
- `deploy/sql/grants.sql` : rôle applicatif sans DDL et en ajout seul sur l'audit.
- Agent : dépôt de sauvegarde chiffré (AES-256-GCM, KEK → clé maître → sous-clés HKDF),
  compressé (zstd), dédupliqué (nom HMAC), écritures atomiques et idempotentes, AAD
  anti-substitution, verrous, vérification complète ou échantillonnée, rotation de la KEK ;
  commandes `carborewind-agent repo keygen|init|verify|rotate-key`.
- Agent : client Carbonio CE (SOAP JSON admin et mail, REST) — authentification admin,
  délégation par compte, inventaire paginé, `SyncRequest` incrémental avec `MUST_RESYNC`,
  lecture brute et métadonnées, primitives de restauration ; reprise sur erreurs transitoires ;
  TLS toujours vérifié ; simulateur Carbonio pour les tests ; commande en lecture seule
  `carborewind-agent carbonio probe` pour vérifier les hypothèses d'API sur un vrai serveur.
- Agent : moteur de sauvegarde à chaud par compte — complète ou incrémentale (`SyncRequest`),
  manifests complets (point-in-time), bascule automatique sur `MUST_RESYNC`, checkpoints et
  reprise sans relecture, snapshot partiel conservant la version précédente en cas d'erreur,
  extraction des métadonnées de recherche, limitation de débit et pause sur charge système.
- Protocole agent ↔ API : CA interne (`carborewind-api pki-init`), enrôlement par jeton à
  usage unique et CSR, authentification mTLS via le reverse proxy (en-têtes acceptés du seul
  proxy), révocation, inventaire, jobs avec bail / heartbeat / checkpoint / reprise /
  idempotence, ingestion transactionnelle du catalogue ; `POST /api/backups`,
  `GET /api/jobs/{id}` ; agent : `enroll` et service `run`.
- Test de bout en bout (agent + API + PostgreSQL + dépôt chiffré) exécuté en CI.
- Installables Linux : paquet `carborewind-agent_<version>_amd64.deb` (Python embarqué,
  service systemd durci, utilisateur dédié) et archive `carborewind-server-<version>.tar.gz`
  (Docker Compose de production, nginx TLS + mTLS, `install-server.sh` idempotent),
  construits et attachés aux releases par la CI ; procédure `docs/install.md`.
- CLI serveur `agent-create` et `backup` ; reconnaissance du reverse proxy par secret partagé.

### Fixed
- nginx : la règle générique `/api` masquait `/api/agent/` (priorité des `location` regex) et
  aurait bloqué tous les agents ; corrigé avec `^~`.
- Agent : le certificat client n'était pas présenté par httpx lorsqu'une CA serveur était
  fournie ; contexte TLS désormais construit explicitement.
- Paquet agent : `/etc/carborewind` non inscriptible par l'utilisateur de service.
