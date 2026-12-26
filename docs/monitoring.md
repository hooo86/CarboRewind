# Supervision

Menu **Supervision** (super-administrateurs) et métriques Prometheus.

## Tableau de bord

La page d'accueil est découpée en **onglets** (l'onglet ouvert figure dans l'adresse, par
exemple `/?tab=analytics`) :

| Onglet | Contenu par défaut |
|---|---|
| **Vue d'ensemble** | chiffres clés (4 grandes tuiles : comptes, sauvegardés < 24 h, échecs < 24 h, volume stocké ; puis les autres chiffres), sauvegarde manuelle, **serveur de secours** (retard, boîtes répliquées et en échec ; toujours affiché quand il y en a un), capacité des disques (lien « Détails » vers Stockage) |
| **Sauvegardes & Jobs** | derniers jobs ; pastille rouge = échecs des dernières 24 h qui restent à traiter |
| **Stockage** | stockage des e-mails, disques des serveurs, NAS, copie 2 ; pastille = alertes disque |
| **Sécurité & Système** | IP bloquées (cases Adresses / Échecs / Bloquées), origine du spam, certificats HTTPS (CarboRewind sous son nom public et Carbonio sur chaque agent ; bouton « Renouveler maintenant »), versions ; pastille rouge = nombre d'alertes (IP en liste noire, IP bloquées) ; orange = nombre d'administrateurs sans double authentification ; sinon « OK » |
| **Services & file d'attente** (super-administrateurs) | une carte par serveur Carbonio : l'heure du relevé, la file d'attente (total et détail hold/active/deferred…), « N / M actifs », puis les services en liste sur deux colonnes (port, état). En pied de carte, le certificat TLS de Carbonio avec « Tester le renouvellement (à blanc) » et « Renouveler maintenant ». Sous les cartes, les messages bloqués de la file avec leurs actions. Pastille : nombre de services arrêtés, sinon taille de la file, sinon « OK » |
| **Mise à jour Carbonio** | paquets Carbonio CE à mettre à jour sur chaque serveur (détail ouvert), écart de version entre le principal et le secours, liens « Procédure » et « Lancer la mise à jour » ; sinon « Carbonio CE est à jour » avec la version de chaque serveur. Pastille orange = nombre de paquets en attente, chacun compté une fois même s'il attend sur les deux serveurs (« ≠ » si les versions diffèrent) |
| **Analytique** | tendances sur 7, 30 ou 90 jours, filtrables par direction : taux de réussite (et écart avec la période précédente), débit moyen, durée moyenne d'une sauvegarde, croissance du dépôt, courbe du volume sauvegardé, réussies / partielles / échecs, et tableau par direction (comptes, volume des boîtes, volume stocké, réussite, dernière sauvegarde) |

« Personnaliser » montre tous les widgets ; le champ **Onglet** de chacun le range dans
l'onglet voulu. Les bannières d'alerte restent au-dessus des onglets. La mise à jour
Carbonio CE n'est plus une bannière : elle a son onglet.

**Échecs < 24 h** : un échec de sauvegarde ou de rejeu sur le secours n'est plus compté dès que la
même boîte a réussi depuis (« N échecs déjà rattrapés »). Les autres échecs
(restauration, migration…) restent comptés 24 heures. La tuile ouvre exactement la liste qu'elle
compte ; dans **Jobs**, *Période* et *Masquer les échecs rattrapés* donnent le même filtre
(`GET /api/jobs?status=failed&hours=24&unresolved=true`). La Supervision compte de la même façon ;
la métrique Prometheus `carborewind_jobs_failed_24h` compte toujours tous les échecs.

