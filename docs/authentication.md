# Authentification / Authentication

> Portée : issue #3. Le contrôle d'accès par rôle (RBAC) est traité dans #4, l'OIDC/SAML et
> le MFA en v0.2. Les éléments marqués 🔎 sont des hypothèses à vérifier sur la version
> Carbonio CE ciblée.

## Sources d'identité

| Source | Usage | Stockage |
|---|---|---|
| **Locale** | Premier super-admin (*bootstrap*) et comptes de secours | Hash **Argon2id** (64 MiB, t=3, p=4), ré-haché automatiquement si les paramètres évoluent |
| **LDAP Carbonio** | Administrateurs Carbonio existants | Aucun mot de passe stocké. Le compte est créé au premier login, **sans rôle** |
| **Active Directory** | Comptes du domaine Windows | Aucun mot de passe AD stocké. Créé au premier login **sans rôle**, ou **lié / fusionné** avec un compte local (les deux mots de passe sont alors acceptés) |

Politique de mot de passe local (NIST SP 800-63B) : au moins 12 caractères et au plus 1024, sans règle de
composition.

### Créer le premier super-admin

```bash
docker compose run --rm api carborewind-api create-user admin --role super_admin
# le mot de passe est demandé au terminal (ou lu sur stdin), jamais passé en argument
```

### Flux LDAP

```mermaid
sequenceDiagram
  participant B as Navigateur
  participant A as API
  participant L as LDAP Carbonio
  B->>A: POST /api/auth/login {username, password}
  A->>L: bind compte de service (lecture seule, TLS)
  A->>L: search (filtre échappé RFC 4515)
  L-->>A: 1 entrée exactement (sinon refus)
  A->>L: bind avec le DN trouvé + mot de passe
  L-->>A: succès / échec
  A-->>B: cookie de session ou 401 générique
```

- **Transport chiffré obligatoire** : `ldaps://` ou `ldap://` avec `CARBOREWIND_LDAP_START_TLS=true`.
  Le certificat est vérifié (`CERT_REQUIRED`, CA configurable via `CARBOREWIND_LDAP_CA_FILE`).
- **Injection LDAP** : le login est échappé (`escape_filter_chars`) avant d'être inséré dans le filtre.
- **Mot de passe vide refusé** avant tout bind. Un bind simple sans mot de passe réussit en
  « non authentifié » (RFC 4513 §5.1.2).
- **Filtre par défaut** 🔎 :
  `(&(objectClass=zimbraAccount)(zimbraIsAdminAccount=TRUE)(zimbraAccountStatus=active)(|(uid={username})(mail={username})))`.
  Il est configurable via `CARBOREWIND_LDAP_USER_FILTER`.
- **Compte de service** 🔎 : un DN en lecture seule sur la branche des comptes. Sur Carbonio CE,
  il faut vérifier quel compte système (`cn=appaccts`…) ou quel DN dédié utiliser, avec quelles ACL.
  La procédure sera détaillée dans le guide d'installation (#19).
- Un utilisateur LDAP **n'a aucun accès** tant qu'un super-admin ne lui a pas attribué de rôle.
  Il reçoit alors un 401, et la raison `no_role` est inscrite dans l'audit.

## Sessions

| Propriété | Valeur |
|---|---|
| Jeton | 32 octets aléatoires (`secrets.token_urlsafe`). Seul son **SHA-256** est stocké en base |
| Cookie | `__Host-carborewind_session` : `Secure; HttpOnly; SameSite=Strict; Path=/` |
| Inactivité | 30 min (`CARBOREWIND_SESSION_IDLE_MINUTES`) |
| Durée absolue | 12 h (`CARBOREWIND_SESSION_ABSOLUTE_HOURS`) |
| Déconnexion | révocation côté serveur (`revoked_at`) et suppression des cookies |

Le préfixe `__Host-` impose HTTPS, l'absence d'attribut `Domain` et `Path=/`, ce qui protège
contre le *cookie tossing* depuis un sous-domaine.

## CSRF

- **Double submit** : à la connexion, un jeton CSRF lié à la session est renvoyé dans le corps
  de la réponse et dans le cookie lisible `__Host-carborewind_csrf`. Toute requête non sûre
  (POST, PUT, PATCH, DELETE) doit le renvoyer dans l'en-tête `X-CSRF-Token`. La comparaison se fait
  en temps constant.
