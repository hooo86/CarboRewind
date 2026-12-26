# Reconstruction du serveur Carbonio (menu Reconstruction)

Après la perte du serveur Carbonio, **Paramètres → Reconstruction** reconstruit tout depuis
l'interface web, sur une VM Ubuntu neuve. Il faut seulement :

- l'adresse IP de la VM, un compte SSH (root, ou un compte qui peut devenir root avec sudo) et
  son mot de passe ;
- la clé du dépôt (`repository.key`, gardée en séquestre).

Les sauvegardes doivent être sur un NAS (Paramètres → Stockage) : celles du disque de l'ancien
serveur sont perdues avec lui.

## Déroulement

| Étape | Ce qui est fait sur la VM |
|---|---|
| Vérification | Connexion SSH, empreinte de la clé de la VM (à confirmer), Ubuntu 22.04/24.04, 8 Go de mémoire et 40 Go libres au moins |
| Système | `/etc/hostname`, `/etc/hosts` (nom du serveur, adresse de CarboRewind), mises à jour |
| Dépôts | Dépôt Carbonio CE (`repo.zextras.io`), dépôt PostgreSQL |
| Paquets | Paquets Carbonio CE d'un serveur unique (liste modifiable dans le formulaire) |
| Configuration | `carbonio-bootstrap`, Service Discover (`setup-wizard`, `pending-setups`) |
| Bases | Rôle `carbonio_adm` et bases de Carbonio (mailbox, files, tasks) |
| Contrôle | `zmcontrol status` |
| Domaines | Domaines de l'inventaire de CarboRewind ; compte de service `carborewind@<domaine>` (mot de passe aléatoire) |
| Agent | Paquet de l'agent, `agent.env`, clé du dépôt, autorité HTTPS de CarboRewind |
| NAS | Montage du NAS 01 (et 02) par l'agent (`storage apply`, avec les réglages de Paramètres → Stockage), puis `repo verify` : les sauvegardes se déchiffrent |
| Enrôlement | Nouvel agent `reprise-<date>`, rôle **secours** |
| Boîtes | Réplication vers le secours : chaque compte est recréé (mot de passe aléatoire) et sa dernière sauvegarde réécrite |

Quand toutes les boîtes sont recréées, l'état passe à **Prête à basculer** :

1. faites pointer le courrier vers la nouvelle VM (NAT de pfSense ou DNS) ;
2. **Serveur de secours → Basculer** : le nouveau serveur devient principal, les sauvegardes
   reprennent sur le même historique (un compte recréé avec un nouvel identifiant Carbonio est
   rattaché à son historique par son adresse) ;
3. réinitialisez les mots de passe (fiche du compte → Mot de passe) et recréez ce que CarboRewind
   ne sauvegarde pas : listes de diffusion, alias, partages, classes de service, certificat.

## Reprise après un échec

Le journal de chaque étape est affiché (secrets masqués). Chaque étape réussie laisse un repère
sur la VM (`/var/tmp/carborewind-rebuild/<étape>.done`) : après correction (sur la console de la
VM si besoin), **Reprendre** redemande le mot de passe (et la clé si l'agent n'est pas encore
installé) et repart de l'étape en échec. Un redémarrage du planificateur interrompt la
reconstruction de la même façon (le mot de passe n'était qu'en mémoire).

## Sécurité

- Le mot de passe SSH et la clé du dépôt sont chiffrés (`CARBOREWIND_SECRET_KEY`) jusqu'au
  démarrage, puis seulement en mémoire ; ils n'apparaissent ni dans l'audit, ni dans les journaux.
  Sur la VM, chaque fichier secret est supprimé dès qu'il a servi.
- L'empreinte de la clé SSH de la VM est affichée au test de connexion et doit être confirmée ;
  la reconstruction refuse toute autre machine.
- Aucune commande n'est construite avec ce qui est saisi : chaque étape envoie un script généré à
  partir de valeurs vérifiées (nom d'hôte, domaines, mots de passe générés) et lance une commande
  fixe (`bash /var/tmp/carborewind-rebuild/<étape>.sh`) ; avec un compte non root, le mot de passe
  passe à `sudo` sur l'entrée standard.

## Prérequis côté CarboRewind

- `install-server.sh` construit le paquet de l'agent dans `deploy/agent-dist/` (avec `uv`, comme
  `build-deb.sh`) ; le planificateur le lit en lecture seule.
- Le planificateur doit joindre la VM en SSH (réseau `egress`).

## Limites

- L'installation de Carbonio CE suit la procédure officielle d'un serveur unique, mais son
  installeur change selon les versions (paquets, questions de `carbonio-bootstrap`) : **testez la
  reconstruction sur une VM de test** avant d'en avoir besoin, et ajustez la liste des paquets.
- La recréation des boîtes s'appuie sur le rejeu du serveur de secours : courrier, dossiers,
  contacts, agendas et tâches ; pas les fichiers (Files) ni les réglages.
