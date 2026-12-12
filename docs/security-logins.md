# Connexions échouées, IP bloquées et origine du spam

## Ce que l'agent lit

| Source | Ligne reconnue | Compté comme |
|---|---|---|
| `/opt/zextras/log/mailbox.log` | `authentication failed for [compte]` (IP = `oip=` du contexte, sinon `ip=`) | échec webmail / IMAP / POP3 / ActiveSync |
| `/opt/zextras/log/mailbox.log` | `Access to IP 203.0.113.9 suspended, for repeated failed login` | IP bloquée par Carbonio |
| journal MTA (`/var/log/carbonio.log`) | `warning: hôte[IP]: SASL LOGIN authentication failed` | échec d'envoi SMTP authentifié |

Les compteurs sont agrégés par heure et par IP, et envoyés au serveur chaque minute avec les
statistiques de trafic. Ils sont conservés 90 jours. Les adresses de boucle locale (le proxy)
sont ignorées.

Le blocage est fait par le filtre de connexions invalides de Carbonio (attributs
`zimbraInvalidLoginFilter*`, voir `zmprov gacf | grep -i InvalidLoginFilter`). CarboRewind
**n'en bloque ni n'en débloque aucune** : il affiche ce que Carbonio a fait. Pour qu'une adresse
légitime (NAT de l'entreprise, supervision) ne soit plus bloquée, ajoutez-la à
`zimbraHttpThrottleSafeIPs` puis redémarrez le service mailbox.

## Débloquer une adresse

Le bouton **Débloquer** demande à l'agent d'ajouter l'adresse à `zimbraHttpThrottleSafeIPs`
(`ModifyConfigRequest`, valeur ajoutée avec `+`) : elle n'est plus jamais bloquée.
**Retirer la confiance** l'enlève (`-`). Les adresses et réseaux de confiance sont listés
sous « Adresses de confiance » ; l'agent relit la liste et la règle de blocage toutes les
10 minutes, et juste après chaque modification.

Carbonio garde les blocages en cours en mémoire, sans commande pour en lever un : un blocage
se lève à la fin du délai (`zimbraInvalidLoginFilterDelayInMinBetwnReqBeforeReinstating`),
ou au redémarrage du service mailbox, qui peut aussi être nécessaire pour que la nouvelle liste
soit prise en compte :

```bash
su - zextras -c "zmmailboxdctl restart"
```

**Redémarrage depuis CarboRewind.** Pour une prise en charge immédiate, CarboRewind peut faire
ce redémarrage lui-même :

- après **Débloquer**, une deuxième question propose de redémarrer le service mailbox ;
- dans « Adresses de confiance », cochez **Redémarrer le service mailbox après l'ajout**.

L'agent ajoute d'abord l'adresse, puis demande le redémarrage. Il est exécuté en root par
`carborewind-ops.service` avec une commande fixe : `su - zextras -c "zmmailboxdctl restart"`.
Il est refusé pendant une installation de paquets (apt / dpkg).

Pendant 1 à 2 minutes, le webmail, IMAP et POP sont coupés. L'envoi et la réception SMTP
continuent. L'historique « Dernières modifications » indique « avec redémarrage mailbox ».
Cette option demande la version de l'agent qui installe `carborewind-ops.path`.

« bloquée » (rouge) = blocage dans la dernière heure ; « bloquée N fois » = blocages plus anciens
sur la période.

## Bloquer une adresse sur le pare-feu (pfSense / pfBlockerNG)

Carbonio ne bloque une adresse que temporairement, et seulement après des mots de passe erronés.
Pour bloquer une adresse **sur le pare-feu**, avant qu'elle atteigne le serveur :

- bouton **Bloquer** à côté d'une adresse (IP bloquées, Origine du spam), ou
- menu **Blocages → Pare-feu (pfSense)** : une adresse ou un réseau (CIDR, au plus large /8 en
  IPv4, /32 en IPv6) et un motif.

**Tout blocage est définitif** : une adresse reste dans la liste, donc bloquée par pfSense,
jusqu'à ce que vous cliquiez sur **Débloquer**. Il n'y a pas de durée, y compris pour les
adresses ajoutées automatiquement.

CarboRewind ne se connecte pas à pfSense : il publie une liste texte (une adresse ou un réseau
par ligne) que **pfBlockerNG télécharge** à son rythme :

```
https://carborewind.lnhc.dz/api/feeds/firewall/<jeton>/ipv4.txt
https://carborewind.lnhc.dz/api/feeds/firewall/<jeton>/ipv6.txt
```

- **Jeton** : généré dans l'onglet Pare-feu, affiché une seule fois ; CarboRewind n'en garde que
  le SHA-256. En générer un nouveau invalide l'ancien. Un jeton faux, absent ou une adresse
  source non autorisée reçoivent la même réponse 404.
- **Adresses autorisées** : limitez le téléchargement à l'adresse de pfSense **telle que
  CarboRewind la voit** — celle affichée dans « Dernier téléchargement », souvent l'adresse de
  pfSense sur le réseau du serveur plutôt que celle de son interface d'administration. Laissez
  vide pour le premier téléchargement, puis renseignez-la.
- **Contenu** : toutes les adresses de la liste **Blocages → Pare-feu** :
  - celles bloquées à la main ;
  - (option, active par défaut) chaque adresse **publique** que Carbonio suspend après des
    connexions échouées. Elle est ajoutée à la liste dès que l'agent remonte la suspension,
    avec le motif « Bloquée par Carbonio (N échec(s) ; comptes : …) » et l'auteur
    « Carbonio (connexions échouées) ». Une adresse débloquée à la main ne revient que si
    Carbonio la suspend de nouveau ;
  - celles d'un envoi massif (limites d'envoi, option).

  Les adresses privées, de bouclage ou réservées ne sont jamais ajoutées automatiquement.
  Mettre une adresse en confiance dans Carbonio (Trafic mail → IP bloquées) la retire aussi
  de la liste.