- **CSRF de connexion** : `/api/auth/login` n'accepte que `application/json`. Un formulaire HTML
  intersite ne peut pas envoyer ce type sans pré-requête CORS, que l'API refuse par défaut.
- Défense en profondeur : `SameSite=Strict` sur les cookies.

## Protection contre la force brute

| Mécanisme | Défaut | Variable |
|---|---|---|
| Limite par adresse IP | 20 tentatives / 5 min (fenêtre fixe, Redis) | `CARBOREWIND_LOGIN_IP_LIMIT`, `CARBOREWIND_LOGIN_IP_WINDOW_SECONDS` |
| Verrouillage du compte | après 5 échecs, durée 1, 2, 4, 8… min (plafond 24 h) | `CARBOREWIND_LOGIN_MAX_FAILURES`, `CARBOREWIND_LOGIN_LOCK_BASE_MINUTES` |
| Énumération | réponse **identique** (401 `invalid credentials`) pour un utilisateur inconnu, un mauvais mot de passe, un compte verrouillé, inactif ou sans rôle. Un Argon2 factice est exécuté pour égaliser le temps de réponse | — |

Sans Redis (développement), le limiteur est en mémoire, propre à chaque processus.

## Audit

Chaque tentative est inscrite dans `audit_events`, chaînée par hash, avec action, résultat et IP :

| Action | Résultat | `details.reason` |
|---|---|---|
| `auth.login` | `success` | `auth_source` |
| `auth.login` | `failure` | `bad_credentials`, `directory_unavailable` |
| `auth.login` | `denied` | `locked`, `inactive`, `no_role`, `rate_limited`, `directory_moved` |
| `auth.logout` | `success` | — |
| `user.create` (CLI) | `success` | `username`, `role` |

## API

| Méthode | Chemin | Auth | CSRF |
|---|---|---|---|
| POST | `/api/auth/login` | — | JSON uniquement |
| POST | `/api/auth/logout` | session | `X-CSRF-Token` |
| GET | `/api/auth/me` | session | — |

Le détail des schémas est dans OpenAPI : `/api/docs`.

## Double authentification (TOTP)

Chaque compte (local ou LDAP) peut activer un second facteur dans **Mon compte** (clic sur son nom
en bas du menu) avec une application d'authentification (Google/Microsoft Authenticator,
FreeOTP, Aegis, 1Password…) :

1. « Activer la double authentification » → QR code (ou clé à saisir) ;
2. premier code à 6 chiffres pour confirmer ;
3. **10 codes de secours** à usage unique, affichés une seule fois (téléphone perdu).

Connexion : identifiant + mot de passe, puis le code (ou un code de secours). Un code n'est jamais
accepté deux fois ; une dérive d'horloge de ±30 s est tolérée. Un mauvais code compte comme un échec
de connexion (verrouillage progressif), et le compteur n'est remis à zéro qu'après les deux facteurs.
Le secret est chiffré en base avec `CARBOREWIND_SECRET_KEY` ; seuls les condensats SHA-256 des codes
de secours sont conservés.

**Politique** (Comptes d'accès → Politique de sécurité) : double authentification facultative,
obligatoire pour les administrateurs (super-administrateurs et administrateurs de domaine), ou pour
tous. Une personne concernée qui ne l'a pas encore activée est dirigée vers l'activation et ne peut
rien faire d'autre (seul `/api/auth/*` répond) tant qu'elle ne l'a pas fait.

**Téléphone perdu** : utiliser un code de secours, ou demander à un super-administrateur
« Réinitialiser la double authentification » sur le compte ; si c'est le dernier super-administrateur,
`carborewind-api set-password` ne suffit pas : réactiver l'accès en base
(`UPDATE users SET totp_enabled=false, totp_secret_enc=NULL WHERE username='…'`).

## Comptes d'accès

Menu **Comptes d'accès** (super-administrateurs) : création de comptes locaux ou LDAP (un compte LDAP
créé ici reçoit ses rôles avant sa première connexion), nom et e-mail, rôles par domaine ou globaux,
réinitialisation du mot de passe (sessions fermées), réinitialisation de la double authentification,
déblocage après trop d'échecs, désactivation et suppression (jamais soi-même ni le dernier
super-administrateur actif ; l'historique d'audit est conservé). Chacun change son propre mot de passe
dans **Mon compte** (ses autres sessions sont fermées).

