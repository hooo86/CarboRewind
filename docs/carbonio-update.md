# Mise à jour de Carbonio CE (serveur mail.lnhc.dz)

Procédure de mise à jour de Carbonio CE sur le serveur unique **mail.lnhc.dz** (192.168.8.40,
Ubuntu). Un instantané de la VM garantit le retour arrière. La procédure intègre les leçons de
la mise à jour 26.3.2 → 26.9.2 du 20 novembre 2026, et la remise en place automatique de la
**personnalisation LNHC** (script `lnhc-branding.sh`).

| Élément | Valeur |
|---|---|
| Serveur | mail.lnhc.dz — 192.168.8.40 |
| Sauvegarde des boîtes | CarboRewind — vm-carborewind, 192.168.8.41 |
| Durée d'intervention | 1 h à 1 h 30, dont 15 à 30 min de coupure de la messagerie |
| Créneau conseillé | soir ou week-end, hors activité |
| Retour arrière | restauration de l'instantané de la VM : 10 à 20 min |
| Intervenant | administrateur système, accès root (sudo) au serveur |

Toutes les commandes s'exécutent en root (`sudo -i`), sauf mention contraire. Ne jamais coller
de mot de passe dans un ticket, un e-mail ou une discussion.

## Savoir qu'une mise à jour est disponible

Le **tableau de bord** de CarboRewind affiche le widget « Mise à jour Carbonio CE disponible »
quand des paquets Carbonio peuvent être mis à jour. Il apparaît aussi quand le serveur
principal et le serveur de secours n'ont pas la même version de Carbonio.

- **Fermé**, il résume la situation par serveur, par exemple « 4 paquets sur mx1
  (principal) ».
- **Cliquez dessus** pour ouvrir le détail. Pour chaque serveur (principal et secours), il
  affiche :
  - la version de Carbonio installée ;
  - les paquets à mettre à jour, avec la version installée et la nouvelle ;
  - les **nouveautés** : les entrées du journal des modifications plus récentes que la version
    installée (`apt-get changelog`). Si le dépôt de Zextras n'en publie pas pour un paquet,
    consultez les notes de version de Zextras ;
  - la date de la liste des paquets et un lien vers cette procédure.

Une fois par heure, l'agent de chaque serveur Carbonio compare, pour chaque paquet `carbonio*`
installé, la version en place avec celle qu'APT installerait (`apt-cache policy`). Il ne fait que
lire : il ne lance jamais `apt update` ni aucune installation. Les listes de paquets sont celles
qu'Ubuntu rafraîchit lui-même deux fois par jour (`apt-daily.timer`). Pour forcer une vérification
tout de suite, lancer `sudo apt update` sur le serveur ; le bandeau se met à jour dans l'heure.

## Mise à jour automatique depuis CarboRewind

CarboRewind peut dérouler toute cette procédure lui-même, par SSH : menu **Configuration →
Mise à jour Carbonio**, ou le lien « Lancer la mise à jour » du widget du tableau de bord.

0. **Accès root par clé SSH (une fois par serveur, facultatif)**. Ubuntu refuse la connexion root par
   mot de passe (`PermitRootLogin without-password`). `install-server.sh` crée une clé SSH
   propre à CarboRewind (`deploy/carbonio-ssh.key`, root seulement, incluse dans la
   sauvegarde du serveur). La page affiche sa clé publique et la commande qui l'ajoute à
   `/root/.ssh/authorized_keys` du serveur Carbonio. Rien d'autre à changer dans SSH.
1. **Choisir le serveur** dans la liste de ses agents (principal ou secours). Son adresse IP
   n'est pas à taper : c'est celle d'où son agent se connecte à CarboRewind (affichée à
   côté du nom ; « IP pas encore connue » tant que l'agent ne s'est pas signalé depuis la
   mise à jour de CarboRewind, une minute au plus). Puis le **compte SSH** :
   - `root` avec la clé SSH de CarboRewind (laisser le mot de passe vide) ou son mot de passe ;
   - ou un compte qui a sudo, par exemple **hb86**, avec **son** mot de passe. La
     connexion root reste fermée (`PermitRootLogin without-password` inchangé). Chaque
     commande passe par `sudo -k -S`. Le mot de passe est donné à sudo sur l'entrée
     standard, jamais sur une ligne de commande. Le compte retenu est mémorisé dans le
     navigateur. Cliquer **Vérifier**. CarboRewind se connecte une fois et affiche :
   - l'empreinte de la clé SSH du serveur, à confirmer ;
   - la version de Carbonio et les paquets à mettre à jour (après `apt update`) ;
   - l'espace libre et la version de l'agent ;
   - les problèmes bloquants, par exemple le mot de passe du cluster illisible.
