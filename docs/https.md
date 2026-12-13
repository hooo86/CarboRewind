# Certificat HTTPS de CarboRewind (Let's Encrypt via Cloudflare)

Le serveur CarboRewind peut obtenir un certificat **Let's Encrypt**, reconnu par tous les
navigateurs, **renouvelé automatiquement** et **supervisé**. La validation passe par le **DNS de
Cloudflare** (défi DNS-01) : rien n'a besoin d'être ouvert depuis Internet, et le nom
(`carborewind.lnhc.dz`) peut pointer vers une adresse privée (192.168.x.x).

Les trois modes possibles sont les suivants.

| Mode | Option de `install-server.sh` | Renouvellement |
|---|---|---|
| Let's Encrypt via Cloudflare | `--cloudflare` | automatique, 30 jours avant l'expiration |
| Autorité locale (par défaut) | `--local-ca` | manuel : relancer avec `--local-ca` (tous les 825 jours) |
| Certificat fourni | `--tls-cert … --tls-key …` | manuel |

Le mode choisi est conservé : les mises à jour suivantes (`install-server.sh` sans option TLS) le
gardent.

## 1. Créer le jeton d'API Cloudflare

Dans le tableau de bord Cloudflare : **My Profile → API Tokens → Create Token**, puis le modèle
**Edit zone DNS**.

- **Permissions** : `Zone` → `DNS` → `Edit`.
- **Zone Resources** : `Include` → `Specific zone` → la zone du nom du serveur (`lnhc.dz`).
- Facultatif : **Client IP Address Filtering**, limité à l'adresse publique de sortie du serveur.

Copiez le jeton affiché, une seule fois. Il ne donne accès qu'aux enregistrements DNS de cette zone.

> Le jeton ne se colle **jamais** dans un ticket, un chat ou un dépôt Git. `install-server.sh` le
> demande sans l'afficher et l'enregistre dans `/opt/carborewind/deploy/secrets/cloudflare.ini`
> (root, mode 0600). Il ne va ni dans `.env`, ni dans la sauvegarde du serveur.

## 2. Mettre les agents à jour d'abord

Avant la version 1.1.0, un agent ne fait confiance qu'à l'autorité locale reçue à l'enrôlement. Il
perdrait le serveur dès le passage à Let's Encrypt, et ne pourrait même plus télécharger la mise à
jour qui corrige cela.

1. Mettez le serveur à jour normalement (sans `--cloudflare`).
2. Attendez que le **tableau de bord → Versions** montre chaque agent en 1.1.0 ou plus. La mise à
   jour est automatique, dans les dix minutes où l'agent n'a pas de tâche en cours.

`install-server.sh --cloudflare` vérifie lui-même cette condition. S'il reste un agent trop ancien, il
le nomme et garde le certificat actuel. `--force-cloudflare` passe outre ; l'agent concerné devra
alors être réinstallé à la main.

## 3. Activer Let's Encrypt

```bash
cd ~/carborewind-m4 && git pull && ./deploy/install-server.sh --server-name carborewind.lnhc.dz --cloudflare --acme-email admin@lnhc.dz 2>&1 | tee /root/install.log
```

- Le jeton est demandé au clavier, sans être affiché. On peut aussi le fournir par la variable
  d'environnement `CLOUDFLARE_API_TOKEN`.
- `--acme-email` est facultatif : Let's Encrypt y envoie ses avis.
- Le certificat est demandé immédiatement, et la sortie de certbot s'affiche. Une validation DNS
  prend environ une minute.
- En cas d'échec, HTTPS garde le certificat précédent, et le service retente toutes les 12 heures.
- `--acme-staging` utilise l'environnement de test de Let's Encrypt, pour un essai sans quota : le
  certificat obtenu n'est pas reconnu par les navigateurs.

Une fois le certificat en place, plus besoin d'importer `local-ca.crt` dans les postes.

## Renouvellement automatique

Le conteneur `acme` (image `certbot/dns-cloudflare`) fait le travail suivant :

- il vérifie le certificat toutes les 12 heures, et le renouvelle quand il lui reste moins de
  30 jours ;
- il copie le nouveau certificat dans `deploy/tls/` ;
- nginx détecte le changement en moins d'une minute, contrôle sa configuration, puis se recharge,
  sans coupure ;
- le compte Let's Encrypt et l'historique sont gardés dans `deploy/letsencrypt/`, conservé d'une
  mise à jour à l'autre.

Le bouton **Renouveler maintenant** du tableau de bord (administrateurs) demande une tentative
immédiate, qui démarre dans les 30 secondes. Avec **Forcer un nouveau certificat**, un nouveau
certificat est émis même si l'actuel est encore loin de son expiration. Let's Encrypt limite ces
certificats identiques à 5 par semaine.

## Supervision

- **Tableau de bord → Certificat HTTPS de CarboRewind** affiche :
  - le certificat réellement servi par nginx (noms, émetteur, date d'expiration, jours restants) ;
  - la dernière tentative, avec la sortie de certbot en cas d'échec ;
  - la date de la prochaine vérification.
- **Notifications** (Paramètres → Notifications, courriel et Telegram) :
  - **Échec du renouvellement**, une fois par tentative ;
  - **Certificat renouvelé** ;
  - **Bientôt expiré**, chaque jour : à 21 jours de l'expiration en mode Let's Encrypt (ce qui
    signifie que les renouvellements échouent depuis 9 jours), à 30 jours dans les autres modes ;
  - **Expiré**.
- **Prometheus** : la métrique `carborewind_server_certificate_expiry_seconds` déclenche l'alerte
  `CarboRewindServerCertificateExpiring` (voir `deploy/monitoring/carborewind-alerts.yml`).

## Dépannage

Pour voir les tentatives et la sortie de certbot :

```bash
cd /opt/carborewind/deploy && docker compose -f docker-compose.prod.yml logs --tail 100 acme
```

Pour remplacer un jeton expiré ou révoqué (il est redemandé) :

```bash
cd ~/carborewind-m4 && ./deploy/install-server.sh --server-name carborewind.lnhc.dz --cloudflare-new-token 2>&1 | tee /root/install.log
```

Pour revenir à l'autorité locale (le service `acme` est arrêté) :

```bash
cd ~/carborewind-m4 && ./deploy/install-server.sh --server-name carborewind.lnhc.dz --local-ca 2>&1 | tee /root/install.log
```

Messages fréquents de certbot :

| Message | Cause |
|---|---|
| `Invalid access token`, `Authentication error` | jeton erroné, expiré ou révoqué : `--cloudflare-new-token` |
| `Could not find zone` / `zone_id` | le jeton ne couvre pas la zone du nom du serveur |
| `too many certificates already issued` | quota de Let's Encrypt atteint (forçages répétés) : attendre une semaine |
| `Incorrect TXT record` | propagation DNS lente : la tentative suivante passe en général |

Après une **restauration** du serveur (`--restore`), le mode Let's Encrypt est repris. Le jeton,
absent de la sauvegarde, est redemandé.