## Active Directory

**Paramètres → Sécurité → Annuaire Active Directory** (super-administrateurs). Quand il est activé,
cet annuaire remplace le LDAP défini par les variables `CARBOREWIND_LDAP_*` (qui reste le repli).

| Champ | Exemple |
|---|---|
| Adresse | `ldaps://dc1.exemple.local` (ou `ldap://…` + StartTLS, jamais en clair) |
| Compte de service | `CN=svc-carborewind,OU=Services,DC=exemple,DC=local` (lecture seule) |
| Mot de passe du compte de service | chiffré avec la clé secrète (`CARBOREWIND_SECRET_KEY`), jamais renvoyé |
| Base de recherche | `OU=Utilisateurs,DC=exemple,DC=local` |
| Groupe autorisé (facultatif) | `CN=CarboRewind-Admins,OU=Groupes,DC=exemple,DC=local` (groupes imbriqués compris) |
| Certificat de l'autorité (facultatif) | PEM de l'autorité interne : le certificat du serveur est toujours vérifié |

Filtre par défaut (comptes actifs seulement) :
`(&(objectCategory=person)(objectClass=user)(!(userAccountControl:1.2.840.113556.1.4.803:=2))(|(sAMAccountName={username})(userPrincipalName={username})(mail={username})))`.
Le bouton **Tester** vérifie la connexion du compte de service et, si un compte est indiqué, sa recherche.

### Se connecter

L'identifiant peut être, au choix : le nom d'utilisateur CarboRewind, l'adresse e-mail, l'identifiant
AD (`hseriak` ou `DOMAINE\hseriak`) ou le nom principal (`hseriak@exemple.local`). Ordre de résolution :
nom d'utilisateur, puis compte AD lié, puis adresse e-mail ; deux comptes au même niveau = refus.

- **Compte local non lié** : seul le mot de passe local est accepté (un compte AD du même nom ne peut
  pas en prendre le contrôle).
- **Compte local lié à AD** : le mot de passe local est essayé d'abord, puis le mot de passe AD
  (vérifié sur le compte lié, DN contrôlé). L'audit `auth.login` indique `via: local` ou `via: directory`.
- **Compte AD seul** : créé à la première connexion, sans rôle ; un super-admin lui donne des rôles,
  lui ajoute un mot de passe local (il accepte alors les deux), ou le fusionne avec un compte local.

Verrouillage après échecs, double authentification (TOTP) et limites par IP s'appliquent de la même
façon quel que soit le mot de passe utilisé.

**Annuaire injoignable** : le mot de passe local fonctionne toujours. Les autres connexions sont refusées
(raison `directory_unavailable` dans l'audit) sans compter comme un échec : une panne ne verrouille personne.

### Lier ou fusionner (Comptes d'accès → Modifier)

- **Relier** : quand un compte AD est déplacé dans une autre OU ou renommé, son lien ne correspond plus et la
  connexion est refusée (raison `directory_moved`, avec le nouveau DN). Rechercher le compte et cliquer sur
  *Lier à la place*. Ce n'est pas automatique : un homonyme recréé ailleurs hériterait sinon des droits.
- **Lier** : rechercher le compte dans l'annuaire (identifiant, UPN, e-mail ou nom) et cliquer sur
  *Lier* : l'utilisateur local garde son mot de passe et accepte aussi celui d'AD. *Délier* revient au
  seul mot de passe local (sessions fermées).
- **Fusionner** : si la personne s'est déjà connectée avec AD (un compte « annuaire » a été créé),
  *Fusionner* le rattache au compte local : le compte local reprend le lien AD et les rôles, le compte
  annuaire est supprimé (son audit reste). Un même compte AD ne peut être lié qu'à un seul utilisateur.

| Méthode | Chemin | Rôle |
|---|---|---|
| GET/PUT | `/api/settings/directory` | super-admin |
| POST | `/api/settings/directory/test` | super-admin |
| GET | `/api/users/directory/search?q=` | super-admin |
| POST/DELETE | `/api/users/{id}/directory` | super-admin |
| POST | `/api/users/{id}/merge` | super-admin |
