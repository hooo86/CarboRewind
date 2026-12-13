# Versions

CarboRewind est numéroté selon [SemVer](https://semver.org/lang/fr/) : `MAJEUR.MINEUR.CORRECTIF`.
Un seul numéro vaut pour le serveur, l'agent et l'interface. Il est écrit dans le fichier
`VERSION` à la racine du dépôt.

| Changement | Numéro | Exemple |
|---|---|---|
| Correction sans nouvelle fonction | correctif | 1.0.0 → 1.0.1 |
| Nouvelle fonction, migration de base, nouvelle option | mineur | 1.0.1 → 1.1.0 |
| Changement qui demande une action manuelle (réinstaller un agent, changer la configuration, etc.) | majeur | 1.1.0 → 2.0.0 |

Chaque livraison a son numéro et sa section dans `CHANGELOG.md`. Pour passer à un nouveau
numéro :

```bash
scripts/release.sh 1.1.0
```

Le script met le numéro dans `VERSION`, les paquets Python, l'interface et ouvre la section du
`CHANGELOG.md`. Un test (`backend/tests/test_version_info.py`) vérifie que tous ces fichiers ont
le même numéro et que le `CHANGELOG.md` a sa section.

## Build

Entre deux numéros, chaque commit installé est un **build** différent :

- **Serveur** : `install-server.sh` écrit `deploy/server-state/version.json` avec le numéro, le
  commit, la date du commit et la date d'installation.
- **Agent** : le paquet est numéroté `<numéro>+<date du commit>.<commit>`, par exemple
  `1.0.0+202612131030.abc1234`. Debian classe les builds d'un même numéro par date, et un nouveau
  numéro au-dessus de tous. Les agents comparent ce numéro pour se mettre à jour.
  Les anciens paquets `0.1.0~dev…` sont plus anciens que la 1.0.0.

## Où les voir

- **Tableau de bord**, encart **Versions** : la version de CarboRewind (build, date du commit,
  date d'installation) et, pour les super-administrateurs, chaque agent :
  - sa version ;
  - « à jour » si elle est celle du paquet proposé par le serveur ;
  - « mise à jour en attente » sinon ;
  - « mise à jour en échec », avec l'erreur, si la dernière tentative a échoué.
- **Configuration → Serveur de secours** : mise à jour des agents (automatique ou à la demande).
- API : `GET /api/dashboard` (`server_version`, `agent_package`, `agent_versions`),
  `GET /healthz` (`version`).
