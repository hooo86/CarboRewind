# Sauvegarde et restauration du serveur CarboRewind

Le serveur CarboRewind (vm-carborewind) contient le **catalogue** des sauvegardes des boîtes, les
utilisateurs, les réglages, le journal d'audit, ses secrets et l'autorité qui signe les
certificats des agents. Sans lui, les sauvegardes du NAS existent mais ne sont plus
utilisables depuis l'interface. Cette page décrit sa propre sauvegarde, chiffrée, et sa
restauration sur une installation neuve (migration 0027).

## Ce que contient une archive

| Élément | Origine |
|---|---|
| Toutes les tables de la base (sauf les sessions ouvertes) | PostgreSQL, instantané cohérent |
| `.env` (mot de passe PostgreSQL, `CARBOREWIND_SECRET_KEY`…) | `/opt/carborewind/deploy/.env` |
| `tls/` (certificat HTTPS, autorité locale) | `/opt/carborewind/deploy/tls/` |
| Autorité des agents (`pki`) | volume Docker `carborewind_pki` |

`install-server.sh` recopie `.env` et `tls/` dans `deploy/server-state/` (lisible par l'API
seulement), monté en lecture seule dans le conteneur `api`.

## Chiffrement et clé

- Format `CRSB1` : X25519 + HKDF-SHA256 + AES-256-GCM par blocs de 1 Mio (nonce et numéro de
  bloc authentifiés, dernier bloc marqué) : un fichier tronqué, modifié ou réordonné est refusé.
- **Paramètres → Sauvegarde du serveur → Créer la clé** : la clé privée (`crsbk1_…`) est
  affichée **une seule fois**, avec copie et téléchargement. Le serveur ne garde que la clé
  publique. Ni le serveur, ni l'agent, ni le NAS ne peuvent lire une archive.
- Rangez la clé dans deux endroits hors du serveur et du NAS (coffre de mots de passe, copie
  papier au coffre). **Sans elle, aucune archive ne se restaure.**
- Une nouvelle clé ne vaut que pour les archives suivantes : gardez l'ancienne tant que des
  archives faites avec elle existent (l'identifiant de clé est noté dans chaque archive).

## Programmation, stockage, alerte

- Fréquence : tous les jours à 2 h 20 par défaut, deux fois par jour, chaque semaine ou une
  expression cron ; fuseau horaire au choix. **Sauvegarder maintenant** lance une archive à la
  demande.
- Le planificateur crée un job `server_backup`. L'agent du serveur Carbonio télécharge
  l'archive en flux (mTLS) et l'écrit sur le **NAS 01**, dans `<dépôt>/server/` (nom temporaire,
  `fsync`, renommage), puis supprime les plus anciennes au-delà du nombre conservé (14 par
  défaut).
- **NAS 02** : si la copie 02 est configurée (Paramètres → Stockage), la réplication recopie le
  dossier `server/` dans la minute, suppressions comprises. Sans copie 02, l'archive n'est que
  sur le NAS 01 ; l'écran l'indique.
- **Alerte** : un échec (NAS plein ou démonté, agent arrêté, téléchargement coupé après 3
  essais) envoie l'alerte « job en échec » (`server_backup`) par e-mail et Telegram. Un job
  qu'aucun agent n'a pris en 6 heures est mis en échec et signalé de la même façon.
- L'historique (date, état, fichier, taille, SHA-256) est dans le même écran.

## Restaurer sur une installation neuve

1. Récupérez la dernière archive `carborewind-AAAAMMJJ-HHMMSS.crsb` :
   - sur le serveur Carbonio, où le NAS 01 est monté :

     ```bash
     sudo ls -l /var/lib/carborewind/repository/server/
     ```

     ```bash
     sudo install -m 644 /var/lib/carborewind/repository/server/carborewind-AAAAMMJJ-HHMMSS.crsb /tmp/
     ```

     ```bash
     scp hb86@192.168.8.40:/tmp/carborewind-AAAAMMJJ-HHMMSS.crsb ~/
     ```

   - ou directement depuis le partage du NAS 01 ou du NAS 02 (dossier `server` du dépôt).
2. Sur la nouvelle VM (Ubuntu, Docker installé, même nom `carborewind.lnhc.dz`, même adresse),
   récupérez le code :

   ```bash
   git clone https://github.com/hooo86/CarboRewind.git ~/carborewind-m4
   ```

3. Lancez l'installation avec l'archive ; la clé est demandée au clavier (jamais en argument) :

   ```bash
   cd ~/carborewind-m4 && sudo ./deploy/install-server.sh --server-name carborewind.lnhc.dz --restore ~/carborewind-AAAAMMJJ-HHMMSS.crsb
   ```

   Le script déchiffre l'archive (conteneur sans réseau), remet `.env` et `tls/`, crée la base,
   y charge les données au schéma de l'archive puis la met au niveau du code, remet l'autorité
   des agents, démarre tout et efface les fichiers déchiffrés.
4. Vérifiez : connexion à l'interface avec vos comptes habituels, page **Agents** (l'agent se
   reconnecte seul, ses certificats sont toujours valides), historique des sauvegardes des
   boîtes.

`--restore` refuse une installation existante (`deploy/.env` présent) et une base non vide.

Commandes de contrôle, dans le conteneur `api` :

| But | Commande |
|---|---|
| Vérifier une archive et la clé sans rien restaurer | `carborewind-api server-restore verify <archive>` |
| Déchiffrer dans un dossier | `carborewind-api server-restore unpack <archive> <dossier>` |
| Charger un dossier déchiffré dans une base vide | `carborewind-api server-restore load <dossier>` |

La clé est lue dans `CARBOREWIND_RESTORE_KEY` ou au clavier.