2. **Options** :
   - réinstaller l'agent CarboRewind avec le paquet publié par le serveur ;
   - installer les scripts de personnalisation, c'est-à-dire chaque dossier de
     `deploy/carbonio/` qui contient un `install.sh` (`lnhc-branding`) ;
   - redémarrer le serveur à la fin (conseillé) ;
   - **tests d'envoi et de réception** (coché par défaut), avec une **boîte de test** de ce
     serveur, mémorisée dans le navigateur ;
   - **restaurer la configuration** sauvegardée si un test échoue (coché par défaut).
3. **Instantané de la VM** : cocher la case qui confirme qu'il est pris. CarboRewind ne peut
   pas le prendre lui-même, et c'est le seul retour arrière complet.
4. **Lancer la mise à jour**. Le planificateur démarre dans la minute. Chaque étape affiche
   son état et son journal :

| Étape | Ce qui est fait |
|---|---|
| Connexion et vérification | même clé d'hôte que confirmée ; Carbonio installé ; `/var/lib/service-discover/password` lisible |
| Suspension de la réplication | le rejeu vers le secours est désactivé, puis réactivé à la fin |
| Sauvegarde de la configuration | `/root/avant-maj-<date>` : `conf.tgz`, `postconf -n` et `-M`, version, paquets, sources APT ; nombre de lignes du circuit antivirus |
| Arrêt de Carbonio | `zmcontrol stop` |
| Mise à jour des paquets | `apt-get update`, puis `full-upgrade` en gardant les fichiers de configuration modifiés (`--force-confold`, la réponse « N ») |
| pending-setups | `pending-setups -a` dans un pseudo-terminal. CarboRewind tape le mot de passe du cluster à l'invite, sans le mettre sur une ligne de commande, puis relance jusqu'à « no pending-setups » |
| Contrôle de Postfix | circuit antivirus absent alors qu'il existait avant : le `master.cf` sauvegardé est remis (correction « master.cf écrasé ») |
| Agent CarboRewind | `dpkg -i` du paquet publié, en gardant `/etc/carborewind` |
| Personnalisation | envoi et `install.sh` de chaque dossier de `deploy/carbonio/` (images, script, déclencheur APT) |
| Redémarrage | `systemctl reboot`. CarboRewind attend le retour du SSH (même clé d'hôte, 15 min au plus), puis `zmcontrol status` (20 min au plus) |
| Vérifications | voir ci-dessous |
| Tests d'envoi et de réception | voir « Tests de messagerie » ci-dessous |
| Restauration de la configuration | seulement si un test de messagerie échoue : voir ci-dessous |
| Reprise de la réplication | le rejeu vers le secours est réactivé |

Les vérifications reprennent les contrôles de la section « Contrôles après mise à jour » :

- la version de Carbonio ;
- aucun service arrêté ni unité `carbonio-*` en échec ;
- le circuit antivirus (2 lignes ou plus) ;
- les ports 25, 465, 587 et 10025 à l'écoute ;
- `lnhc-branding.sh --check`, qui réapplique si besoin ;
- le service `carborewind-agent` actif ;
- la différence avec le `master.cf` sauvegardé, pour information.

Si Postfix interroge cbpolicyd (port 10031) alors qu'il ne tourne pas, cbpolicyd est désactivé : c'est la correction « cbpolicyd ». Les vérifications sont refaites jusqu'à 4 fois, à une minute d'intervalle, le temps que les services démarrent. CarboRewind attend enfin que l'agent du serveur se manifeste à nouveau (10 min au plus).

### Tests de messagerie

Après les vérifications, CarboRewind envoie de vrais messages et les suit dans le journal
Postfix du serveur (`/var/log/carbonio.log`), grâce à un Message-ID unique
(`crw-…@carborewind.local`). Les messages arrivent dans la boîte de test et peuvent être
supprimés.

| Test | Message | Réussi quand |
|---|---|---|
| Interne | de la boîte de test vers elle-même, déposé par `sendmail` sur le serveur | `lmtp … status=sent` : livré dans la boîte, après le circuit antivirus |
| Envoi vers l'extérieur | de la boîte de test vers l'adresse du **SMTP de secours** des notifications (Paramètres → Notifications) | `smtp … status=sent` vers un serveur extérieur (pas le relais antivirus local) |
| Réception depuis l'extérieur | de l'adresse du SMTP de secours vers la boîte de test, envoyé **par le SMTP de secours** | `lmtp … status=sent` : le message est revenu par le MX jusqu'à la boîte |

- L'adresse extérieure est l'expéditeur du SMTP de secours, sinon son identifiant s'il
  s'agit d'une adresse. Sans SMTP de secours, ou si son adresse est dans un domaine de
  Carbonio, seul le test interne est fait.
- La réception depuis l'extérieur n'est testée que sur le **principal** : le MX ne pointe
  pas vers le secours.
- Délai : 10 minutes. Un message rejeté (`bounced`), encore en attente (`deferred`, avec
  la raison) ou introuvable fait échouer le test.

**Restauration de la configuration.** Si un test échoue et que l'option est cochée :

1. la configuration en place est d'abord gardée dans `/root/apres-maj-<date>` ;
2. Carbonio est arrêté ;
3. `conf.tgz` de `/root/avant-maj-<date>` est remis (`/opt/zextras/conf` et
   `/opt/zextras/common/conf`) ;
4. Carbonio est redémarré et les tests sont refaits.

La mise à jour est ensuite marquée en échec, avec le résultat des tests après restauration.
Les **paquets restent à jour** : si la messagerie ne fonctionne toujours pas, restaurez
l'instantané de la VM. La réplication reste suspendue jusqu'à **Reprendre** ou **Terminer**.

**En cas d'échec**, la mise à jour s'arrête à l'étape en cause et une notification est envoyée (« Échec de la mise à jour de Carbonio »). Le journal de l'étape dit ce qui manque. Corrigez, puis cliquez **Reprendre** avec le mot de passe root : les étapes terminées ne sont pas refaites. Si rien ne marche, restaurez l'instantané (section Retour arrière). **Terminer** oublie la mise à jour et réactive la réplication si elle était suspendue.

**Sécurité** :

- la connexion se fait de préférence par la clé SSH de CarboRewind : aucun mot de passe root à saisir ni à autoriser ;
- un mot de passe root, s'il est donné, est gardé chiffré jusqu'au départ, puis seulement en mémoire. Il est masqué dans les journaux, comme le mot de passe du cluster ;
- chaque étape envoie un script fixe dans `/var/tmp/carborewind-upgrade` (droits 0700) et lance `bash <script>`. Rien de ce qui est tapé dans le formulaire n'entre dans une commande ;
- la clé d'hôte confirmée est exigée à chaque connexion, y compris après le redémarrage.

Le script communautaire `carbonio_customLogo.sh` du logo du webmail n'est pas dans le dépôt. Placez-le une fois dans `deploy/carbonio/lnhc-branding/` du clone sur vm-carborewind (il est ignoré par Git). Sinon `install.sh` garde celui déjà installé dans `/usr/local/share/lnhc-branding`.

Ordre conseillé : **le serveur de secours d'abord** (répétition), puis le principal dans le créneau prévu.

## Serveur de secours : le mettre à jour aussi

**Oui : chaque mise à jour de Carbonio se fait sur les deux serveurs**, le principal
(mail.lnhc.dz) et le serveur de secours (voir « Serveur de secours »). Ils doivent garder la
**même version** de Carbonio, pour deux raisons :

- en cas de bascule, les utilisateurs retrouvent la même version (webmail, clients mobiles) ;
- le rejeu des boîtes vers le secours suppose que les deux Carbonio ont le même comportement.

Le widget du tableau de bord signale l'écart (« pas la même version de Carbonio ») tant que
les deux serveurs ne sont pas alignés.

**Ordre conseillé : le secours d'abord, comme répétition.**

1. **Suspendre la réplication** : page Paramètres → Serveur de secours, désactiver le rejeu.
2. **Mettre à jour le serveur de secours** avec toute cette procédure : instantané de la VM,
   six étapes, contrôles et script `lnhc-branding.sh`. Les incidents se découvrent ainsi sans
   coupure pour les utilisateurs. Notez-les et leurs corrections.
3. **Contrôler le secours** : `zmcontrol status`, et vérifier que l'agent de secours répond
   (page Agents, dernier contact récent).
4. **Mettre à jour le serveur principal** dans le créneau prévu, en appliquant les corrections
   notées à l'étape 2.
5. **Réactiver la réplication** : Paramètres → Serveur de secours. Le rejeu reprend là où il
   s'était arrêté, sans doublon.
6. **Vérifier** que le widget du tableau de bord a disparu, ce qui veut dire que les deux
   serveurs sont à jour et à la même version.

Pour mettre à jour le secours seul, sans toucher au principal, suspendez aussi la réplication
pendant l'intervention, puis réactivez-la.

**Paquet de l'agent CarboRewind** : à chaque nouvelle version de l'agent, installez-la sur les
**deux** serveurs Carbonio, d'abord le principal puis le secours, avec la même commande `dpkg -i`.
Le serveur CarboRewind (vm-carborewind) se met toujours à jour **avant** les agents.

## Personnalisation LNHC : installation une fois pour toutes

Une mise à jour de Carbonio remplace `/opt/zextras/web` et efface la personnalisation LNHC :

- la page de connexion « Messagerie Professionnelle LNHC » : thème sombre aux couleurs LNHC,
  carte de connexion à gauche (en-tête « LNHC م.و.س.ب », bouton rouge) et titre institutionnel à
  droite sur grand écran ;
- l'habillage du webmail : panneaux en cartes arrondies, teintes LNHC en mode clair comme en
  mode sombre (`lnhc-webmail.js`, chargé par `/opt/zextras/web/iris/carbonio-shell-ui/*/index.html`) ;
- le rouge LNHC `#C82323` comme couleur principale du webmail (réglages Carbonio
  `carbonioWebUiPrimaryColor` et `carbonioWebUiDarkPrimaryColor`, posés par `zmprov`) ;
- le logo du webmail ;
- l'icône d'onglet ;
- le titre « Messagerie LNHC ».

La page de connexion est habillée par `lnhc-brand.js`, que le script écrit dans
`/opt/zextras/web/login/`. Le formulaire reste celui de Carbonio (connexion, double
authentification, changement de mot de passe) : seuls l'apparence et les textes autour changent.
Aucune police ni ressource n'est chargée depuis Internet.

Le script `lnhc-branding.sh` remet tout en place. Il ne refait que ce qui manque, on peut donc le
lancer autant de fois qu'on veut. Il garde ses fichiers de référence hors de Carbonio, dans
`/usr/local/share/lnhc-branding`.

Une fois installé, un **déclencheur APT** (`/etc/apt/apt.conf.d/99lnhc-branding`) le relance
**automatiquement après chaque installation ou mise à jour de paquets**. L'étape 6 de la mise à
jour n'est donc qu'une vérification.

Le paquet se trouve dans le dépôt CarboRewind, dans `deploy/carbonio/lnhc-branding/` :

| Fichier | Rôle |
|---|---|
| `install.sh` | installe le script, les images et le déclencheur APT, puis applique la personnalisation |
| `lnhc-branding.sh` | réapplique la personnalisation (détail plus bas) |
| `lnhc-webmail.js` | habillage du webmail (cartes arrondies, teintes LNHC) |
| `login-bg.jpg` | fond de la page de connexion (image sans texte, assombrie par le script) |
| `wallpaper.jpg`, `login.png`, `inside_logo.png`, `favicon.*` | ancien fond, logos et icônes LNHC |

Le logo du webmail utilise aussi le script communautaire `carbonio_customLogo.sh`. Il n'est pas
dans le dépôt. `install.sh` le prend dans le paquet ou dans `~/lnhc-login/` sur le serveur. S'il
est absent, il affiche un avertissement.

**Installation** (une seule fois, ou après une réinstallation du serveur). Depuis vm-carborewind :

```bash
scp -r ~/carborewind-m4/deploy/carbonio/lnhc-branding 192.168.8.40:/tmp/
```

Puis sur mail.lnhc.dz :

```bash
cd /tmp/lnhc-branding && sudo ./install.sh
```

**Utilisation** :

```bash
sudo lnhc-branding.sh            # applique et affiche ce qui est fait
sudo lnhc-branding.sh --check    # dit seulement si quelque chose manque (« tout est en place »)
sudo lnhc-branding.sh --quiet    # applique sans rien afficher (utilisé par le déclencheur APT)
```

Chaque passage est journalisé dans `/var/log/lnhc-branding.log`.

Pour changer une image : la remplacer dans `/usr/local/share/lnhc-branding/`, puis lancer
`sudo lnhc-branding.sh`.

## Préparation (J-7 à J-1)

La mise à jour ne se lance qu'une fois ces cinq points vérifiés.

- [ ] **Version cible et notes de version.** Relever la version actuelle
  (`su - zextras -c "zmcontrol -v"`) et les mises à jour proposées
  (`apt update && apt list --upgradable 2>/dev/null | grep -i carbonio`). Lire le guide de mise
  à jour Zextras de la version cible : paquets à ajouter, montée de PostgreSQL, saut de version
  autorisé ou non.
- [ ] **Essai sur un clone** (fortement conseillé) : cloner la VM sur un réseau isolé et y
  dérouler la procédure, contrôles compris. Le serveur de secours de CarboRewind
  (Paramètres › Serveur de secours) peut servir de clone, à condition de bloquer ses envois
  sortants.
- [ ] **Mot de passe du cluster (Carbonio Mesh)** : vérifier qu'il est lisible dans
  `/var/lib/service-discover/password`. `pending-setups -a` le demande et refuse tout autre moyen
  que la saisie au clavier.
- [ ] **Accès à l'hyperviseur** : savoir prendre et restaurer seul un instantané de la VM
  mail.lnhc.dz (VMware ou Veeam).
- [ ] **Information des utilisateurs** : annoncer la date, l'heure et la durée de la coupure.
  Préciser qu'après la mise à jour, une erreur « auth credentials have expired » se règle en
  vidant le cache du navigateur ou en navigation privée.
- [ ] **Personnalisation LNHC installée** : `sudo lnhc-branding.sh --check` répond « tout est en
  place ». Sinon, installer le paquet (section précédente).

## Sauvegardes avant intervention

Trois sauvegardes, dans cet ordre, le jour même. Sans elles, pas de mise à jour.

1. **Sauvegarde complète CarboRewind** : Tableau de bord → Sauvegarde manuelle → Tous les
   domaines, type Complète → Lancer. Attendre que tous les jobs soient « réussi » dans **Jobs**.
2. **Configuration de Carbonio** (Postfix compris), sur mail.lnhc.dz :

   ```bash
   D=/root/avant-maj-$(date +%Y%m%d-%H%M)
   mkdir -p $D && tar czf $D/conf.tgz /opt/zextras/common/conf /opt/zextras/conf 2>/dev/null
   su - zextras -c "postconf -n" > $D/postconf-n.txt
   su - zextras -c "postconf -M" > $D/postconf-M.txt
   grep -cE "smtp-amavis|:10025" $D/postconf-M.txt
   echo "Sauvegarde : $D"
   ```

   Le chiffre affiché doit valoir **2 ou plus** : le circuit antivirus est présent. Le noter.
3. **Instantané de la VM** mail.lnhc.dz, juste avant l'arrêt de Carbonio, nommé
   `avant-maj-<version>-<date>`. Noter aussi l'heure de l'instantané : tout e-mail reçu ensuite
   serait perdu en cas de retour arrière.

## Mise à jour pas à pas

Six étapes, dans l'ordre, sans en sauter. `pending-setups -a` et la restauration de `master.cf`
sont les deux oublis qui ont bloqué l'envoi le 20 novembre.

1. **Ouvrir une session protégée.** Une coupure SSH n'interrompt alors rien ; on reprend avec
   `screen -r maj` :

   ```bash
   screen -S maj
   ```

2. **Arrêter Carbonio** :

   ```bash
   su - zextras -c "zmcontrol stop"
   ```

3. **Mettre à jour les paquets.** À toute question sur un fichier de configuration modifié,
   répondre **N** (garder la version actuelle) :

   ```bash
   apt update && apt full-upgrade
   ```

   À la fin, le déclencheur APT relance `lnhc-branding.sh` tout seul.

4. **Terminer la configuration.** Afficher le mot de passe du cluster et le copier :

   ```bash
   cat /var/lib/service-discover/password; echo
   ```

   Puis taper soi-même la commande suivante et coller le mot de passe à la demande (la saisie est
   invisible) :

   ```bash
   pending-setups -a
   ```

   La relancer : elle doit répondre « There are no pending-setups to run ». Ne jamais lui passer
   le mot de passe par un tube ou un fichier : elle exige un vrai terminal.

5. **Vérifier le circuit antivirus de Postfix** avant de redémarrer :

   ```bash
   su - zextras -c "postconf -M" | grep -cE "smtp-amavis|:10025"
   ```

   Un résultat de **0** veut dire que la mise à jour a écrasé `master.cf`. Appliquer tout de suite
   la correction « master.cf écrasé » (section Problèmes connus).

6. **Vérifier la personnalisation LNHC, puis redémarrer** :

   ```bash
   lnhc-branding.sh --check || lnhc-branding.sh
   reboot
   ```

## Contrôles après mise à jour

La messagerie n'est rouverte aux utilisateurs que si les huit contrôles sont bons. Le contrôle
technique tient en une commande, après le redémarrage :

```bash
D=$(ls -d /root/avant-maj-* | tail -1)
su - zextras -c "zmcontrol -v"
su - zextras -c "zmcontrol status" | grep -v Running
systemctl list-units 'carbonio-*' --all --no-legend | grep -vE ' running| exited'
su - zextras -c "postconf -M" | grep -cE "smtp-amavis|:10025"
su - zextras -c "postconf" | grep -c 10031
ss -ltn | grep -E ":(25|465|587|10025) "
diff <(cut -c1-60 $D/postconf-M.txt) <(su - zextras -c "postconf -M" | cut -c1-60)
lnhc-branding.sh --check
```

| Contrôle | Attendu | Sinon |
|---|---|---|
| Version | la version cible | relancer `pending-setups -a` |
| `zmcontrol status` | aucun service « Stopped » | `zmcontrol start`, puis journaux |
| Services `carbonio-*` | aucune ligne (rien en « auto-restart ») | « no healthy upstream » (Problèmes connus) |
| Circuit antivirus | 2 ou plus | « master.cf écrasé » (Problèmes connus) |
| Références à cbpolicyd (10031) | 0 si cbpolicyd est désactivé | « cbpolicyd » (Problèmes connus) |
| Ports 25, 465, 587, 10025 | les 4 à l'écoute | « master.cf écrasé » |
| Envoi interne, envoi externe, réception | les 3 aboutissent, depuis le webmail et Outlook | `postqueue -p` et `/var/log/carbonio.log` |
| Page de connexion et webmail | thème sombre LNHC, carte à gauche et titre à droite, logo du webmail ; pièce jointe et Fichiers fonctionnent (fenêtre privée) | `lnhc-branding.sh` |

Côté CarboRewind :

- **Supervision** : aucun service arrêté, et dernier contact de l'agent de moins de 2 minutes.
  Si la mise à jour a écrasé `master.cf`, Supervision affiche « circuit antivirus de Postfix
  (envoi bloqué : vérifier master.cf) » et une alerte est envoyée (voir
  [la supervision](monitoring.md)).
- **Trafic mail** continue de recevoir des chiffres.

## Problèmes connus et corrections

Cinq incidents ont été vus lors de la mise à jour 26.3.2 → 26.9.2. Chacun a sa correction testée.

### master.cf écrasé (envoi bloqué, « mail transport unavailable »)

La mise à jour remplace `master.cf` par celui d'origine de Postfix : plus de `smtp-amavis`, ni de
ports 465/587. Restaurer celui sauvegardé avant l'intervention :

```bash
D=$(ls -d /root/avant-maj-* | tail -1)
cp -a /opt/zextras/common/conf/master.cf /opt/zextras/common/conf/master.cf.casse
cd / && tar xzpf $D/conf.tgz opt/zextras/common/conf/master.cf \
  && su - zextras -c "postfix check" && su - zextras -c "postfix reload" \
  && su - zextras -c "postqueue -f"
```

Vérifier ensuite que le circuit antivirus vaut 2 ou plus, y compris après `zmcontrol restart`.
Ne jamais recopier `master.cf.casse` : c'est le fichier défectueux.

### cbpolicyd (envois refusés, « Starting cbpolicyd… Failed »)

Postfix interroge cbpolicyd sur le port 10031. S'il ne tourne pas, chaque envoi est refusé. Il
est désactivé à la LNHC, car les limites d'envoi sont gérées par CarboRewind :

```bash
su - zextras -c "zmprov ms mail.lnhc.dz -zimbraServiceEnabled cbpolicyd" \
  && su - zextras -c "zmconfigdctl restart" && sleep 20 && su - zextras -c "zmmtactl restart"
su - zextras -c "postconf" | grep -c 10031
```

Le dernier chiffre doit être 0. Dépannage immédiat si besoin :
`su - zextras -c "zmcbpolicydctl start"`.

### pending-setups : « incorrect key » ou « not a terminal »

Le mot de passe du cluster doit être collé à la main dans un terminal interactif (étape 4). Il se
trouve dans `/var/lib/service-discover/password`.

### « no healthy upstream » dans le webmail

Des services `carbonio-*` (files, message-dispatcher, tasks…) redémarrent en boucle : la
configuration n'est pas terminée. Relancer `pending-setups -a`, puis
`systemctl restart service-discover` et `su - zextras -c "zmcontrol restart"`.

### « auth credentials have expired » à la connexion

Le navigateur garde le cookie de l'ancienne session. Vider les cookies de mail.lnhc.dz ou utiliser
la navigation privée. Si cela persiste, vérifier l'heure du serveur (`timedatectl`).

### Personnalisation LNHC absente après la mise à jour

`lnhc-branding.sh --check` liste ce qui manque. `sudo lnhc-branding.sh` le remet. Si le logo du
webmail reste celui de Carbonio, le journal `/var/log/lnhc-branding.log` indique que le script
communautaire ne reconnaît pas cette version de Carbonio. Le reste de la personnalisation (page
de connexion, titre, icônes) est appliqué malgré tout.

## Retour arrière

On restaure l'instantané si l'envoi ou la réception ne fonctionne toujours pas 45 minutes après le
redémarrage, corrections connues comprises.

1. **Garder une trace avant de restaurer** : copier `/root/avant-maj-*`, la sortie du contrôle
   technique et les 50 dernières lignes de `/var/log/carbonio.log` sur un autre poste, pour
   comprendre et pour Zextras.
2. **Restaurer l'instantané** `avant-maj-<version>-<date>` depuis VMware ou Veeam, puis démarrer
   la VM.
3. **Contrôler** avec la commande de la section Contrôles : ancienne version, services, circuit
   antivirus, envoi et réception.
4. **Vérifier l'heure du serveur** (`timedatectl`) : elle doit être synchronisée.
5. **Dans CarboRewind, lancer une sauvegarde complète** de toutes les boîtes et la laisser finir.
   Carbonio est revenu en arrière : sans elle, les sauvegardes incrémentales suivantes
   manqueraient des messages.
6. **Messages de la période perdue** : ceux sauvegardés par CarboRewind après l'heure de
   l'instantané se restaurent depuis la fiche du compte, ou pour toutes les boîtes avec
   **Restaurer toutes les boîtes** (page Sauvegardes, mode « dossiers d'origine », sans doublon).
   Ceux restés en file d'attente sont perdus : les expéditeurs doivent les renvoyer.
7. **Prévenir les utilisateurs** de vider le cache de leur navigateur.

## Après l'intervention

Ces actions se font dans les 24 heures. La procédure est ensuite mise à jour avec ce qui a été
appris.

- [ ] **Personnalisation LNHC** : `lnhc-branding.sh --check` doit répondre « tout est en place »
  (sinon `lnhc-branding.sh`). Vérifier en navigation privée la page de connexion et le logo du
  webmail.
- [ ] **CarboRewind** : la sauvegarde planifiée suivante réussit ; Trafic mail et IP bloquées
  continuent de recevoir des données.
- [ ] **Serveur de secours** : à jour, à la même version que le principal, et réplication
  réactivée. Le widget « Mise à jour Carbonio CE » ne s'affiche plus.
- [ ] **Journal d'intervention** : date, version de départ et d'arrivée, durée de coupure,
  incidents et corrections appliquées.
- [ ] **Signalement à Zextras** si un défaut est confirmé (comme le `master.cf` écrasé), sur le
  forum Carbonio.
- [ ] **Supprimer l'instantané** après 7 jours sans incident : un instantané conservé ralentit la
  VM et remplit le stockage.

## Le script lnhc-branding.sh

Copie du fichier `deploy/carbonio/lnhc-branding/lnhc-branding.sh` :

<!-- include: deploy/carbonio/lnhc-branding/lnhc-branding.sh -->

## Sources

- [Upgrade to Carbonio CE 26.9.0 — Zextras Docs](https://docs.zextras.com/)
- Upgrade from Previous Version — Zextras Docs
- Upgrade from Older Versions — Zextras Docs
- Upgrade Carbonio and Ubuntu — Zextras Docs
- Release 26.9.0 — Carbonio Administration Guide
- Mastering the upgrade process of Carbonio CE — Zextras Community