**Volume stocké** : c'est la somme de ce qu'ont écrit les sauvegardes listées, après compression et
déduplication. Il peut dépasser l'espace occupé sur le NAS, affiché à côté : les données purgées
depuis restent dans la somme, pas les [sauvegardes perdues](#sauvegardes-perdues). L'espace du NAS est mesuré sur
tout le partage, autres fichiers compris.

**Erreurs** : les listes affichent une phrase en clair. *Détail technique* ouvre le message d'origine,
à joindre à une demande d'aide.

**Serveur de secours** : un bandeau rouge s'affiche quand des boîtes sont en échec, quand le retard
dépasse 24 heures, quand l'agent ne donne plus signe de vie depuis 15 minutes ou quand la
réplication est arrêtée ; il est orange quand le retard dépasse une heure et le double du retard
souhaité.

L'analytique vient de `GET /api/dashboard/analytics?days=7|30|90&org_unit_id=…` (limité aux
domaines de l'utilisateur). Une direction regroupe la DG ou la DR et toutes les structures en
dessous ; les comptes sans structure forment la ligne « Sans structure ».

**Barre du haut** (super-administrateurs) : pastille « Signal agent » (dernier contact d'un
agent, rouge au-delà de 10 minutes) et cloche du **centre de notifications**. Le centre liste les
100 derniers messages envoyés par e-mail ou Telegram (`GET /api/notifications/feed`). Les arrêts et
retours de services à moins de 15 minutes d'écart forment une seule entrée, comme les rappels
répétés d'une même alerte. Un
message envoyé sur les deux canaux n'apparaît qu'une fois. Les filtres sont Toutes, Alertes,
Jobs et Système. **Un clic sur un message ouvre la page concernée** (jobs en échec,
Supervision, Mise à jour Carbonio, IP bloquées, Trafic mail, Archives, Migrations, onglet
Sécurité pour le certificat HTTPS…) et le marque comme lu. Les non lus sont comptés dans ce
navigateur ; « Tout lire » les remet à zéro. Sans canal de notification configuré, rien n'est enregistré et le centre reste vide.

## Ce qui est suivi

| Sujet | Détail | Alerte e-mail |
|---|---|---|
| **Stockage** (copie 1, copie 2, disque du serveur Carbonio) | espace utilisé sur 30 jours (une mesure par heure, envoyée par l'agent), consommation par jour, **prévision de saturation** (voir [ci-dessous](#prévision-de-saturation)) | « Stockage plein dans moins de 14 jours », une fois par jour |
| **Comptes à risque** | jamais sauvegardés ; sans sauvegarde réussie depuis N heures (24 par défaut) ; dernière sauvegarde en échec ; dernière sauvegarde partielle ; couverts par aucune politique active. Chaque chiffre ouvre la liste des comptes filtrée | (résumé quotidien existant) |
| **Retard de la copie 2** | dernière mise à jour réussie, retard quand des sauvegardes ou purges ont eu lieu depuis | « Copie 2 en retard » au-delà de N heures (24 par défaut), une fois par jour |
| **Intégrité** | job `verify` planifié (par défaut le dimanche à 3 h 30) qui déchiffre et authentifie un échantillon des fichiers (10 % par défaut, un échantillon différent à chaque fois) de la copie 1 puis de la copie 2 ; vérification complète à la demande. Pour la copie 1, le fichier de chaque sauvegarde est aussi recherché, quel que soit l'échantillon ([sauvegardes perdues](#sauvegardes-perdues)) | « Corruption détectée », « Sauvegardes disparues du dépôt » |
| **Boîtes presque pleines** | boîtes dont l'espace utilisé atteint le seuil (90 % du quota par défaut) ou dépasse une taille fixe en Go (0 = désactivé) ; liste dans « Comptes à risque » et nombre sur le tableau de bord | « Boîtes mail proches du quota », résumé une fois par jour |
| **Stockage des e-mails** (tableau de bord) | volume total des boîtes, quotas attribués, occupation du disque du serveur Carbonio (`/opt/zextras`, mesuré par l'agent) et du NAS de sauvegarde (copie 1 et 2), part des e-mails sur chacun | — |
| **Agents** | version, dernier contact, expiration du certificat, dernières statistiques mail | « Agent silencieux » (existant) |

Réglages : **Supervision → Réglages de la supervision** (seuils, seuil des boîtes presque pleines, planification cron, part des fichiers
vérifiés, fuseau). Une vérification complète relit tout le dépôt : à réserver à une plage creuse.


## Sauvegardes perdues

Un fichier peut disparaître du dépôt sans que CarboRewind l'ait supprimé : règle de nettoyage du NAS, dépôt
recréé, effacement à la main. À chaque vérification de la copie 1, l'agent cherche le fichier de toutes les
sauvegardes listées. Celles qui n'en ont plus :

- passent au statut **perdu** et ne sont plus proposées à la restauration ;
- ne comptent plus dans les sauvegardes gardées, les volumes et les comptes protégés. Un compte qui n'en a pas
  d'autre apparaît dans « Comptes à risque » ;
- restent dans la liste du compte le temps que la rétention les aurait gardées ;
- sont annoncées par la notification « Sauvegardes disparues du dépôt » : nombre, dates, comptes sans autre
  sauvegarde.

Si la dernière sauvegarde d'un compte est perdue, la suivante est complète.

Rien n'est effacé : si les fichiers reviennent (instantané du NAS remis en place), la vérification suivante rend
leur statut aux sauvegardes. Un partage injoignable ou illisible fait échouer la vérification et ne marque rien.

Seul le fichier qui décrit chaque sauvegarde est cherché, pas chacun des messages qu'il cite.

## Prévision de saturation

Une réplication vers la VM de secours, une migration IMAP ou une première sauvegarde complète remplissent le disque en quelques heures. Ce n'est pas la consommation normale : la prévision ne doit pas en conclure que le disque sera plein dans deux jours.

La consommation est donc calculée sur **le courrier reçu et envoyé par les boîtes sur 30 jours** :

- l'agent lit le journal du MTA (`/var/log/carbonio.log`) ;
- un message **reçu** compte quand il est déposé dans une boîte locale (ligne `postfix/lmtp … status=sent`). Sa taille vient de la ligne `qmgr` du même message. Un message adressé à trois boîtes compte trois fois ;
- un message **envoyé** compte une fois, pour la copie dans « Envoyés » ;
- consommation par jour = (octets reçus + octets envoyés) ÷ nombre de jours mesurés (30 au plus) ;
- jours avant saturation = espace libre ÷ consommation par jour.

Le chiffre est volontairement prudent : la compression et la déduplication du dépôt, ou les suppressions faites par les utilisateurs, ne sont pas retirées.

La carte Stockage du tableau de bord rappelle la base du calcul : nombre de boîtes, de messages et volume sur la période, et l'estimation par mois. Chaque disque affiche aussi sa croissance réelle (« disque : +… par jour, copies comprises »), pour information.

Il faut au moins une journée de mesures. Avant, ou si l'agent est d'une version qui ne mesure pas les tailles, la prévision prend la **croissance médiane du disque par jour**. La médiane écarte les quelques jours de copie massive.

L'alerte « Stockage plein » indique l'espace libre, la consommation estimée et sa base.

## Services Carbonio et file d'attente

Un fil de l'agent relève chaque minute, sur le serveur Carbonio :

* l'état de chaque service tel que `zmcontrol status` l'affiche (amavis, antispam, antivirus,
  mta, mailbox, opendkim, cbpolicyd…), par l'API d'administration (`GetServiceStatusRequest`,
  aucun accès shell). Un relevé de plus de 15 minutes est ignoré (état « inconnu ») : le service
  `stats` qui l'enregistre peut lui-même être arrêté ;
* les ports locaux essentiels : MTA 25, Amavis 10024, LMTP 7025, LDAP 389 (réglable :
  `CARBOREWIND_AGENT_SERVICE_PORTS='{"mta":25,"amavis":10024}'`, `CARBOREWIND_AGENT_SERVICE_MONITOR=false`
  pour désactiver). Ces sondes fonctionnent même si l'API d'administration ne répond plus ;
* la taille des files d'attente du MTA (deferred, active, incoming, hold).

Alertes (Paramètres → Notifications) :

| Événement | Quand |
|---|---|
| `service_down` | un service est arrêté sur **2 relevés consécutifs** (réglable) : un redémarrage de quelques secondes n'alerte pas ; une seule alerte par panne |
| `service_up` | le service fonctionne à nouveau |
| `mail_queue` | la file d'attente dépasse le seuil (200 messages par défaut, 0 = désactivé), au plus toutes les 3 heures |

La page **Supervision** affiche les services (arrêtés en premier) et la file d'attente ; le tableau
de bord affiche un bandeau rouge tant qu'un service est arrêté. Métriques Prometheus :
`carborewind_carbonio_service_up{agent,service}` et `carborewind_mail_queue_messages{agent}`.

**Supprimer des messages de la file.** La suppression passe directement par Postfix :
`postsuper -d - <file>`, exécuté en root par `carborewind-ops.service`. Elle ne passe plus par
l'API de Carbonio (`MailQueueActionRequest`), qui pouvait répondre sans rien supprimer.

- Les identifiants sont vérifiés (lettres et chiffres) et transmis sur l'entrée standard,
  jamais sur une ligne de commande.
- Le résultat affiché donne le nombre réellement supprimé. « Aucun message supprimé » signifie
  qu'ils avaient déjà été livrés ou supprimés.
- Avec un agent plus ancien, sans `carborewind-ops.path`, l'agent repasse par Carbonio.

**Messages bloqués plus de 24 heures.** Le tableau de bord affiche un bandeau orange
quand des messages attendent depuis plus de 24 heures dans la file différée (deferred) ou
retenue (hold). Le bandeau donne leur nombre et la date du plus ancien, avec un lien vers
Supervision → File d'attente.

- L'âge vient de l'heure d'arrivée de chaque message, telle que l'agent la relève chaque
  minute.
- L'agent liste au plus 50 messages par file : au-delà, le bandeau indique « au moins N
  messages ».
- Le bandeau disparaît dès que ces messages sont livrés, supprimés ou renvoyés.
- Postfix renvoie à l'expéditeur un message encore bloqué au bout de 5 jours.

Quand Amavis est arrêté, Postfix ne peut plus lui confier les messages : **envoi et réception
s'arrêtent**, les messages attendent dans la file (rien n'est perdu). Correction :

```bash
sudo su - zextras -c "zmcontrol start"
sudo su - zextras -c "postqueue -f"
```

## Redémarrage automatique de Carbonio et test d'envoi

**Paramètres → Agent → Redémarrage automatique de Carbonio et test d'envoi** (désactivé par
défaut) :

* quand le MTA (25), le LMTP (7025), l'annuaire (389) ou le serveur de boîtes restent arrêtés
  pendant **N minutes** (5 par défaut, de 1 à 240), l'agent demande `zmcontrol start` ;
* l'agent n'a pas les droits root : il écrit `/var/lib/carborewind/control/request.json`, et
  l'unité `carborewind-control.path` lance `carborewind-agent control apply` en root. Cette
  commande revalide la demande (seule l'action « start » est acceptée), puis exécute la commande
  fixe `su - zextras -c "zmcontrol start"`. Le résultat (code, fin de la sortie) revient dans
  `status.json` ;
* **jamais pendant une installation de paquets** (apt / dpkg en cours : une mise à jour arrête
  Carbonio volontairement), jamais quand il est **suspendu** depuis la Supervision
  (« Suspendre 2 h » avant une intervention planifiée), au plus une fois toutes les 15 minutes
  et 3 fois en 6 heures. Au-delà, une intervention est nécessaire ;
* dès que les services répondent, un **message de test** part vers l'adresse interne et
  l'adresse externe choisies. Il est remis au Postfix local (127.0.0.1:25, expéditeur : le
  compte Carbonio de l'agent). Son sort est lu dans le journal du MTA grâce à son
  Message-ID : **distribué** (relais LMTP 7025 pour l'interne, serveur distant pour
  l'externe), **différé** ou **refusé**, avec la raison. Sans nouvelles au bout de 10 minutes,
  le test est en échec ;
* **Tester l'envoi maintenant** (Supervision) lance le même test à la demande ;
* alertes : `carbonio_autostart` (démarrage lancé), `carbonio_autostart_failed`,
  `mail_test_failed`, et `mail_test_ok` quand l'envoi fonctionne après un redémarrage.

## Listes noires (DNSBL)

**Paramètres → Listes noires** : les adresses IP publiques du serveur de messagerie sont
vérifiées toutes les N minutes (60 par défaut, 15 au minimum) et à la demande, dans les listes
choisies (par défaut zen.spamhaus.org, bl.spamcop.net, b.barracudacentral.org,
psbl.surriel.com, bl.mailspike.net, dnsbl-1.uceprotect.net).
* Les listes fermées ne sont plus interrogées et sont retirées des réglages déjà enregistrés
  (remplacées par bl.mailspike.net) : ix.dnsbl.manitu.net (NiX Spam, fermée le 16 janvier
  2025), dnsbl.sorbs.net (SORBS, juin 2024), dnsbl.njabl.org. Une liste fermée peut se mettre à
  répondre « listée » pour toutes les adresses ; l'enregistrer est refusé.

* Requête DNS standard : adresse inversée + zone de la liste (IPv4 et IPv6). Réponse en
  `127.0.0.0/8` = listée ; nom inexistant = non listée.
* **Spamhaus refuse les résolveurs DNS publics** (8.8.8.8, 1.1.1.1…) : il répond
  `127.255.255.25x`, affiché comme « inconnu », jamais comme une inscription. Le serveur
  CarboRewind doit utiliser le DNS local ou celui du fournisseur d'accès.
* Une inscription envoie l'alerte `blacklisted` (une fois), un retrait `blacklist_cleared`. Une
  vérification en échec (DNS injoignable) ne change rien.
* La Supervision affiche le tableau adresse × liste ; le tableau de bord affiche un bandeau rouge
  tant qu'une adresse est listée ; Prometheus : `carborewind_blacklisted{ip,zone}`.

## Garde-fous

- **Espace disque** : l'agent refuse d'écrire une sauvegarde quand il ne resterait pas assez de place
  sur le système de fichiers du dépôt. Sur un disque local (partagé avec Carbonio) : max(20 Gio, 15 %
  du disque) doivent rester libres ; sur un partage réseau : 2 Gio. Le job échoue (sans nouvel essai)
  avec une alerte. Réglable dans `/etc/carborewind/agent.env` :
  `CARBOREWIND_AGENT_MIN_FREE_GB_LOCAL`, `CARBOREWIND_AGENT_MIN_FREE_PERCENT_LOCAL`,
  `CARBOREWIND_AGENT_MIN_FREE_GB_NETWORK`. La copie 2 s'arrête aussi avant de remplir son partage.
- **Verrouillages automatiques** (trafic mail) : jamais un compte administrateur, jamais le compte
  technique de CarboRewind, au plus 3 par heure (réglable) ; au-delà, alerte seulement.
- **Mesure de la taille des boîtes** : au plus 200 appels `GetMailboxRequest` par inventaire, à tour
  de rôle.

## Prometheus et Grafana

`https://<serveur CarboRewind>/metrics` exige l'en-tête `Authorization: Bearer <jeton>` ; le jeton est
`CARBOREWIND_METRICS_TOKEN` dans `/opt/carborewind/deploy/.env` (généré par `install-server.sh`).
Sans jeton configuré, `/metrics` n'est pas exposé à l'extérieur.

Fichiers prêts à l'emploi dans `deploy/monitoring/` :

- `prometheus-scrape.yml` : configuration de collecte ;
- `carborewind-alerts.yml` : règles d'alerte (comptes non protégés, jobs en échec, stockage plein
  bientôt ou sous 10 %, copie 2 en retard, corruption, intégrité non vérifiée depuis 8 jours, agent
  silencieux, certificat bientôt expiré, spam émis, alertes d'envoi ouvertes) ;
- `grafana-dashboard.json` : tableau de bord (Grafana → Dashboards → Import, choisir la source
  Prometheus).

Métriques principales (jauges, sans libellé par compte) :

| Métrique | Libellés |
|---|---|
| `carborewind_accounts` | `status` |
| `carborewind_accounts_at_risk` | `reason` = never, stale, failed, partial, no_policy |
| `carborewind_oldest_backup_age_seconds` | |
| `carborewind_jobs`, `carborewind_jobs_failed_24h` | `kind`, `status` |
| `carborewind_storage_total_bytes`, `_free_bytes`, `_days_until_full` | `agent`, `target` = primary, replica, server |
| `carborewind_replica_lag_seconds` | |
| `carborewind_integrity_last_check_timestamp_seconds`, `carborewind_integrity_corrupted_files` | `target` |
| `carborewind_agent_last_seen_seconds`, `carborewind_agent_certificate_expiry_seconds` | `agent` |
| `carborewind_mail_sent_current_hour`, `_spam_received_current_hour`, `_spam_sent_current_hour`, `carborewind_mail_alerts_open` | |

## Certificat TLS (date d'expiration, renouvellement Let's Encrypt)

**Contrôle** : toutes les heures, l'agent lit le certificat présenté sur HTTPS 443,
IMAPS 993, SMTP 25 et submission 587 (STARTTLS). Il se connecte en local, avec le nom
du serveur choisi dans Paramètres → Agent : « Nom du serveur », ou le nom de la machine
si le champ est vide. La Supervision affiche, port par port, les noms du certificat,
l'émetteur et la date d'expiration. Elle signale un certificat auto-signé ou qui ne
correspond pas au nom.

**Alerte** : sous le seuil (7 jours par défaut), une alerte `certificate_expiring` part
toutes les heures par e-mail et Telegram, jusqu'au renouvellement.
`certificate_expired` part quand le certificat est expiré.

**Renouvellement** : automatique (désactivé par défaut, déclenché à N jours de
l'expiration, 7 par défaut) ou avec le bouton « Renouveler maintenant » de la
Supervision. L'agent n'a pas les droits root : il écrit
`/var/lib/carborewind/cert/request.json`, et l'unité `carborewind-cert.path` lance en root
`carborewind-agent cert apply`, qui :

1. vérifie la demande (action `renew`, nom d'hôte valide ; aucun shell ne reçoit le nom) ;
2. lance `certbot renew --cert-name <nom> --non-interactive` : le certbot de Carbonio
   (`/opt/zextras/libexec/certbot`, en zextras) s'il existe, sinon celui du système ;
3. si certbot a produit un certificat plus récent que celui de Carbonio, copie la clé
   dans `/opt/zextras/ssl/carbonio/commercial/commercial.key`, puis lance
   `zmcertmgr deploycrt comm` avec la chaîne et la racine ISRG X1, et redémarre le proxy
   et le MTA ;
4. écrit le résultat dans `status.json`. Il part en alerte `certificate_renewed` ou
   `certificate_renew_failed`.

**Test à blanc** : le bouton « Tester le renouvellement (à blanc) » lance seulement
`certbot renew --cert-name <nom> --dry-run --non-interactive` (serveur de test de Let's
Encrypt) : rien n'est copié ni déployé, aucun service n'est redémarré et aucune
notification ne part. La Supervision affiche « le renouvellement fonctionnerait » ou
l'échec avec la sortie de certbot. Utile pour vérifier la validation (port 80, DNS)
avant l'échéance.

Une tentative automatique au plus toutes les 6 heures. Certbot ne renouvelle qu'à moins
de 30 jours de l'expiration et utilise la méthode de validation choisie à la création
du certificat. Le port 80 du serveur doit donc être joignable depuis Internet pour la
validation HTTP.

Vérifier sur le serveur Carbonio :

```bash
systemctl is-enabled carborewind-cert.path
```

```bash
sudo cat /var/lib/carborewind/cert/status.json
```

## Mots de passe des boîtes

L'inventaire relève, pour chaque boîte, la date du dernier changement de mot de passe
(`zimbraPasswordModifiedTime`, à défaut la date de création) et la durée maximale
(`zimbraPasswordMaxAge` du compte, sinon de sa classe de service ; 0 = n'expire jamais).
CarboRewind en déduit la date d'expiration, affichée sur la fiche du compte et dans la colonne
« Expiration du mot de passe » de la liste des comptes.

Les boîtes dont le mot de passe est expiré, ou expire dans les **N jours** (Supervision →
Réglages, 7 par défaut, 0 = désactivé), apparaissent dans les comptes à risque, en alerte sur le
tableau de bord (avec le lien vers la liste filtrée) et dans une notification quotidienne
(`password_expiring`).

**Réinitialisation** : fiche du compte → Mot de passe. Saisissez ou générez un mot de passe
(16 caractères aléatoires) ; cochez « L'utilisateur devra le changer à sa prochaine connexion »
pour qu'il en choisisse un lui-même (`zimbraPasswordMustChange`). L'agent l'applique dans la
minute avec `SetPasswordRequest`, et Carbonio vérifie sa politique de mots de passe (une erreur
`account.INVALID_PASSWORD` s'affiche dans le journal des actions). Le mot de passe est conservé
chiffré (`CARBOREWIND_SECRET_KEY`) uniquement jusqu'à ce que l'agent l'applique (une heure au
plus), puis effacé ; il n'apparaît dans aucun journal ni dans l'audit.

## Disque des serveurs Carbonio

L'agent envoie, avec son rapport de stockage, le remplissage du disque de Carbonio
(`/opt/zextras`) et la taille de son dossier de journaux (`/opt/zextras/log`, premier niveau,
avec le plus gros fichier). Deux seuils, dans **Supervision → Réglages** :

| Réglage | Défaut | Alerte |
|---|---|---|
| Alerte disque Carbonio à partir de (% utilisé) | 85 | `server_disk`, renvoyée en passant 90 % puis 95 % |
| Alerte journaux Carbonio au-delà de (GB) | 20 | `server_logs` |

0 désactive le seuil. Chaque alerte part au plus une fois par jour et par serveur (e-mail et
Telegram), et un bandeau rouge reste sur le tableau de bord tant que le seuil est dépassé.

**Que faire.** Un disque plein arrête Carbonio. Cherchez ce qui grossit :

```bash
sudo du -xh --max-depth=1 /opt/zextras | sort -h | tail
```

Si ce sont les journaux, un service répète presque toujours une erreur en boucle. Exemple
vécu : un clone démarré sans réseau, dont mailboxd ne joignait plus LDAP, a écrit 800 Go dans
`mailbox.log` en une journée. Regardez les dernières lignes du plus gros fichier :

```bash
sudo ls -lhS /opt/zextras/log | head
```

```bash
sudo tail -n 30 /opt/zextras/log/mailbox.log
```

Corrigez la cause, puis videz le journal en cours avec `truncate` (pas `rm` : tant que le
service le garde ouvert, l'espace d'un fichier supprimé n'est pas rendu). Les journaux déjà
tournés (`mailbox.log.2026-12-03`, `*.gz`) peuvent être supprimés.

```bash
sudo truncate -s 0 /opt/zextras/log/mailbox.log
```
