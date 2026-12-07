# Trafic mail : limites d'envoi, spams

Menu **Trafic mail** (super-administrateurs). L'agent lit le journal du MTA du serveur Carbonio
(`/var/log/carbonio.log`, à défaut `zimbra.log` ou `mail.log`) dans un fil d'exécution séparé des
sauvegardes, et envoie chaque minute des compteurs par heure (UTC) :

| Compteur | Source dans le journal |
|---|---|
| Messages et destinataires **envoyés** par boîte | `postfix/cleanup` (Message-ID) + `postfix/qmgr: from=<…>, nrcpt=N` ; un message compte une seule fois même réinjecté par l'antispam ; seuls les expéditeurs qui sont des comptes (ou alias) locaux sont comptés |
| **Spams reçus** par boîte | `amavis … Blocked/Passed SPAM|SPAMMY {…Inbound…}` |
| **Expéditeurs de spams** et leurs adresses IP | les mêmes lignes |
| **Spams émis** par une boîte locale | `amavis … ORIGINATING` / `…Outbound…` : signe typique d'un mot de passe volé |

Au premier démarrage, seule la fin du journal (20 Mo) est lue ; la rotation du journal est suivie.
L'agent lit le journal grâce au groupe `adm` (`SupplementaryGroups=adm` dans son service).

## Limites d'envoi

**Trafic mail → Limites d'envoi** : messages par heure, destinataires par heure, messages par jour,
destinataires par jour, spams émis par jour (0 = pas de limite). « Par heure » = heure en cours,
« par jour » = 24 dernières heures. Action au dépassement :

- **alerter** : alerte dans l'écran + e-mail « Limite d'envoi atteinte » (événement `mail_limit` des
  notifications) ;
- **alerter et verrouiller** : en plus, l'agent verrouille la boîte dans Carbonio dans la minute
  (`zimbraAccountStatus = locked` : plus de webmail, d'IMAP ni d'envoi authentifié).

Une alerte est créée une seule fois par boîte, mesure et période. Garde-fous : un compte
**administrateur** n'est jamais verrouillé automatiquement (alerte seulement), le compte technique
utilisé par l'agent jamais, et au plus 3 verrouillages automatiques par heure (réglable) ; au-delà,
alerte seulement, pour éviter une cascade en cas d'erreur. Les **boîtes exemptées** (listes
de diffusion, comptes applicatifs) ne sont jamais limitées. Une boîte peut aussi être verrouillée ou
déverrouillée à la main ; le déverrouillage n'est jamais automatique : changez d'abord le mot de
passe si la boîte a été piratée. Les messages déjà en file d'attente avant le verrouillage peuvent
encore partir (`postqueue -p` / `postsuper` sur le serveur Carbonio pour les retirer).

**Bloquer aussi l'adresse IP** (option, désactivée par défaut) : au dépassement, les adresses
publiques depuis lesquelles la boîte a envoyé en SMTP authentifié pendant la période (Outlook,
téléphone, robot qui a volé le mot de passe) sont ajoutées à **Blocages → Pare-feu** pour le nombre
de jours choisi (7 par défaut), avec le motif « Envoi massif : <boîte> (<mesure>) ». pfSense les
bloque au prochain téléchargement de la liste par pfBlockerNG (voir [security-logins.md](security-logins.md)).
Ne sont jamais bloquées : les adresses privées (réseau local, VPN) et celles couvertes par la
**liste blanche** du pare-feu. Ajoutez-y l'adresse publique de vos sites (sortie NAT) : sinon, une
boîte piratée qui envoie depuis le bureau ferait bloquer tout le site. Le webmail n'a pas
d'adresse IP à bloquer (le message part du serveur lui-même) ; seul le verrouillage l'arrête. Les
adresses bloquées s'affichent dans l'alerte et dans l'e-mail « Limite d'envoi atteinte ». Il faut
un agent à jour : les anciens n'envoient pas l'adresse des clients.

Les compteurs sont conservés 90 jours. Chaque verrouillage, déverrouillage et dépassement est tracé
dans le journal d'audit.

## Vérifier

```bash
sudo -u carborewind head -c 300 /var/log/carbonio.log   # l'agent peut-il lire le journal ?
sudo journalctl -u carborewind-agent | grep -i "mail statistics"
```

Si l'écran indique « Aucune statistique reçue », mettez à jour le paquet de l'agent (il ajoute le
groupe `adm`) et redémarrez-le. Si votre syslog écrit ailleurs, indiquez le chemin dans
`/etc/carborewind/agent.env` : `CARBOREWIND_AGENT_MAIL_LOGS=["/var/log/mail.log"]`.

## Expéditeurs bloqués

**Où bloquer.** Dans « Origine du spam », chaque réseau d'origine liste les adresses
d'expéditeur qui en sont venues. Chaque adresse a deux boutons : « Bloquer l'adresse » et
« Bloquer le domaine ». Le second n'est pas proposé pour les grands fournisseurs
(outlook.com, gmail.com…) : bloquer leur domaine bloquerait tous leurs utilisateurs. Le
panneau « Expéditeurs bloqués » permet aussi d'ajouter une adresse ou un domaine à la
main, et de les débloquer (onglet « Expéditeurs bloqués »).

**Comment c'est appliqué.** L'agent ajoute et retire les entrées dans l'attribut
`amavisBlacklistSender` de chaque domaine local de Carbonio. Une adresse s'écrit telle
quelle (`spammeur@exemple.com`) et un domaine avec un `@` devant (`@exemple.com`).
Amavis classe alors leurs messages comme spam : ils vont dans le dossier Indésirables, ou
en quarantaine selon les seuils, quel que soit leur contenu.

**Vérifier sur le serveur Carbonio.** Remplacez `lnhc.dz` par votre domaine :

```bash
sudo su - zextras -c "zmprov gd lnhc.dz amavisBlacklistSender"
```


## Expéditeurs de confiance

Menu **Blocages → Expéditeurs de confiance** : l'inverse des expéditeurs bloqués. Les messages de
ces adresses (`partenaire@exemple.com`) ou domaines (`exemple.com`) ne sont jamais classés comme
spam : l'agent les écrit dans l'attribut `amavisWhitelistSender` de chaque domaine local de
Carbonio (équivalent de `zmprov md <domaine> +amavisWhitelistSender @exemple.com`).

N'importe qui peut usurper une adresse d'expéditeur : réservez la liste à des partenaires connus,
de préférence qui signent leurs messages (DKIM). Vos propres domaines sont refusés, un grand
fournisseur (gmail.com…) demande une confirmation, et une entrée ne peut pas être à la fois
bloquée et de confiance.

Si un message déjà jugé propre par Amavis (`Passed CLEAN` dans le journal) arrive malgré tout
dans les indésirables, la liste n'y changera rien : la cause est ailleurs (en-tête `X-Spam-Flag`
ajouté par le serveur d'origine, filtre du client de messagerie comme Outlook).