- **Liste blanche, toujours exclue** : les adresses de confiance de Carbonio
  (`zimbraHttpThrottleSafeIPs`) et les exclusions de l'onglet Pare-feu. Une adresse en liste
  blanche ne peut pas être bloquée ; un réseau bloqué qui contient une adresse en liste blanche
  est découpé autour d'elle.
- La date, l'adresse et le nombre d'entrées du **dernier téléchargement** sont affichés : ils
  permettent de vérifier que pfBlockerNG lit bien la liste.

Configuration de pfBlockerNG :

1. Importez l'autorité locale de CarboRewind (`tls/local-ca.crt`) dans **System → Cert Manager
   → CAs → Add** (« Import an existing Certificate Authority ») en cochant **Add this Certificate
   Authority to the Operating System Trust Store** : sinon le téléchargement HTTPS échoue.
2. **Firewall → pfBlockerNG → IP → IPv4 → Add** : nom `CarboRewind`, action **Deny Inbound**
   (ou **Deny Both**), source au format **Auto** avec l'URL IPv4, état **ON**, fréquence
   **Every hour**. Même chose dans l'onglet IPv6 si besoin.
3. **Firewall → pfBlockerNG → Update → Run** pour un premier chargement.

## Droits nécessaires

L'agent doit pouvoir lire `mailbox.log` :

```bash
sudo usermod -aG zextras carborewind && sudo systemctl restart carborewind-agent
```

Sans ce droit, l'agent le signale dans son journal et la page affiche « Aucune donnée reçue ».

## Origine du spam

Pour chaque spam reçu, Amavis journalise l'IP du serveur qui l'a remis. Le serveur CarboRewind
résout le nom DNS inverse (PTR) de ces IP (2 s maximum par adresse, résultat gardé 24 h) et
les regroupe par domaine (`mail-1.mx.exemple.co.uk` → `exemple.co.uk`). Les domaines des
adresses d'expéditeur sont listés à côté : ils sont facilement falsifiés, le domaine de l'IP
l'est beaucoup moins.

## API

- `GET /api/mail/security?period=24h&only_blocked=false&limit=100`
- `GET /api/mail/spam-sources?period=24h`
- `GET /api/mail/login-filter`, `POST /api/mail/login-filter/trust|untrust` `{"ip": "203.0.113.9"}`
- `GET /api/me/dashboard`, `PUT /api/me/dashboard` `{"widgets": [...] | null}`
